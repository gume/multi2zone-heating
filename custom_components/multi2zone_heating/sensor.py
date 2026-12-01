"""Sensors exposed by Multi2Zone Heating."""

from __future__ import annotations

from homeassistant.components.sensor import SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .coordinator import Multi2ZoneCoordinator
from .entity import CircuitEntity, ExternalCircuitEntity, Multi2ZoneEntity, RoomEntity
from .models import BoilerInhibitReason


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator: Multi2ZoneCoordinator = hass.data[DOMAIN][entry.entry_id]
    entities: list[SensorEntity] = [
        SystemStateSensor(coordinator),
        BoilerStateSensor(coordinator),
        BoilerInhibitReasonSensor(coordinator),
        ParityReasonsSensor(coordinator),
        ExternalCircuitsSensor(coordinator),
    ]
    for room in coordinator.config.rooms:
        entities.extend(
            [
                RoomStateSensor(coordinator, room.id),
                RoomReasonSensor(coordinator, room.id),
            ]
        )
    for circuit in coordinator.config.managed_circuits:
        entities.append(CircuitStateSensor(coordinator, circuit.id))
    for circuit in coordinator.config.external_circuits:
        entities.append(ExternalCircuitStateSensor(coordinator, circuit.id))
    async_add_entities(entities)


class RoomStateSensor(RoomEntity, SensorEntity):
    _attr_icon = "mdi:home-thermometer"

    def __init__(self, coordinator, room_id):
        super().__init__(coordinator, room_id, "state", "State")

    @property
    def native_value(self) -> str | None:
        decision = self.room_decision
        return decision.state.value if decision else None

    @property
    def extra_state_attributes(self) -> dict:
        decision = self.room_decision
        if decision is None:
            return {}
        return {
            "enabled": decision.enabled,
            "request": decision.request,
            "wants_heat": decision.wants_heat,
            "demand": decision.demand,
            "heating": decision.heating,
            "inhibit": decision.inhibit,
            "inhibit_reason": decision.inhibit_reason.value,
            "parity": decision.parity,
            "parity_reason": decision.parity_reason.value,
            "gate_open_effective": decision.gate_open_effective,
            "gate_fault": decision.gate_fault,
        }


class RoomReasonSensor(RoomEntity, SensorEntity):
    _attr_icon = "mdi:text-box-search"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator, room_id):
        super().__init__(coordinator, room_id, "reason", "Reason")

    @property
    def native_value(self) -> str | None:
        decision = self.room_decision
        return decision.inhibit_reason.value if decision else None

    @property
    def extra_state_attributes(self) -> dict:
        decision = self.room_decision
        if decision is None:
            return {}
        return {"parity_reason": decision.parity_reason.value}


class CircuitStateSensor(CircuitEntity, SensorEntity):
    _attr_icon = "mdi:pipe-valve"

    def __init__(self, coordinator, circuit_id):
        super().__init__(coordinator, circuit_id, "state", "State")

    @property
    def native_value(self) -> str | None:
        decision = self.circuit_decision
        return decision.state.value if decision else None

    @property
    def extra_state_attributes(self) -> dict:
        decision = self.circuit_decision
        if decision is None:
            return {}
        return {
            "demand": decision.demand,
            "desired_on": decision.desired_on,
            "active": decision.active,
            "overrun": decision.overrun,
            "external_overrun": decision.external_overrun,
            "healthy": decision.health_ok,
            "health_reason": decision.health_reason,
            "parity": decision.parity.value,
        }


class ExternalCircuitStateSensor(ExternalCircuitEntity, SensorEntity):
    _attr_icon = "mdi:transmission-tower"

    def __init__(self, coordinator, circuit_id):
        super().__init__(coordinator, circuit_id, "state", "State")

    @property
    def native_value(self) -> str | None:
        decision = self.circuit_decision
        return decision.state.value if decision else None

    @property
    def extra_state_attributes(self) -> dict:
        decision = self.circuit_decision
        if decision is None:
            return {}
        return {
            "on": decision.on,
            "available": decision.available,
            "managed": False,
            "display_only": True,
        }


