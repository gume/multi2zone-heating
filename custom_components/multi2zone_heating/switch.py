"""Switches exposed by Multi2Zone Heating."""

from __future__ import annotations

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import STATE_ON
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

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


class RoomHeatRequestSwitch(RoomEntity, RestoreEntity, SwitchEntity):
    """The room's switch, in whichever of its two roles applies.

    A room asks for heat either through a thermostat or through this switch, and
    never both.  When the room has a thermostat, this switch is only the plug
    that thermostat cycles to express its duty cycle: the integration reads the
    thermostat and never this entity, so its on/off history is regulation, not a
    request.  When the room has no thermostat, this switch *is* the heat request
    and is read on every cycle.

    ``role`` says which one it is, and the name follows: a switch nobody reads
    should not be called a heat request.  The unique id keeps the historical
    ``heat_request`` key so an installed thermostat keeps finding its underlying
    switch.
    """

    _attr_icon = "mdi:heat-wave"

    def __init__(self, coordinator: Multi2ZoneCoordinator, room_id: str) -> None:
        room = coordinator.config.rooms_by_id[room_id]
        self._is_source = room.request_entity_id is None
        super().__init__(
            coordinator,
            room_id,
            "heat_request",
            "Heat request" if self._is_source else "Virtual heater",
        )

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if self._is_source:
            # A request must start clean: after a restart nothing asks for heat
            # until a thermostat says so.
            return
        last_state = await self.async_get_last_state()
        if last_state is not None and last_state.state == STATE_ON:
            self.coordinator.heat_request[self.room_id] = True

    @property
    def is_on(self) -> bool:
        return self.coordinator.heat_request.get(self.room_id, False)

    @property
    def extra_state_attributes(self) -> dict:
        return {
            "role": "request source" if self._is_source else "actuator",
            "read_as_request": self._is_source,
            "request_source": self.room.request_entity_id or self.entity_id,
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
