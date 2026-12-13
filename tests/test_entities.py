"""Tests for the fan, sensor and binary sensor entities."""

from __future__ import annotations

from datetime import timedelta

import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

from homeassistant.components.fan import (
    ATTR_PERCENTAGE,
    ATTR_PRESET_MODE,
    ATTR_PRESET_MODES,
    DOMAIN as FAN_DOMAIN,
    FanEntityFeature,
)
from homeassistant.const import (
    ATTR_ENTITY_ID,
    ATTR_SUPPORTED_FEATURES,
    STATE_OFF,
    STATE_ON,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
)
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from .conftest import AIR_MINI, AIR_MINI_PLUS, AIR_PRO, FakeCloud

BASE = FanEntityFeature.SET_SPEED | FanEntityFeature.TURN_ON | FanEntityFeature.TURN_OFF


async def _call(hass: HomeAssistant, service: str, entity_id: str, **data) -> None:
    await hass.services.async_call(
        FAN_DOMAIN, service, {ATTR_ENTITY_ID: entity_id, **data}, blocking=True
    )


async def _settle(hass: HomeAssistant) -> None:
    """Let the delayed post-command refresh run."""
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=6))
    await hass.async_block_till_done(wait_background_tasks=True)


async def test_fan_states(hass: HomeAssistant, setup: MockConfigEntry) -> None:
    """Each model reports its own state and capabilities."""
    pro = hass.states.get("fan.living_room")
    assert pro.state == STATE_ON
    assert pro.attributes[ATTR_PERCENTAGE] == 50  # speed 3 of 6
    assert pro.attributes[ATTR_PRESET_MODES] == ["auto", "silent"]
    assert pro.attributes[ATTR_PRESET_MODE] == "silent"
    assert pro.attributes[ATTR_SUPPORTED_FEATURES] == (
        BASE | FanEntityFeature.PRESET_MODE
    )
    assert pro.attributes["percentage_step"] == pytest.approx(100 / 6)

    mini_plus = hass.states.get("fan.bedroom")
    assert mini_plus.state == STATE_ON
    assert mini_plus.attributes[ATTR_PERCENTAGE] == 40  # speed 2 of 5
    assert mini_plus.attributes[ATTR_PRESET_MODES] == ["auto"]
    assert mini_plus.attributes[ATTR_PRESET_MODE] is None

    mini = hass.states.get("fan.office")
    assert mini.state == STATE_OFF
    assert mini.attributes[ATTR_PERCENTAGE] == 0
    assert mini.attributes[ATTR_SUPPORTED_FEATURES] == BASE
    assert (
        ATTR_PRESET_MODES not in mini.attributes
        or not mini.attributes[ATTR_PRESET_MODES]
    )

    # The original Air is reported offline by the cloud.
    assert hass.states.get("fan.basement").state == STATE_UNAVAILABLE


async def test_sensor_states(hass: HomeAssistant, setup: MockConfigEntry) -> None:
    """Sensors are created per capability and report the latest valid reading."""
    expected = {
        "sensor.living_room_filter_life": "87",
        "sensor.living_room_air_quality": "moderate",
        "sensor.living_room_pm2_5": "12",
        "sensor.living_room_pm10": "20",  # newest point is -1 and is skipped
        "sensor.living_room_volatile_organic_compounds_parts": "150",
        "sensor.living_room_carbon_dioxide": "640",
        "sensor.living_room_humidity": "45.5",
        "sensor.bedroom_filter_life": "40",
        "sensor.bedroom_air_quality": "good",
        "sensor.bedroom_pm2_5": "12",
        "sensor.office_filter_life": "5",
        # Filter life is still known for an offline purifier.
        "sensor.basement_filter_life": "66",
        "binary_sensor.living_room_connectivity": STATE_ON,
        "binary_sensor.basement_connectivity": STATE_OFF,
    }
    for entity_id, value in expected.items():
        state = hass.states.get(entity_id)
        assert state is not None, entity_id
        assert state.state == value, entity_id

    registry = er.async_get(hass)
    sensors = {
        e.entity_id
        for e in er.async_entries_for_config_entry(registry, setup.entry_id)
        if e.domain == "sensor"
    }
    # Air Mini+ only measures PM2.5; Air Mini and Air have no air sensors.
    assert sensors == {e for e in expected if e.startswith("sensor.")}
    assert registry.async_get("fan.living_room").unique_id == f"{AIR_PRO}_fan"

    assert (
        hass.states.get("sensor.living_room_pm2_5").attributes["unit_of_measurement"]
        == "μg/m³"
    )
    assert hass.states.get("sensor.living_room_air_quality").attributes["options"] == [
        "good",
        "moderate",
        "bad",
        "very_bad",
    ]