class SystemStateSensor(Multi2ZoneEntity, SensorEntity):
    _attr_icon = "mdi:home-lightning-bolt"

    def __init__(self, coordinator):
        super().__init__(coordinator, "state", "State")

    @property
    def native_value(self) -> str | None:
        return self.coordinator.data.state.value if self.coordinator.data else None

    @property
    def extra_state_attributes(self) -> dict:
        data = self.coordinator.data
        if data is None:
            return {}
        return {
            "boiler_demand": data.boiler.demand,
            "boiler_active": data.boiler.active,
            "parity_reasons": [reason.value for reason in data.parity_reasons],
        }


class BoilerStateSensor(Multi2ZoneEntity, SensorEntity):
    _attr_icon = "mdi:water-boiler"

    def __init__(self, coordinator):
        super().__init__(coordinator, "boiler_state", "Boiler state")

    @property
    def native_value(self) -> str | None:
        return self.coordinator.data.boiler.state.value if self.coordinator.data else None

    @property
    def extra_state_attributes(self) -> dict:
        boiler = self.coordinator.data.boiler if self.coordinator.data else None
        if boiler is None:
            return {}
        return {
            "mode": boiler.mode.value,
            "demand": boiler.demand,
            "desired_on": boiler.desired_on,
            "active": boiler.active,
            "inhibited": boiler.inhibited,
            "inhibit_reason": boiler.inhibit_reason.value,
            "health_ok": boiler.health_ok,
            "health_reason": boiler.health_reason,
        }


class BoilerInhibitReasonSensor(Multi2ZoneEntity, SensorEntity):
    _attr_icon = "mdi:information-outline"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator):
        super().__init__(coordinator, "boiler_inhibit_reason", "Boiler inhibit reason")

    @property
    def native_value(self) -> str | None:
        if self.coordinator.data is None:
            return None
        boiler = self.coordinator.data.boiler
        # an unavailable device names the entity that could not be read, so the
        # reason is actionable instead of just "unavailable"
        if (
            boiler.inhibit_reason is BoilerInhibitReason.UNAVAILABLE
            and boiler.health_reason
        ):
            return boiler.health_reason
        return boiler.inhibit_reason.value


class ParityReasonsSensor(Multi2ZoneEntity, SensorEntity):
    _attr_icon = "mdi:scale-unbalanced"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator):
        super().__init__(coordinator, "parity_reasons", "Parity reasons")

    @property
    def native_value(self) -> str:
        data = self.coordinator.data
        if not data or not data.parity_reasons:
            return "none"
        return ",".join(reason.value for reason in data.parity_reasons)

    @property
    def extra_state_attributes(self) -> dict:
        data = self.coordinator.data
        if data is None:
            return {}
        return {
            "reasons": [reason.value for reason in data.parity_reasons],
            "rooms": {
                room_id: room.parity_reason.value
                for room_id, room in data.rooms.items()
                if room.parity
            },
            "circuits": {
                circuit_id: circuit.parity.value
                for circuit_id, circuit in data.circuits.items()
                if circuit.parity.value != "none"
            },
        }


class ExternalCircuitsSensor(Multi2ZoneEntity, SensorEntity):
    _attr_icon = "mdi:transmission-tower"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator):
        super().__init__(coordinator, "external_circuits", "External circuits")

    @property
    def native_value(self) -> int:
        data = self.coordinator.data
        if not data:
            return 0
        return sum(1 for circuit in data.external_circuits.values() if circuit.on)

    @property
    def extra_state_attributes(self) -> dict:
        data = self.coordinator.data
        if data is None:
            return {}
        return {
            "circuits": {
                circuit_id: {
                    "name": circuit.name,
                    "on": circuit.on,
                    "available": circuit.available,
                    "state": circuit.state.value,
                }
                for circuit_id, circuit in data.external_circuits.items()
            }
        }
