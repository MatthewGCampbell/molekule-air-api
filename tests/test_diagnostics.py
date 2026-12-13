"""Tests for diagnostics."""

from __future__ import annotations

import json

from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.molekule.diagnostics import (
    async_get_config_entry_diagnostics,
)
from homeassistant.core import HomeAssistant

from .conftest import AIR_PRO, PASSWORD, USERNAME


async def test_diagnostics(hass: HomeAssistant, setup: MockConfigEntry) -> None:
    """Diagnostics include device state but nothing identifying."""
    result = await async_get_config_entry_diagnostics(hass, setup)
    dumped = json.dumps(result)
    for secret in (USERNAME, PASSWORD, AIR_PRO, "AA:BB:CC:DD:EE:01"):
        assert secret not in dumped
    assert len(result["devices"]) == 4
    assert result["devices"][0]["model"] == "Sequoia Basic"
    assert result["devices"][0]["air_quality"]["PM2_5"] == 12
