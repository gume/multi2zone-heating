"""Shared builders for the pure engine tests."""

from __future__ import annotations

from typing import Any

from custom_components.multi2zone_heating.models import (
    BoilerConfig,
    BoilerInput,
    BoilerMode,
    CircuitConfig,
    CircuitInput,
    CircuitMode,
    EngineState,
    ExternalCircuitInput,
    GateConfig,
    GateInput,
    HealthState,
    OverrunMode,
    RequestSourceKind,
    RoomConfig,
    RoomInput,
    SystemConfig,
    SystemInput,
    Timings,
)


def make_timings(**overrides: Any) -> Timings:
    values = {
        "demand_debounce": 0.0,
        "demand_hold": 0.0,
        "gate_command_timeout": 5.0,
        "command_timeout": 0.0,
        "retry_count": 1,
        "recovery_time": 0.0,
        "reconcile_interval": 30.0,
    }
    values.update(overrides)
    return Timings(**values)


def make_boiler(**overrides: Any) -> BoilerConfig:
    values = {
        "name": "Boiler",
        "mode": BoilerMode.MANAGED,
        "switch_entity_id": "switch.boiler",
        "min_on_seconds": 0.0,
        "min_off_seconds": 0.0,
        "off_delay_seconds": 0.0,
        "response_timeout_seconds": 0.0,
    }
    values.update(overrides)
    return BoilerConfig(**values)


def make_circuit(**overrides: Any) -> CircuitConfig:
    values = {
        "id": "c1",
        "name": "Circuit 1",
        "mode": CircuitMode.MANAGED,
        "switch_entity_id": "switch.circuit_1",
        "overrun_mode": OverrunMode.NONE,
        "overrun_seconds": 0.0,
        "external_overrun_timeout": 600.0,
        "preheat_seconds": 0.0,
    }
    values.update(overrides)
    return CircuitConfig(**values)


def make_room(**overrides: Any) -> RoomConfig:
    room_id = overrides.pop("room_id", None)
    values = {
        "id": room_id or "r1",
        "name": "Living room" if room_id is None else room_id.replace("_", " "),
        "circuit_id": "c1",
        "request_entity_id": "climate.living_room",
        "request_kind": RequestSourceKind.CLIMATE,
        "delivery_timeout": 300.0,
        "gates": (),
    }
    values.update(overrides)
    return RoomConfig(**values)


def make_gate(**overrides: Any) -> GateConfig:
    gate_id = overrides.pop("gate_id", None)
    values = {
        "id": gate_id or "g1",
        "name": "Gate 1" if gate_id is None else gate_id.replace("_", " "),
        "entity_id": f"switch.{gate_id}" if gate_id else "switch.gate_1",
        "command_timeout": 5.0,
    }
    values.update(overrides)
    return GateConfig(**values)


def make_system(
    *,
    rooms: list[RoomConfig] | None = None,
    circuits: list[CircuitConfig] | None = None,
    boiler: BoilerConfig | None = None,
    timings: Timings | None = None,
    automation_enabled: bool = True,
) -> SystemConfig:
    return SystemConfig(
        id="test",
        name="Test system",
        boiler=boiler or make_boiler(),
        circuits=tuple(circuits if circuits is not None else [make_circuit()]),
        rooms=tuple(rooms if rooms is not None else [make_room()]),
        timings=timings or make_timings(),
        automation_enabled=automation_enabled,
    )


def _per_room(value, room_id):
    if isinstance(value, dict):
        return value.get(room_id, False)
    return value


def make_inputs(
    config: SystemConfig,
    *,
    now: float = 100.0,
    enabled: bool | dict[str, bool] = True,
    request: bool | dict[str, bool] = True,
    request_available: bool | dict[str, bool] = True,
    manual_inhibit: bool | dict[str, bool] = False,
    gates: dict[str, tuple[GateInput, ...]] | None = None,
    circuit_on: bool | dict[str, bool] = True,
    circuit_health: HealthState | dict[str, HealthState] | None = None,
    boiler_on: bool = True,
    boiler_health: HealthState | None = None,
    boiler_mode: BoilerMode | None = None,
    external_circuits: dict[str, ExternalCircuitInput] | None = None,
    automation_enabled: bool = True,
) -> SystemInput:
    rooms = {}
    for room in config.rooms:
        rooms[room.id] = RoomInput(
            enabled=_per_room(enabled, room.id),
            request=_per_room(request, room.id),
            request_available=_per_room(request_available, room.id),
            manual_inhibit=_per_room(manual_inhibit, room.id),
            gates=(gates or {}).get(room.id, ()),
        )

    circuits = {}
    for circuit in config.managed_circuits:
        if isinstance(circuit_health, dict):
            health = circuit_health.get(circuit.id, HealthState())
        else:
            health = circuit_health or HealthState()
        circuits[circuit.id] = CircuitInput(
            id=circuit.id,
            mode=CircuitMode.MANAGED,
            health=health,
            on=_per_room(circuit_on, circuit.id),
        )

    return SystemInput(
        now=now,
        boiler=BoilerInput(
            mode=boiler_mode or config.boiler.mode,
            health=boiler_health or HealthState(),
            on=boiler_on,
        ),
        circuits=circuits,
        rooms=rooms,
        automation_enabled=automation_enabled,
        external_circuits=external_circuits or {},
    )


def initial_state() -> EngineState:
    return EngineState()
