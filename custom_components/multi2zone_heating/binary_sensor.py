"""Binary sensors exposed by Multi2Zone Heating.

A problem binary sensor shows ``OK`` while it is off, so every entity here is
named after the check it performs rather than after the fault it reports:
``Gate check: OK`` says the gate is fine, where ``Gate fault: OK`` reads as
though the gate has a fault.  The device classes, and what each sensor means
when it is on, are unchanged.
"""

from __future__ import annotations

import time

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .coordinator import Multi2ZoneCoordinator
from .entity import CircuitEntity, ExternalCircuitEntity, Multi2ZoneEntity, RoomEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator: Multi2ZoneCoordinator = hass.data[DOMAIN][entry.entry_id]
    entities: list[BinarySensorEntity] = [
        BoilerInhibitedBinarySensor(coordinator),
        UnexpectedBoilerBinarySensor(coordinator),
        SystemParityBinarySensor(coordinator),
    ]
    for room in coordinator.config.rooms:
        entities.extend(
            [
                RoomDemandBinarySensor(coordinator, room.id),
                RoomHeatingBinarySensor(coordinator, room.id),
                RoomHeatWithoutDemandBinarySensor(coordinator, room.id),
                RoomGateOpenBinarySensor(coordinator, room.id),
                RoomGateFaultBinarySensor(coordinator, room.id),
            ]
        )
    for circuit in coordinator.config.managed_circuits:
        entities.extend(
            [
                CircuitDemandBinarySensor(coordinator, circuit.id),
                CircuitActiveBinarySensor(coordinator, circuit.id),
                CircuitHealthyBinarySensor(coordinator, circuit.id),
            ]
        )
    for circuit in coordinator.config.external_circuits:
        entities.append(ExternalCircuitActiveBinarySensor(coordinator, circuit.id))
    async_add_entities(entities)


class RoomDemandBinarySensor(RoomEntity, BinarySensorEntity):
    _attr_device_class = BinarySensorDeviceClass.POWER
    _attr_icon = "mdi:fire"

    def __init__(self, coordinator, room_id):
        super().__init__(coordinator, room_id, "demand", "Demand")

    @property
    def is_on(self) -> bool:
        decision = self.room_decision
        return bool(decision and decision.demand)

    @property
    def extra_state_attributes(self) -> dict:
        """Show what the thermostat asks and how it became a demand.

        ``request`` is the thermostat's own answer; ``demand`` (the state) is
        what the plant honours after enable, inhibition, health, debounce and
        hold.  The two differ by design, so both are published.
        """

        decision = self.room_decision
        if decision is None:
            return {}
        timings = self.coordinator.config.timings
        latch = self.coordinator.state.rooms.get(self.room_id)
        hold_remaining = 0.0
        if latch is not None and latch.last_request_at is not None:
            held = timings.demand_hold - (time.monotonic() - latch.last_request_at)
            hold_remaining = round(max(0.0, held), 1)
        return {
            "request": decision.request,
            "request_source": self.room.request_entity_id,
            "wants_heat": decision.wants_heat,
            "demand_debounce": timings.demand_debounce,
            "demand_hold": timings.demand_hold,
            "hold_remaining": hold_remaining,
            "gate_open_effective": decision.gate_open_effective,
            "state": decision.state.value,
        }


class RoomHeatingBinarySensor(RoomEntity, BinarySensorEntity):
    _attr_device_class = BinarySensorDeviceClass.HEAT
    _attr_icon = "mdi:radiator"

    def __init__(self, coordinator, room_id):
        super().__init__(coordinator, room_id, "heating_active", "Heating active")

    @property
    def is_on(self) -> bool:
        decision = self.room_decision
        return bool(decision and decision.heating)


class RoomHeatWithoutDemandBinarySensor(RoomEntity, BinarySensorEntity):
    _attr_device_class = BinarySensorDeviceClass.PROBLEM
    _attr_icon = "mdi:thermometer-alert"

    def __init__(self, coordinator, room_id):
        super().__init__(
            coordinator, room_id, "heat_without_demand", "Heat matches demand"
        )

    @property
    def is_on(self) -> bool:
        decision = self.room_decision
        return bool(decision and decision.parity_reason.value == "heat_without_demand")


class RoomGateOpenBinarySensor(RoomEntity, BinarySensorEntity):
    _attr_device_class = BinarySensorDeviceClass.OPENING
    _attr_icon = "mdi:gate-open"

    def __init__(self, coordinator, room_id):
        super().__init__(coordinator, room_id, "gate_open", "Gate open")

    @property
    def is_on(self) -> bool:
        decision = self.room_decision
        return bool(decision and decision.gate_open_effective)

    @property
    def extra_state_attributes(self) -> dict:
        decision = self.room_decision
        if decision is None:
            return {}
        return {
            "gates": [
                {
                    "id": gate.id,
                    "open": gate.open,
                    "fault": gate.fault,
                    "commanded_open": gate.commanded_open,
                    "reason": gate.reason,
                }
                for gate in decision.gate_commands
            ]
        }


