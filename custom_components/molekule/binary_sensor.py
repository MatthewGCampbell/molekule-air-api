"""Binary sensor platform for Molekule purifiers."""

from __future__ import annotations

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .api import MolekuleDevice
from .coordinator import MolekuleConfigEntry, MolekuleCoordinator
from .entity import MolekuleEntity, async_add_new_devices

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: MolekuleConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the purifier binary sensors."""
    coordinator = entry.runtime_data

    def _add(devices: list[MolekuleDevice]) -> None:
        async_add_entities(
            MolekuleOnlineSensor(coordinator, device.serial_number)
            for device in devices
        )

    entry.async_on_unload(async_add_new_devices(coordinator, _add))


class MolekuleOnlineSensor(MolekuleEntity, BinarySensorEntity):
    """Whether the purifier is connected to the Molekule cloud."""

    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _requires_online = False

    def __init__(self, coordinator: MolekuleCoordinator, serial_number: str) -> None:
        """Initialize."""
        super().__init__(coordinator, serial_number, "online")

    @property
    def is_on(self) -> bool:
        """Return whether the purifier is online."""
        return self.device.online
