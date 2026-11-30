"""Shared entity base classes and device information."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import Multi2ZoneCoordinator


class Multi2ZoneEntity(CoordinatorEntity[Multi2ZoneCoordinator]):
    """Base entity bound to one config entry."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: Multi2ZoneCoordinator, key: str, name: str) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.entry.entry_id}_{key}"
        self._attr_name = name
        self._key = key

    @property
    def system_device_info(self) -> DeviceInfo:
        return DeviceInfo(
            identifiers={(DOMAIN, self.coordinator.entry.entry_id)},
            name=self.coordinator.config.name,
            manufacturer="Multi2Zone",
            model="Heating coordinator",
            sw_version="0.1.0",
        )

    @property
    def device_info(self) -> DeviceInfo:
        return self.system_device_info


class RoomEntity(Multi2ZoneEntity):
    """Entity belonging to a room device."""

    def __init__(
        self,
        coordinator: Multi2ZoneCoordinator,
        room_id: str,
        key: str,
        name: str,
    ) -> None:
        super().__init__(coordinator, f"room_{room_id}_{key}", name)
        self.room_id = room_id

    @property
    def room(self):
        return self.coordinator.config.rooms_by_id[self.room_id]

    @property
    def room_decision(self):
        return self.coordinator.room_decision(self.room_id)

    @property
    def device_info(self) -> DeviceInfo:
        return DeviceInfo(
            identifiers={(DOMAIN, f"{self.coordinator.entry.entry_id}_room_{self.room_id}")},
            name=self.room.name,
            manufacturer="Multi2Zone",
            model="Heated room",
            via_device=(DOMAIN, self.coordinator.entry.entry_id),
        )


class CircuitEntity(Multi2ZoneEntity):
    """Entity belonging to a managed circuit device."""

    def __init__(
        self,
        coordinator: Multi2ZoneCoordinator,
        circuit_id: str,
        key: str,
        name: str,
    ) -> None:
        super().__init__(coordinator, f"circuit_{circuit_id}_{key}", name)
        self.circuit_id = circuit_id

    @property
    def circuit(self):
        return self.coordinator.config.circuits_by_id[self.circuit_id]

    @property
    def circuit_decision(self):
        return self.coordinator.circuit_decision(self.circuit_id)

    @property
    def device_info(self) -> DeviceInfo:
        return DeviceInfo(
            identifiers={
                (DOMAIN, f"{self.coordinator.entry.entry_id}_circuit_{self.circuit_id}")
            },
            name=self.circuit.name,
            manufacturer="Multi2Zone",
            model="Heating circuit",
            via_device=(DOMAIN, self.coordinator.entry.entry_id),
        )


class ExternalCircuitEntity(Multi2ZoneEntity):
    """Entity belonging to a read-only external circuit."""

    def __init__(
        self,
        coordinator: Multi2ZoneCoordinator,
        circuit_id: str,
        key: str,
        name: str,
    ) -> None:
        super().__init__(coordinator, f"external_{circuit_id}_{key}", name)
        self.circuit_id = circuit_id

    @property
    def circuit(self):
        return self.coordinator.config.circuits_by_id[self.circuit_id]

    @property
    def circuit_decision(self):
        return self.coordinator.external_circuit_decision(self.circuit_id)

    @property
    def device_info(self) -> DeviceInfo:
        return DeviceInfo(
            identifiers={
                (
                    DOMAIN,
                    f"{self.coordinator.entry.entry_id}_external_{self.circuit_id}",
                )
            },
            name=self.circuit.name,
            manufacturer="Multi2Zone",
            model="External circuit (read-only)",
            via_device=(DOMAIN, self.coordinator.entry.entry_id),
        )