async def test_air_quality_variants(
    hass: HomeAssistant, setup: MockConfigEntry, cloud: FakeCloud
) -> None:
    """Multi-word and unknown AQI levels, and a failing sensor endpoint."""
    cloud.device(AIR_PRO)["aqi"] = "very bad"
    cloud.device(AIR_MINI_PLUS)["aqi"] = "apocalyptic"
    cloud.sensor_status = 500
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=61))
    await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.get("sensor.living_room_air_quality").state == "very_bad"
    assert hass.states.get("sensor.bedroom_air_quality").state == STATE_UNKNOWN
    # The last readings are kept while the sensor endpoint is failing.
    assert hass.states.get("sensor.living_room_pm2_5").state == "12"
    assert hass.states.get("fan.living_room").state == STATE_ON

    cloud.sensor_status = 200
    cloud.sensor_data = {"message": "Sensor data not found"}
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=122))
    await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.get("sensor.living_room_pm2_5").state == STATE_UNKNOWN


async def test_turn_off_and_on(
    hass: HomeAssistant, setup: MockConfigEntry, cloud: FakeCloud
) -> None:
    """Power commands hit the right endpoint and update state immediately."""
    await _call(hass, "turn_off", "fan.bedroom")
    assert cloud.commands == [(AIR_MINI_PLUS, "set-power-status", {"status": "off"})]
    assert hass.states.get("fan.bedroom").state == STATE_OFF
    assert hass.states.get("fan.bedroom").attributes[ATTR_PERCENTAGE] == 0

    cloud.commands.clear()
    await _call(hass, "turn_on", "fan.bedroom")
    assert cloud.commands == [(AIR_MINI_PLUS, "set-power-status", {"status": "on"})]
    assert hass.states.get("fan.bedroom").state == STATE_ON

    await _settle(hass)
    assert hass.states.get("fan.bedroom").state == STATE_ON
    assert hass.states.get("fan.bedroom").attributes[ATTR_PERCENTAGE] == 40


@pytest.mark.parametrize(
    ("entity_id", "serial", "percentage", "speed", "reported"),
    [
        ("fan.living_room", AIR_PRO, 100, 6, 100),
        ("fan.living_room", AIR_PRO, 1, 1, 16),
        ("fan.living_room", AIR_PRO, 50, 3, 50),
        ("fan.living_room", AIR_PRO, 51, 4, 66),
        ("fan.bedroom", AIR_MINI_PLUS, 20, 1, 20),
        ("fan.bedroom", AIR_MINI_PLUS, 90, 5, 100),
    ],
)
async def test_set_percentage(
    hass: HomeAssistant,
    setup: MockConfigEntry,
    cloud: FakeCloud,
    entity_id: str,
    serial: str,
    percentage: int,
    speed: int,
    reported: int,
) -> None:
    """Percentages map onto the model's discrete speeds."""
    await _call(hass, "set_percentage", entity_id, percentage=percentage)
    assert cloud.commands == [(serial, "set-fan-speed", {"fanSpeed": speed})]
    state = hass.states.get(entity_id)
    assert state.attributes[ATTR_PERCENTAGE] == reported
    assert state.attributes[ATTR_PRESET_MODE] is None  # manual speed leaves auto

    await _settle(hass)
    assert hass.states.get(entity_id).attributes[ATTR_PERCENTAGE] == reported


