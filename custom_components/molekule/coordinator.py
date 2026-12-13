"""Data update coordinator for Molekule."""

from __future__ import annotations

import asyncio
from datetime import timedelta
import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.debounce import Debouncer
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import (
    MolekuleAuthError,
    MolekuleClient,
    MolekuleDevice,
    MolekuleError,
)
from .const import AQ_NONE, CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL, DOMAIN

_LOGGER = logging.getLogger(__name__)

# The cloud needs a moment to reflect a command, so refresh after a delay.
REFRESH_DELAY = 5

type MolekuleConfigEntry = ConfigEntry[MolekuleCoordinator]


class MolekuleCoordinator(DataUpdateCoordinator[dict[str, MolekuleDevice]]):
    """Polls the Molekule cloud for all purifiers on an account."""

    config_entry: MolekuleConfigEntry

    def __init__(
        self, hass: HomeAssistant, entry: MolekuleConfigEntry, client: MolekuleClient
    ) -> None:
        """Initialize."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=timedelta(
                seconds=entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
            ),
            request_refresh_debouncer=Debouncer(
                hass, _LOGGER, cooldown=REFRESH_DELAY, immediate=False
            ),
        )
        self.client = client

    async def _async_update_data(self) -> dict[str, MolekuleDevice]:
        try:
            devices = await self.client.async_get_devices()
        except MolekuleAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except MolekuleError as err:
            raise UpdateFailed(str(err)) from err

        monitored = [
            device
            for device in devices.values()
            if device.capabilities.air_quality != AQ_NONE and device.online
        ]
        results = await asyncio.gather(
            *(self.client.async_get_air_quality(d.serial_number) for d in monitored),
            return_exceptions=True,
        )
        for device, result in zip(monitored, results, strict=True):
            if isinstance(result, MolekuleAuthError):
                raise ConfigEntryAuthFailed(str(result)) from result
            if isinstance(result, BaseException):
                _LOGGER.debug(
                    "Could not fetch air quality for %s: %s", device.name, result
                )
                # Keep the last known readings rather than dropping to unknown.
                previous = (self.data or {}).get(device.serial_number)
                if previous is not None:
                    device.air_quality = previous.air_quality
            else:
                device.air_quality = result
        return devices
