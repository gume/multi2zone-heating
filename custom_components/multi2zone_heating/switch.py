"""Switches exposed by Multi2Zone Heating."""

from __future__ import annotations

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .coordinator import Multi2ZoneCoordinator
from .entity import Multi2ZoneEntity, RoomEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator: Multi2ZoneCoordinator = hass.data[DOMAIN][entry.entry_id]
    entities: list[SwitchEntity] = [
        SystemAutomationSwitch(coordinator),
        KeepAliveSwitch(coordinator),
    ]
    for room in coordinator.config.rooms:
        entities.append(RoomHeatingSwitch(coordinator, room.id))
        entities.append(RoomHeatRequestSwitch(coordinator, room.id))
        entities.append(RoomInhibitionSwitch(coordinator, room.id))
    async_add_entities(entities)


class SystemAutomationSwitch(Multi2ZoneEntity, SwitchEntity):
    """Master switch for the control logic."""

    _attr_icon = "mdi:heating-coil"

    def __init__(self, coordinator: Multi2ZoneCoordinator) -> None:
        super().__init__(coordinator, "automation", "Automation")

    @property
    def is_on(self) -> bool:
        return self.coordinator.config.automation_enabled

    async def async_turn_on(self, **kwargs) -> None:
        self.coordinator.set_automation_enabled(True)

    async def async_turn_off(self, **kwargs) -> None:
        self.coordinator.set_automation_enabled(False)


class KeepAliveSwitch(Multi2ZoneEntity, SwitchEntity):
    """Enable periodic re-assertion of the circuit commands."""

    _attr_icon = "mdi:heart-pulse"

    def __init__(self, coordinator: Multi2ZoneCoordinator) -> None:
        super().__init__(coordinator, "keep_alive", "Keep-alive")

    @property
    def is_on(self) -> bool:
        return self.coordinator.options.keep_alive_enabled

    async def async_turn_on(self, **kwargs) -> None:
        self.coordinator.set_keep_alive_enabled(True)

    async def async_turn_off(self, **kwargs) -> None:
        self.coordinator.set_keep_alive_enabled(False)


class RoomHeatingSwitch(RoomEntity, SwitchEntity):
    """User enable switch for a room."""

    _attr_icon = "mdi:radiator"

    def __init__(self, coordinator: Multi2ZoneCoordinator, room_id: str) -> None:
        super().__init__(coordinator, room_id, "heating", "Heating enabled")

    @property
    def is_on(self) -> bool:
        return self.coordinator.room_enabled.get(self.room_id, False)

    async def async_turn_on(self, **kwargs) -> None:
        self.coordinator.set_room_enabled(self.room_id, True)
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs) -> None:
        self.coordinator.set_room_enabled(self.room_id, False)
        self.async_write_ha_state()


class RoomHeatRequestSwitch(RoomEntity, SwitchEntity):
    """Heat demand switch a room thermostat operates.

    It is the room's request source when the room has no external request
    entity: on means the room asks for heat.  A VTherm (or a generic
    thermostat) uses it as its heater switch.
    """

    _attr_icon = "mdi:heat-wave"

    def __init__(self, coordinator: Multi2ZoneCoordinator, room_id: str) -> None:
        super().__init__(coordinator, room_id, "heat_request", "Heat request")

    @property
    def is_on(self) -> bool:
        return self.coordinator.heat_request.get(self.room_id, False)

    @property
    def extra_state_attributes(self) -> dict:
        """Say whether this switch is the demand source or only an actuator.

        A room with an external request entity never reads this switch, so
        toggling it does nothing.  Leaving that unwritten invites the reader to
        think the room is not asking for heat while it is.
        """

        room = self.coordinator.config.rooms_by_id.get(self.room_id)
        source = room.request_entity_id if room else None
        return {
            "used_as_request_source": source is None,
            "request_source": source or self.entity_id,
        }

    async def async_turn_on(self, **kwargs) -> None:
        self.coordinator.set_room_heat_request(self.room_id, True)
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs) -> None:
        self.coordinator.set_room_heat_request(self.room_id, False)
        self.async_write_ha_state()


class RoomInhibitionSwitch(RoomEntity, SwitchEntity):
    """Inhibition output read by VTherm.

    Turning it on adds a manual inhibition.  Turning it off clears the manual
    part; the integration can still keep it on because of a fault or because
    heat is not being delivered.
    """

    _attr_icon = "mdi:cancel"

    def __init__(self, coordinator: Multi2ZoneCoordinator, room_id: str) -> None:
        super().__init__(coordinator, room_id, "inhibition", "Inhibition")

    @property
    def is_on(self) -> bool:
        decision = self.room_decision
        return bool(decision and decision.inhibit)

    @property
    def extra_state_attributes(self) -> dict:
        decision = self.room_decision
        if decision is None:
            return {}
        return {
            "reason": decision.inhibit_reason.value,
            "manual": self.coordinator.manual_inhibit.get(self.room_id, False),
            "demand": decision.demand,
            "heating": decision.heating,
        }

    async def async_turn_on(self, **kwargs) -> None:
        self.coordinator.set_manual_inhibit(self.room_id, True)
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs) -> None:
        self.coordinator.set_manual_inhibit(self.room_id, False)
        self.async_write_ha_state()