async def test_set_percentage_zero_turns_off(
    hass: HomeAssistant, setup: MockConfigEntry, cloud: FakeCloud
) -> None:
    """Zero percent is a power-off, not fan speed 0."""
    await _call(hass, "set_percentage", "fan.bedroom", percentage=0)
    assert cloud.commands == [(AIR_MINI_PLUS, "set-power-status", {"status": "off"})]
    assert hass.states.get("fan.bedroom").state == STATE_OFF


async def test_speed_while_off_powers_on_first(
    hass: HomeAssistant, setup: MockConfigEntry, cloud: FakeCloud
) -> None:
    """Setting a speed on a purifier that is off turns it on first."""
    await _call(hass, "turn_on", "fan.office", percentage=60)
    assert cloud.commands == [
        (AIR_MINI, "set-power-status", {"status": "on"}),
        (AIR_MINI, "set-fan-speed", {"fanSpeed": 3}),
    ]
    state = hass.states.get("fan.office")
    assert state.state == STATE_ON
    assert state.attributes[ATTR_PERCENTAGE] == 60

    cloud.device(AIR_MINI)["mode"] = "off"
    await _settle(hass)
    cloud.commands.clear()
    await _call(hass, "set_percentage", "fan.office", percentage=100)
    assert [c[1] for c in cloud.commands] == ["set-power-status", "set-fan-speed"]


async def test_preset_modes(
    hass: HomeAssistant, setup: MockConfigEntry, cloud: FakeCloud
) -> None:
    """Auto Protect is sent with the silent flag only where supported."""
    await _call(hass, "set_preset_mode", "fan.living_room", preset_mode="auto")
    assert cloud.commands == [(AIR_PRO, "enable-smart-mode", {"silent": "0"})]
    assert hass.states.get("fan.living_room").attributes[ATTR_PRESET_MODE] == "auto"

    cloud.commands.clear()
    await _call(hass, "set_preset_mode", "fan.living_room", preset_mode="silent")
    assert cloud.commands == [(AIR_PRO, "enable-smart-mode", {"silent": "1"})]
    assert hass.states.get("fan.living_room").attributes[ATTR_PRESET_MODE] == "silent"

    cloud.commands.clear()
    await _call(hass, "set_preset_mode", "fan.bedroom", preset_mode="auto")
    assert cloud.commands == [(AIR_MINI_PLUS, "enable-smart-mode", None)]
    assert hass.states.get("fan.bedroom").attributes[ATTR_PRESET_MODE] == "auto"

    await _settle(hass)
    assert hass.states.get("fan.living_room").attributes[ATTR_PRESET_MODE] == "silent"
    assert hass.states.get("fan.bedroom").attributes[ATTR_PRESET_MODE] == "auto"

    with pytest.raises(Exception):  # noqa: B017, PT011 - HA rejects unknown presets
        await _call(hass, "set_preset_mode", "fan.bedroom", preset_mode="silent")


async def test_turn_on_with_preset(
    hass: HomeAssistant, setup: MockConfigEntry, cloud: FakeCloud
) -> None:
    """turn_on with a preset enables Auto Protect."""
    await _call(hass, "turn_off", "fan.living_room")
    cloud.commands.clear()
    await _call(hass, "turn_on", "fan.living_room", preset_mode="auto")
    assert cloud.commands == [
        (AIR_PRO, "set-power-status", {"status": "on"}),
        (AIR_PRO, "enable-smart-mode", {"silent": "0"}),
    ]


async def test_command_failure(
    hass: HomeAssistant, setup: MockConfigEntry, cloud: FakeCloud
) -> None:
    """A rejected command raises and leaves the state untouched."""
    cloud.command_status = 500
    with pytest.raises(HomeAssistantError):
        await _call(hass, "turn_off", "fan.bedroom")
    assert hass.states.get("fan.bedroom").state == STATE_ON


async def test_cloud_state_wins_after_command(
    hass: HomeAssistant, setup: MockConfigEntry, cloud: FakeCloud
) -> None:
    """If the purifier ignored a command, the refresh corrects the state."""
    cloud.apply_commands = False
    await _call(hass, "turn_off", "fan.bedroom")
    assert hass.states.get("fan.bedroom").state == STATE_OFF
    await _settle(hass)
    assert hass.states.get("fan.bedroom").state == STATE_ON
