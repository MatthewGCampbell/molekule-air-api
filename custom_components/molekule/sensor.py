"""Sensor platform for Molekule purifiers."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    CONCENTRATION_PARTS_PER_BILLION,
    CONCENTRATION_PARTS_PER_MILLION,
    PERCENTAGE,
    EntityCategory,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.typing import StateType

from .api import MolekuleDevice
from .const import AQ_FULL, AQ_NONE, AQI_LEVELS
from .coordinator import MolekuleConfigEntry, MolekuleCoordinator
from .entity import MolekuleEntity, async_add_new_devices

try:
    from homeassistant.const import UnitOfDensity

    MICROGRAMS_PER_CUBIC_METER = UnitOfDensity.MICROGRAMS_PER_CUBIC_METER
except ImportError:  # Home Assistant releases without UnitOfDensity
    from homeassistant.const import (
        CONCENTRATION_MICROGRAMS_PER_CUBIC_METER as MICROGRAMS_PER_CUBIC_METER,
    )

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class MolekuleSensorDescription(SensorEntityDescription):
    """Describes a Molekule sensor."""

    value_fn: Callable[[MolekuleDevice], StateType]
    supported_fn: Callable[[MolekuleDevice], bool] = lambda device: True
    requires_online: bool = True


def _reading(kind: str) -> Callable[[MolekuleDevice], StateType]:
    return lambda device: device.air_quality.get(kind)


def _has_aq(device: MolekuleDevice) -> bool:
    return device.capabilities.air_quality != AQ_NONE


def _has_full_aq(device: MolekuleDevice) -> bool:
    return device.capabilities.air_quality == AQ_FULL


SENSORS: tuple[MolekuleSensorDescription, ...] = (
    MolekuleSensorDescription(
        key="filter_life",
        translation_key="filter_life",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda device: device.filter_life,
        requires_online=False,
    ),
    MolekuleSensorDescription(
        key="air_quality",
        translation_key="air_quality",
        device_class=SensorDeviceClass.ENUM,
        options=[level.replace(" ", "_") for level in AQI_LEVELS],
        value_fn=lambda device: (
            device.aqi.replace(" ", "_") if device.aqi in AQI_LEVELS else None
        ),
        supported_fn=_has_aq,
    ),
    MolekuleSensorDescription(
        key="pm25",
        device_class=SensorDeviceClass.PM25,
        native_unit_of_measurement=MICROGRAMS_PER_CUBIC_METER,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=_reading("PM2_5"),
        supported_fn=_has_aq,
    ),
    MolekuleSensorDescription(
        key="pm10",
        device_class=SensorDeviceClass.PM10,
        native_unit_of_measurement=MICROGRAMS_PER_CUBIC_METER,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=_reading("PM10"),
        supported_fn=_has_full_aq,
    ),
    MolekuleSensorDescription(
        key="voc",
        device_class=SensorDeviceClass.VOLATILE_ORGANIC_COMPOUNDS_PARTS,
        native_unit_of_measurement=CONCENTRATION_PARTS_PER_BILLION,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=_reading("TVOC"),
        supported_fn=_has_full_aq,
    ),
    MolekuleSensorDescription(
        key="co2",
        device_class=SensorDeviceClass.CO2,
        native_unit_of_measurement=CONCENTRATION_PARTS_PER_MILLION,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=_reading("CO2"),
        supported_fn=_has_full_aq,
    ),
    MolekuleSensorDescription(
        key="humidity",
        device_class=SensorDeviceClass.HUMIDITY,
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=_reading("RH"),
        supported_fn=_has_full_aq,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: MolekuleConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the purifier sensors."""
    coordinator = entry.runtime_data

    def _add(devices: list[MolekuleDevice]) -> None:
        async_add_entities(
            MolekuleSensor(coordinator, device.serial_number, description)
            for device in devices
            for description in SENSORS
            if description.supported_fn(device)
        )

    entry.async_on_unload(async_add_new_devices(coordinator, _add))


class MolekuleSensor(MolekuleEntity, SensorEntity):
    """A reading from a Molekule purifier."""

    entity_description: MolekuleSensorDescription

    def __init__(
        self,
        coordinator: MolekuleCoordinator,
        serial_number: str,
        description: MolekuleSensorDescription,
    ) -> None:
        """Initialize."""
        super().__init__(coordinator, serial_number, description.key)
        self.entity_description = description
        self._requires_online = description.requires_online

    @property
    def native_value(self) -> StateType:
        """Return the reading."""
        return self.entity_description.value_fn(self.device)
