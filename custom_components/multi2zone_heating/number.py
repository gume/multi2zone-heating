"""Numbers exposed by Multi2Zone Heating."""

from __future__ import annotations

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .coordinator import Multi2ZoneCoordinator
from .entity import Multi2ZoneEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator: Multi2ZoneCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([KeepAliveIntervalNumber(coordinator)])


class KeepAliveIntervalNumber(Multi2ZoneEntity, NumberEntity):
    _attr_icon = "mdi:timer-sync-outline"
    _attr_native_min_value = 10
    _attr_native_max_value = 3600
    _attr_native_step = 5
    _attr_native_unit_of_measurement = UnitOfTime.SECONDS
    _attr_mode = NumberMode.BOX

    def __init__(self, coordinator: Multi2ZoneCoordinator) -> None:
        super().__init__(coordinator, "keep_alive_interval", "Keep-alive interval")

    @property
    def native_value(self) -> float:
        return float(self.coordinator.options.keep_alive_interval)

    async def async_set_native_value(self, value: float) -> None:
        self.coordinator.set_keep_alive_interval(int(value))
        self.async_write_ha_state()
