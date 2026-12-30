"""Sensors for imported IDMate vehicles."""

from __future__ import annotations

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    DEGREE,
    PERCENTAGE,
    UnitOfElectricCurrent,
    UnitOfElectricPotential,
    UnitOfLength,
    UnitOfPower,
    UnitOfSpeed,
    UnitOfTemperature,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .entity import IdmateVehicleEntity, add_when_known

_M = SensorStateClass.MEASUREMENT

SENSORS: tuple[SensorEntityDescription, ...] = (
    SensorEntityDescription(key="soc", name="State of charge", native_unit_of_measurement=PERCENTAGE, device_class=SensorDeviceClass.BATTERY, state_class=_M),
    SensorEntityDescription(key="speed", name="Speed", native_unit_of_measurement=UnitOfSpeed.KILOMETERS_PER_HOUR, device_class=SensorDeviceClass.SPEED, suggested_display_precision=0, state_class=_M),
    SensorEntityDescription(key="power", name="Power", native_unit_of_measurement=UnitOfPower.KILO_WATT, device_class=SensorDeviceClass.POWER, suggested_display_precision=1, state_class=_M),
    SensorEntityDescription(key="range_km", name="Range", native_unit_of_measurement=UnitOfLength.KILOMETERS, device_class=SensorDeviceClass.DISTANCE, suggested_display_precision=0, state_class=_M),
    SensorEntityDescription(key="odometer", name="Odometer", native_unit_of_measurement=UnitOfLength.KILOMETERS, device_class=SensorDeviceClass.DISTANCE, suggested_display_precision=0, state_class=SensorStateClass.TOTAL_INCREASING),
    SensorEntityDescription(key="heading", name="Heading", native_unit_of_measurement=DEGREE, state_class=_M, icon="mdi:compass"),
    SensorEntityDescription(key="voltage", name="Voltage", native_unit_of_measurement=UnitOfElectricPotential.VOLT, device_class=SensorDeviceClass.VOLTAGE, state_class=_M),
    SensorEntityDescription(key="current", name="Current", native_unit_of_measurement=UnitOfElectricCurrent.AMPERE, device_class=SensorDeviceClass.CURRENT, state_class=_M),
    SensorEntityDescription(key="bat_temp", name="Battery temperature", native_unit_of_measurement=UnitOfTemperature.CELSIUS, device_class=SensorDeviceClass.TEMPERATURE, state_class=_M),
    SensorEntityDescription(key="ext_temp", name="Outside temperature", native_unit_of_measurement=UnitOfTemperature.CELSIUS, device_class=SensorDeviceClass.TEMPERATURE, state_class=_M),
    SensorEntityDescription(key="esp_battery", name="Logger battery", native_unit_of_measurement=PERCENTAGE, device_class=SensorDeviceClass.BATTERY, state_class=_M),
    SensorEntityDescription(key="lte_signal", name="LTE signal", native_unit_of_measurement=PERCENTAGE, state_class=_M, icon="mdi:signal"),
    SensorEntityDescription(key="operator", name="Mobile operator", icon="mdi:sim"),
)


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator = hass.data[DOMAIN][entry.entry_id][1]

    def _maker(desc: SensorEntityDescription):
        return lambda device, vehicle: IdmateSensor(coordinator, entry.entry_id, device, vehicle, desc)

    add_when_known(
        hass, entry, coordinator, async_add_entities, "sensor",
        [(desc.key, (desc.key,), _maker(desc)) for desc in SENSORS],
    )


class IdmateSensor(IdmateVehicleEntity, SensorEntity):
    """A single field of an imported vehicle."""

    def __init__(self, coordinator, entry_id, device, vehicle, description):
        super().__init__(coordinator, entry_id, device, vehicle)
        self.entity_description = description
        self._attr_unique_id = f"{entry_id}_{device}_{description.key}"

    @property
    def native_value(self):
        return self._state.get(self.entity_description.key)

    @property
    def available(self) -> bool:
        return super().available and self._state.get(self.entity_description.key) is not None
