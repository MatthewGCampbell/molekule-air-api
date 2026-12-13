"""Fan platform for Molekule purifiers."""

from __future__ import annotations

import math
from typing import Any

from homeassistant.components.fan import FanEntity, FanEntityFeature
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.util.percentage import (
    percentage_to_ranged_value,
    ranged_value_to_percentage,
)

from .api import MolekuleDevice, MolekuleError
from .const import (
    AUTO_NONE,
    AUTO_SILENT,
    DOMAIN,
    MODE_OFF,
    MODE_SMART,
    PRESET_AUTO,
    PRESET_SILENT,
)
from .coordinator import MolekuleConfigEntry, MolekuleCoordinator
from .entity import MolekuleEntity, async_add_new_devices

PARALLEL_UPDATES = 1


async def async_setup_entry(
    hass: HomeAssistant,
    entry: MolekuleConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the purifier fans."""
    coordinator = entry.runtime_data

    def _add(devices: list[MolekuleDevice]) -> None:
        async_add_entities(
            MolekuleFan(coordinator, device.serial_number) for device in devices
        )

    entry.async_on_unload(async_add_new_devices(coordinator, _add))


class MolekuleFan(MolekuleEntity, FanEntity):
    """A Molekule air purifier."""

    _attr_name = None
    _attr_translation_key = "purifier"

    def __init__(self, coordinator: MolekuleCoordinator, serial_number: str) -> None:
        """Initialize."""
        super().__init__(coordinator, serial_number, "fan")
        capabilities = self.device.capabilities
        self._speed_range = (1, capabilities.max_fan_speed)
        self._attr_speed_count = capabilities.max_fan_speed
        self._attr_supported_features = (
            FanEntityFeature.SET_SPEED
            | FanEntityFeature.TURN_ON
            | FanEntityFeature.TURN_OFF
        )
        if capabilities.auto != AUTO_NONE:
            self._attr_supported_features |= FanEntityFeature.PRESET_MODE
            self._attr_preset_modes = [PRESET_AUTO]
            if capabilities.auto == AUTO_SILENT:
                self._attr_preset_modes.append(PRESET_SILENT)

    @property
    def is_on(self) -> bool:
        """Return whether the purifier is running."""
        return self.device.is_on

    @property
    def percentage(self) -> int | None:
        """Return the fan speed as a percentage."""
        device = self.device
        if not device.is_on:
            return 0
        if device.fan_speed is None:
            return None
        speed = min(max(device.fan_speed, 1), self._speed_range[1])
        return ranged_value_to_percentage(self._speed_range, speed)

    @property
    def preset_mode(self) -> str | None:
        """Return the active Auto Protect preset, if any."""
        device = self.device
        if not self._attr_preset_modes or not device.is_smart:
            return None
        if device.silent and PRESET_SILENT in self._attr_preset_modes:
            return PRESET_SILENT
        return PRESET_AUTO

    async def _async_command(self, command: Any, **optimistic: Any) -> None:
        """Send a command and reflect the expected result right away."""
        try:
            await command
        except MolekuleError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="command_failed",
                translation_placeholders={"error": str(err)},
            ) from err
        device = self.device
        for attribute, value in optimistic.items():
            setattr(device, attribute, value)
        self.async_write_ha_state()
        # Confirm against the cloud once it has had time to catch up.
        await self.coordinator.async_request_refresh()

    async def async_turn_on(
        self,
        percentage: int | None = None,
        preset_mode: str | None = None,
        **kwargs: Any,
    ) -> None:
        """Turn the purifier on, optionally with a speed or preset."""
        client = self.coordinator.client
        if not self.device.is_on:
            # Restore whatever mode the purifier was in before it was turned
            # off; the next refresh reports the real one.
            await self._async_command(
                client.async_set_power(self._serial, True), mode="manual"
            )
        if preset_mode is not None:
            await self.async_set_preset_mode(preset_mode)
        elif percentage is not None:
            await self.async_set_percentage(percentage)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Turn the purifier off."""
        await self._async_command(
            self.coordinator.client.async_set_power(self._serial, False),
            mode=MODE_OFF,
        )

    async def async_set_percentage(self, percentage: int) -> None:
        """Set a manual fan speed."""
        if percentage == 0:
            await self.async_turn_off()
            return
        client = self.coordinator.client
        if not self.device.is_on:
            await self._async_command(
                client.async_set_power(self._serial, True), mode="manual"
            )
        speed = math.ceil(percentage_to_ranged_value(self._speed_range, percentage))
        await self._async_command(
            client.async_set_fan_speed(self._serial, speed),
            fan_speed=speed,
            mode="manual",
        )

    async def async_set_preset_mode(self, preset_mode: str) -> None:
        """Enable Auto Protect."""
        client = self.coordinator.client
        if not self.device.is_on:
            await self._async_command(
                client.async_set_power(self._serial, True), mode="manual"
            )
        silent: bool | None = None
        if self.device.capabilities.auto == AUTO_SILENT:
            silent = preset_mode == PRESET_SILENT
        await self._async_command(
            client.async_enable_smart_mode(self._serial, silent),
            mode=MODE_SMART,
            silent=bool(silent),
        )
