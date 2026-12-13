"""Tests for setup, polling and authentication handling."""

from __future__ import annotations

from datetime import timedelta
from unittest.mock import patch

from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

from custom_components.molekule import async_remove_config_entry_device
from custom_components.molekule.const import DOMAIN
from homeassistant.config_entries import SOURCE_REAUTH, ConfigEntryState
from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.util import dt as dt_util

from .conftest import (
    AIR,
    AIR_PRO,
    CognitoError,
    FakeCloud,
    FakeCognito,
    device_payload,
)


def _device(hass: HomeAssistant, entry: MockConfigEntry, serial: str) -> dr.DeviceEntry:
    """Find a purifier's device (works across Home Assistant versions)."""
    devices = dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)
    return next(d for d in devices if (DOMAIN, serial) in d.identifiers)


async def _poll(hass: HomeAssistant, seconds: int = 61) -> None:
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=seconds))
    await hass.async_block_till_done(wait_background_tasks=True)


async def test_setup_and_unload(
    hass: HomeAssistant, setup: MockConfigEntry, cloud: FakeCloud
) -> None:
    """The entry loads, registers devices and unloads cleanly."""
    assert setup.state is ConfigEntryState.LOADED
    registry = dr.async_get(hass)
    devices = dr.async_entries_for_config_entry(registry, setup.entry_id)
    assert len(devices) == 4

    pro = _device(hass, setup, AIR_PRO)
    assert pro.name == "Living Room"
    assert pro.manufacturer == "Molekule"
    assert pro.model == "Air Pro"
    assert pro.sw_version == "1.2.3"
    assert pro.serial_number == AIR_PRO
    assert (dr.CONNECTION_NETWORK_MAC, "aa:bb:cc:dd:ee:01") in pro.connections

    assert await hass.config_entries.async_unload(setup.entry_id)
    await hass.async_block_till_done()
    assert setup.state is ConfigEntryState.NOT_LOADED
    assert hass.states.get("fan.living_room").state == STATE_UNAVAILABLE


async def test_setup_invalid_credentials(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    cloud: FakeCloud,
    cognito: FakeCognito,
) -> None:
    """Rejected credentials at startup start a reauth flow."""
    cognito.login_error = CognitoError("NotAuthorizedException")
    assert not await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    assert config_entry.state is ConfigEntryState.SETUP_ERROR
    flows = hass.config_entries.flow.async_progress()
    assert [flow["context"]["source"] for flow in flows] == [SOURCE_REAUTH]


async def test_setup_cloud_down(
    hass: HomeAssistant, config_entry: MockConfigEntry, cloud: FakeCloud
) -> None:
    """An unreachable cloud at startup means retry, not reauth."""
    cloud.devices_status = 503
    assert not await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    assert config_entry.state is ConfigEntryState.SETUP_RETRY
    assert not hass.config_entries.flow.async_progress()


async def test_polling_updates_state(
    hass: HomeAssistant, setup: MockConfigEntry, cloud: FakeCloud
) -> None:
    """Changes made elsewhere show up after the next poll."""
    assert hass.states.get("sensor.bedroom_filter_life").state == "40"
    cloud.device("MINIP0002")["pecoFilter"] = "39"
    cloud.device("MINIP0002")["mode"] = "off"
    await _poll(hass)
    assert hass.states.get("sensor.bedroom_filter_life").state == "39"
    assert hass.states.get("fan.bedroom").state == "off"


async def test_cloud_outage_and_recovery(
    hass: HomeAssistant, setup: MockConfigEntry, cloud: FakeCloud
) -> None:
    """Entities go unavailable during an outage and come back afterwards."""
    cloud.devices_status = 500
    await _poll(hass)
    assert hass.states.get("fan.living_room").state == STATE_UNAVAILABLE
    cloud.devices_status = 200
    await _poll(hass)
    assert hass.states.get("fan.living_room").state == "on"


