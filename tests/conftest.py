"""Fixtures for the Molekule tests.

The Molekule HTTP API is faked at the aiohttp layer and the Cognito sign-in
is replaced by FakeCognito, so the real client code is exercised throughout.
"""

from __future__ import annotations

from collections.abc import Generator
from typing import Any
from unittest.mock import patch

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.test_util.aiohttp import (
    AiohttpClientMocker,
    AiohttpClientMockResponse,
)

from custom_components.molekule.api import MolekuleAuth
from custom_components.molekule.const import API_BASE_URL, DOMAIN
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import HomeAssistant

# The autouse cognito fixture replaces these; tests of the real ones use these.
REAL_AUTHENTICATE = MolekuleAuth._authenticate
REAL_RENEW = MolekuleAuth._renew

USERNAME = "user@example.com"
PASSWORD = "hunter2"

AIR_PRO = "SEQ0001"
AIR_MINI_PLUS = "MINIP0002"
AIR_MINI = "MINI0003"
AIR = "AIR0004"


def device_payload() -> list[dict[str, Any]]:
    """Return a device list like the one the cloud sends (values are strings)."""
    return [
        {
            "serialNumber": AIR_PRO,
            "name": "Living Room",
            "model": "Sequoia Basic",
            "firmwareVersion": "1.2.3",
            "macAddress": "AA:BB:CC:DD:EE:01",
            "online": "true",
            "mode": "smart",
            "fanspeed": "3",
            "pecoFilter": "87",
            "aqi": "moderate",
            "silent": "1",
            "subProduct": {"name": "Air Pro", "sku": "MH1"},
        },
        {
            "serialNumber": AIR_MINI_PLUS,
            "name": "Bedroom",
            "model": "Air Mini Pro",
            "firmwareVersion": "2.0.0",
            "macAddress": "AA:BB:CC:DD:EE:02",
            "online": "true",
            "mode": "manual",
            "fanspeed": "2",
            "pecoFilter": "40",
            "aqi": "good",
            "silent": "0",
        },
        {
            "serialNumber": AIR_MINI,
            "name": "Office",
            "model": "Air Mini Basic",
            "firmwareVersion": "2.0.0",
            "online": "true",
            "mode": "off",
            "fanspeed": "1",
            "pecoFilter": "5",
            "aqi": "",
            "silent": "0",
        },
        {
            "serialNumber": AIR,
            "name": "Basement",
            "model": "Molekule Air",
            "firmwareVersion": "0.9",
            "online": "false",
            "mode": "manual",
            "fanspeed": "3",
            "pecoFilter": "66",
            "silent": "0",
        },
    ]


SENSOR_DATA = {
    "sensorData": [
        {"type": "PM2_5", "sensorDataValue": [{"t": 1, "v": 9}, {"t": 2, "v": 12}]},
        {"type": "PM10", "sensorDataValue": [{"t": 1, "v": 20}, {"t": 2, "v": -1}]},
        {"type": "TVOC", "sensorDataValue": [{"t": 1, "v": 150}]},
        {"type": "CO2", "sensorDataValue": [{"t": 1, "v": 640}]},
        {"type": "RH", "sensorDataValue": [{"t": 1, "v": 45.5}]},
    ]
}


class FakeCognito:
    """Stands in for pycognito inside MolekuleAuth."""

    def __init__(self) -> None:
        self.access_token = "access-1"
        self.id_token = "id-1"
        self.logins = 0
        self.renewals = 0
        self.login_error: Exception | None = None
        self.renew_error: Exception | None = None

    def authenticate(self, auth: Any) -> None:
        if self.login_error:
            raise self.login_error
        self.logins += 1
        self.access_token = f"access-{self.logins}"
        self.id_token = f"id-{self.logins}"
        auth._cognito = self

    def renew(self, auth: Any) -> None:
        if self.renew_error:
            raise self.renew_error
        self.renewals += 1
        self.access_token = f"access-renewed-{self.renewals}"
        self.id_token = f"id-renewed-{self.renewals}"

    def renew_access_token(self) -> None:  # pragma: no cover - not used directly
        raise AssertionError


