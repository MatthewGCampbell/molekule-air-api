"""Tests for the Molekule config flow."""

from __future__ import annotations

from unittest.mock import patch

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.molekule.const import CONF_SCAN_INTERVAL, DOMAIN
from homeassistant.config_entries import SOURCE_USER
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType

from .conftest import PASSWORD, USERNAME, CognitoError, FakeCloud, FakeCognito

CREDENTIALS = {CONF_USERNAME: USERNAME, CONF_PASSWORD: PASSWORD}


async def test_user_flow(hass: HomeAssistant, cloud: FakeCloud) -> None:
    """A valid login creates an entry and sets the integration up."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {}

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_USERNAME: f" {USERNAME} ", CONF_PASSWORD: PASSWORD}
    )
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == USERNAME
    assert result["data"] == CREDENTIALS
    assert result["result"].unique_id == USERNAME
    assert hass.states.get("fan.living_room") is not None


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (CognitoError("NotAuthorizedException"), "invalid_auth"),
        (CognitoError("UserNotFoundException"), "invalid_auth"),
        (CognitoError("TooManyRequestsException"), "cannot_connect"),
        (OSError("no network"), "cannot_connect"),
    ],
)
async def test_user_flow_login_errors(
    hass: HomeAssistant,
    cloud: FakeCloud,
    cognito: FakeCognito,
    error: Exception,
    expected: str,
) -> None:
    """Login failures are shown, and the flow recovers afterwards."""
    cognito.login_error = error
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}, data=CREDENTIALS
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": expected}

    cognito.login_error = None
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], CREDENTIALS
    )
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_user_flow_api_down(hass: HomeAssistant, cloud: FakeCloud) -> None:
    """A working login with a failing API is reported as a connection error."""
    cloud.devices_status = 500
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}, data=CREDENTIALS
    )
    assert result["errors"] == {"base": "cannot_connect"}


async def test_user_flow_malformed_response(
    hass: HomeAssistant, cloud: FakeCloud
) -> None:
    """A response that is not a device list is a connection error."""
    cloud.devices = "nonsense"  # type: ignore[assignment]
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}, data=CREDENTIALS
    )
    assert result["errors"] == {"base": "cannot_connect"}


async def test_user_flow_unexpected_error(
    hass: HomeAssistant, cloud: FakeCloud
) -> None:
    """A bug is reported as an unknown error instead of crashing the flow."""
    with patch(
        "custom_components.molekule.config_flow.MolekuleClient.async_get_devices",
        side_effect=RuntimeError,
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": SOURCE_USER}, data=CREDENTIALS
        )
    assert result["errors"] == {"base": "unknown"}


async def test_duplicate_account(hass: HomeAssistant, setup: MockConfigEntry) -> None:
    """The same account cannot be added twice, whatever the email's case."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": SOURCE_USER},
        data={CONF_USERNAME: USERNAME.upper(), CONF_PASSWORD: PASSWORD},
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_reauth(
    hass: HomeAssistant, setup: MockConfigEntry, cognito: FakeCognito
) -> None:
    """Reauthentication stores the new password."""
    result = await setup.start_reauth_flow(hass)
    assert result["step_id"] == "reauth_confirm"
    assert result["description_placeholders"]["username"] == USERNAME

    cognito.login_error = CognitoError("NotAuthorizedException")
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_PASSWORD: "wrong"}
    )
    assert result["errors"] == {"base": "invalid_auth"}

    cognito.login_error = None
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_PASSWORD: "new-password"}
    )
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    assert setup.data[CONF_PASSWORD] == "new-password"
    assert setup.data[CONF_USERNAME] == USERNAME


async def test_options(hass: HomeAssistant, setup: MockConfigEntry) -> None:
    """Changing the update interval reloads with the new interval."""
    assert setup.runtime_data.update_interval.total_seconds() == 60
    result = await hass.config_entries.options.async_init(setup.entry_id)
    assert result["type"] is FlowResultType.FORM

    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {CONF_SCAN_INTERVAL: 120}
    )
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert setup.options == {CONF_SCAN_INTERVAL: 120}
    assert setup.runtime_data.update_interval.total_seconds() == 120