async def test_falls_back_to_id_token(
    hass: HomeAssistant, config_entry: MockConfigEntry, cloud: FakeCloud
) -> None:
    """If the API refuses the access token, the ID token is used from then on."""
    cloud.accepted_tokens = {"id-1"}
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    assert config_entry.state is ConfigEntryState.LOADED
    assert cloud.tokens_seen[:2] == ["access-1", "id-1"]

    cloud.tokens_seen.clear()
    await _poll(hass)
    assert set(cloud.tokens_seen) == {"id-1"}


async def test_expired_token_is_renewed(
    hass: HomeAssistant,
    setup: MockConfigEntry,
    cloud: FakeCloud,
    cognito: FakeCognito,
) -> None:
    """A token the API stopped accepting is renewed without user action."""
    cloud.accepted_tokens = {"access-renewed-1"}
    await _poll(hass)
    assert cognito.renewals == 1
    assert cognito.logins == 1
    assert hass.states.get("fan.living_room").state == "on"
    assert not hass.config_entries.flow.async_progress()


async def test_renewal_failure_logs_in_again(
    hass: HomeAssistant,
    setup: MockConfigEntry,
    cloud: FakeCloud,
    cognito: FakeCognito,
) -> None:
    """If the refresh token is dead, the stored password is used."""
    cognito.renew_error = CognitoError("NotAuthorizedException")
    cloud.accepted_tokens = {"access-2"}
    await _poll(hass)
    assert cognito.logins == 2
    assert hass.states.get("fan.living_room").state == "on"


async def test_proactive_renewal(
    hass: HomeAssistant,
    setup: MockConfigEntry,
    cloud: FakeCloud,
    cognito: FakeCognito,
) -> None:
    """Tokens are renewed before they expire."""
    with patch("custom_components.molekule.api.time.monotonic", return_value=10**9):
        await _poll(hass)
    assert cognito.renewals == 1
    assert cloud.tokens_seen[-1] == "access-renewed-1"


async def test_password_changed_starts_reauth(
    hass: HomeAssistant,
    setup: MockConfigEntry,
    cloud: FakeCloud,
    cognito: FakeCognito,
) -> None:
    """A password changed elsewhere ends in a reauth flow."""
    cloud.accepted_tokens = set()
    cognito.renew_error = CognitoError("NotAuthorizedException")
    cognito.login_error = CognitoError("NotAuthorizedException")
    await _poll(hass)
    assert hass.states.get("fan.living_room").state == STATE_UNAVAILABLE
    flows = hass.config_entries.flow.async_progress()
    assert [flow["context"]["source"] for flow in flows] == [SOURCE_REAUTH]


async def test_new_device_is_added(
    hass: HomeAssistant, setup: MockConfigEntry, cloud: FakeCloud
) -> None:
    """A purifier added to the account appears without a reload."""
    new = dict(device_payload()[2], serialNumber="MINI9999", name="Nursery")
    cloud.devices.append(new)
    await _poll(hass)
    assert hass.states.get("fan.nursery").state == "off"
    assert hass.states.get("sensor.nursery_filter_life").state == "5"


async def test_removed_device(
    hass: HomeAssistant, setup: MockConfigEntry, cloud: FakeCloud
) -> None:
    """A purifier gone from the account is unavailable and can be deleted."""
    basement = _device(hass, setup, AIR)
    assert not await async_remove_config_entry_device(hass, setup, basement)

    cloud.devices = [d for d in cloud.devices if d["serialNumber"] != AIR]
    await _poll(hass)
    assert hass.states.get("sensor.basement_filter_life").state == STATE_UNAVAILABLE
    assert await async_remove_config_entry_device(hass, setup, basement)


async def test_api_refuses_fresh_tokens(
    hass: HomeAssistant,
    setup: MockConfigEntry,
    cloud: FakeCloud,
    cognito: FakeCognito,
) -> None:
    """If signing in works but the API still says no, don't ask for a password."""
    cloud.accepted_tokens = set()
    await _poll(hass)
    assert cognito.renewals == 1
    # access and ID token, before and after the renewal
    assert cloud.tokens_seen[-4:] == [
        "access-1",
        "id-1",
        "access-renewed-1",
        "id-renewed-1",
    ]
    assert hass.states.get("fan.living_room").state == STATE_UNAVAILABLE
    assert not hass.config_entries.flow.async_progress()