class RoomGateFaultBinarySensor(RoomEntity, BinarySensorEntity):
    _attr_device_class = BinarySensorDeviceClass.PROBLEM
    _attr_icon = "mdi:gate-alert"

    def __init__(self, coordinator, room_id):
        super().__init__(coordinator, room_id, "gate_fault", "Gate check")

    @property
    def is_on(self) -> bool:
        decision = self.room_decision
        return bool(decision and decision.gate_fault)


class CircuitDemandBinarySensor(CircuitEntity, BinarySensorEntity):
    _attr_device_class = BinarySensorDeviceClass.POWER
    _attr_icon = "mdi:call-made"

    def __init__(self, coordinator, circuit_id):
        super().__init__(coordinator, circuit_id, "demand", "Demand")

    @property
    def is_on(self) -> bool:
        decision = self.circuit_decision
        return bool(decision and decision.demand)


class CircuitActiveBinarySensor(CircuitEntity, BinarySensorEntity):
    _attr_device_class = BinarySensorDeviceClass.POWER
    _attr_icon = "mdi:pump"

    def __init__(self, coordinator, circuit_id):
        super().__init__(coordinator, circuit_id, "active", "Active")

    @property
    def is_on(self) -> bool:
        decision = self.circuit_decision
        return bool(decision and decision.active)


class CircuitHealthyBinarySensor(CircuitEntity, BinarySensorEntity):
    _attr_icon = "mdi:heart-pulse"

    def __init__(self, coordinator, circuit_id):
        super().__init__(coordinator, circuit_id, "healthy", "Healthy")

    @property
    def is_on(self) -> bool:
        decision = self.circuit_decision
        return bool(decision and decision.health_ok)

    @property
    def extra_state_attributes(self) -> dict:
        decision = self.circuit_decision
        if decision is None:
            return {}
        return {"health_reason": decision.health_reason}


class ExternalCircuitActiveBinarySensor(ExternalCircuitEntity, BinarySensorEntity):
    _attr_device_class = BinarySensorDeviceClass.POWER
    _attr_icon = "mdi:transmission-tower"

    def __init__(self, coordinator, circuit_id):
        super().__init__(coordinator, circuit_id, "active", "Active")

    @property
    def is_on(self) -> bool:
        decision = self.circuit_decision
        return bool(decision and decision.on)

    @property
    def extra_state_attributes(self) -> dict:
        return {"managed": False, "display_only": True}


class BoilerInhibitedBinarySensor(Multi2ZoneEntity, BinarySensorEntity):
    _attr_device_class = BinarySensorDeviceClass.PROBLEM
    _attr_icon = "mdi:boiler-off"

    def __init__(self, coordinator):
        super().__init__(coordinator, "boiler_inhibited", "Boiler inhibition")

    @property
    def is_on(self) -> bool:
        return bool(self.coordinator.data and self.coordinator.data.boiler.inhibited)

    @property
    def extra_state_attributes(self) -> dict:
        if self.coordinator.data is None:
            return {}
        boiler = self.coordinator.data.boiler
        return {
            "reason": boiler.inhibit_reason.value,
            "health_reason": boiler.health_reason,
            "mode": boiler.mode.value,
            "demand": boiler.demand,
            "active": boiler.active,
        }


class UnexpectedBoilerBinarySensor(Multi2ZoneEntity, BinarySensorEntity):
    _attr_device_class = BinarySensorDeviceClass.PROBLEM
    _attr_icon = "mdi:alert"

    def __init__(self, coordinator):
        super().__init__(coordinator, "unexpected_boiler", "Boiler follows demand")

    @property
    def is_on(self) -> bool:
        return bool(self.coordinator.data and self.coordinator.data.boiler.unexpected_on)


class SystemParityBinarySensor(Multi2ZoneEntity, BinarySensorEntity):
    _attr_device_class = BinarySensorDeviceClass.PROBLEM
    _attr_icon = "mdi:scale-unbalanced"

    def __init__(self, coordinator):
        super().__init__(coordinator, "parity", "Parity check")

    @property
    def is_on(self) -> bool:
        return bool(self.coordinator.data and self.coordinator.data.parity_reasons)

    @property
    def extra_state_attributes(self) -> dict:
        if self.coordinator.data is None:
            return {}
        return {
            "reasons": [reason.value for reason in self.coordinator.data.parity_reasons]
        }