class CognitoError(Exception):
    """Shaped like botocore.exceptions.ClientError."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.response = {"Error": {"Code": code}}


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations: None) -> None:
    """Let Home Assistant load the integration from custom_components."""


@pytest.fixture(autouse=True)
def cognito() -> Generator[FakeCognito]:
    """Replace the blocking Cognito calls."""
    fake = FakeCognito()
    with (
        patch(
            "custom_components.molekule.api.MolekuleAuth._authenticate",
            autospec=True,
            side_effect=fake.authenticate,
        ),
        patch(
            "custom_components.molekule.api.MolekuleAuth._renew",
            autospec=True,
            side_effect=fake.renew,
        ),
    ):
        yield fake


class FakeCloud:
    """An in-memory Molekule cloud behind the aiohttp mocker."""

    def __init__(self, mocker: AiohttpClientMocker) -> None:
        self.devices = device_payload()
        self.sensor_data: Any = SENSOR_DATA
        self.sensor_status = 200
        self.devices_status = 200
        # Which Authorization values the API accepts; None accepts anything.
        self.accepted_tokens: set[str] | None = None
        self.commands: list[tuple[str, str, Any]] = []
        self.tokens_seen: list[str] = []
        self.apply_commands = True
        self.command_status = 204
        self._mocker = mocker
        mocker.get(API_BASE_URL, side_effect=self._devices)
        for device in self.devices:
            serial = device["serialNumber"]
            mocker.get(f"{API_BASE_URL}/{serial}/sensordata", side_effect=self._sensors)
            for action in ("set-power-status", "set-fan-speed", "enable-smart-mode"):
                mocker.post(
                    f"{API_BASE_URL}/{serial}/actions/{action}",
                    side_effect=self._action,
                )

    def device(self, serial: str) -> dict[str, Any]:
        return next(d for d in self.devices if d["serialNumber"] == serial)

    def _authorized(self) -> bool:
        headers = self._mocker.mock_calls[-1][3]
        token = headers["authorization"]
        self.tokens_seen.append(token)
        assert headers["x-api-version"] == "1.0"
        return self.accepted_tokens is None or token in self.accepted_tokens

    def _response(self, method, url, status=200, body=None):
        return AiohttpClientMockResponse(
            method, url, status=status, json=body if body is not None else None
        )

    async def _devices(self, method, url, data):
        if not self._authorized():
            return self._response(method, url, 401, {"message": "Unauthorized"})
        if self.devices_status != 200:
            return self._response(method, url, self.devices_status, {})
        return self._response(method, url, body={"content": self.devices})

    async def _sensors(self, method, url, data):
        if not self._authorized():
            return self._response(method, url, 401, {"message": "Unauthorized"})
        return self._response(method, url, self.sensor_status, self.sensor_data)

    async def _action(self, method, url, data):
        if not self._authorized():
            return self._response(method, url, 401, {"message": "Unauthorized"})
        serial, _, action = url.path.split("/")[-3:]
        body = data
        self.commands.append((serial, action, body))
        if self.command_status >= 400:
            return self._response(method, url, self.command_status, {})
        if self.apply_commands:
            device = self.device(serial)
            if action == "set-power-status":
                device["mode"] = "manual" if body["status"] == "on" else "off"
            elif action == "set-fan-speed":
                device["fanspeed"] = str(body["fanSpeed"])
                device["mode"] = "manual"
            else:
                device["mode"] = "smart"
                device["silent"] = (body or {}).get("silent", "0")
        return AiohttpClientMockResponse(method, url, status=204)


@pytest.fixture
def cloud(aioclient_mock: AiohttpClientMocker) -> FakeCloud:
    """Return the fake Molekule cloud."""
    return FakeCloud(aioclient_mock)


@pytest.fixture
def config_entry(hass: HomeAssistant) -> MockConfigEntry:
    """Return a config entry added to hass."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title=USERNAME,
        unique_id=USERNAME,
        data={CONF_USERNAME: USERNAME, CONF_PASSWORD: PASSWORD},
    )
    entry.add_to_hass(hass)
    return entry


@pytest.fixture
async def setup(
    hass: HomeAssistant, config_entry: MockConfigEntry, cloud: FakeCloud
) -> MockConfigEntry:
    """Set the integration up against the fake cloud."""
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    return config_entry
