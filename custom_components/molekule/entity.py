"""Base entity for Molekule."""

from __future__ import annotations

from collections.abc import Callable

from homeassistant.core import callback
from homeassistant.helpers.device_registry import CONNECTION_NETWORK_MAC, DeviceInfo
from homeassistant.helpers.device_registry import format_mac
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .api import MolekuleDevice
from .const import DOMAIN, MANUFACTURER, MODEL_NAMES
from .coordinator import MolekuleCoordinator


class MolekuleEntity(CoordinatorEntity[MolekuleCoordinator]):
    """An entity belonging to one purifier."""

    _attr_has_entity_name = True
    # Entities that describe the purifier itself stay available when it drops
    # offline; everything else follows the purifier's connection.
    _requires_online = True

    def __init__(
        self, coordinator: MolekuleCoordinator, serial_number: str, key: str
    ) -> None:
        """Initialize."""
        super().__init__(coordinator)
        self._serial = serial_number
        self._attr_unique_id = f"{serial_number}_{key}"
        device = self.device
        info = DeviceInfo(
            identifiers={(DOMAIN, serial_number)},
            manufacturer=MANUFACTURER,
            name=device.name,
            model=MODEL_NAMES.get(device.model or "", device.model),
            model_id=device.model,
            serial_number=serial_number,
            sw_version=device.firmware_version,
        )
        if device.mac_address:
            info["connections"] = {
                (CONNECTION_NETWORK_MAC, format_mac(device.mac_address))
            }
        self._attr_device_info = info

    @property
    def device(self) -> MolekuleDevice:
        """Return the current state of this entity's purifier."""
        return self.coordinator.data[self._serial]

    @property
    def available(self) -> bool:
        """Return whether the entity has usable data."""
        if not super().available or self._serial not in self.coordinator.data:
            return False
        return self.device.online or not self._requires_online


@callback
def async_add_new_devices(
    coordinator: MolekuleCoordinator,
    add: Callable[[list[MolekuleDevice]], None],
) -> Callable[[], None]:
    """Call add() for current devices and for any that appear later."""
    known: set[str] = set()

    @callback
    def _check() -> None:
        new = [d for serial, d in coordinator.data.items() if serial not in known]
        if new:
            known.update(d.serial_number for d in new)
            add(new)

    _check()
    return coordinator.async_add_listener(_check)
