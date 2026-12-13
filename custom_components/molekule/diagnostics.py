"""Diagnostics support for Molekule."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import HomeAssistant

from .coordinator import MolekuleConfigEntry

TO_REDACT = {
    CONF_PASSWORD,
    CONF_USERNAME,
    "serialNumber",
    "serial_number",
    "macAddress",
    "mac_address",
    "email",
    "userId",
    "ssid",
    "ipAddress",
    "location",
    "latitude",
    "longitude",
}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: MolekuleConfigEntry
) -> dict[str, Any]:
    """Return diagnostics for a config entry."""
    return async_redact_data(
        {
            "entry": {"data": dict(entry.data), "options": dict(entry.options)},
            "devices": [asdict(device) for device in entry.runtime_data.data.values()],
        },
        TO_REDACT,
    )
