"""Pure data model for Multi2Zone Heating.

This module deliberately has no Home Assistant imports so the control model can
be unit-tested in isolation.  Home Assistant specific code lives in the
coordinator and entity modules.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


# ---------------------------------------------------------------------------
# Enumerations
# ---------------------------------------------------------------------------


class CircuitMode(str, Enum):
    """How a circuit is treated by the control model."""

    MANAGED = "managed"
    EXTERNAL = "external"


class BoilerMode(str, Enum):
    """Who drives the boiler switch."""

    MANAGED = "managed"
    EXTERNAL = "external"


class OverrunMode(str, Enum):
    """Who handles circuit pump overrun."""

    MANAGED = "managed"
    EXTERNAL = "external"
    NONE = "none"


class RequestSourceKind(str, Enum):
    """Supported room heat-request sources."""

    CLIMATE = "climate"
    SWITCH = "switch"
    BINARY_SENSOR = "binary_sensor"
    INPUT_BOOLEAN = "input_boolean"
    VALVE = "valve"


class InhibitBackend(str, Enum):
    """How the room inhibition is delivered to the thermostat."""

    SWITCH = "switch"
    VTHERM_API = "vtherm_api"
    AUTO = "auto"


class RoomState(str, Enum):
    OFF = "off"
    IDLE = "idle"
    WAITING = "waiting"
    HEATING = "heating"
    INHIBITED = "inhibited"
    FAULT = "fault"
    PASSIVE_HEAT = "passive_heat"


class CircuitState(str, Enum):
    OFF = "off"
    PREHEAT = "preheat"
    HEATING = "heating"
    OVERRUN = "overrun"
    EXTERNAL = "external"
    FAULT = "fault"


class BoilerState(str, Enum):
    OFF = "off"
    PREHEAT = "preheat"
    HEATING = "heating"
    COOLDOWN = "cooldown"
    EXTERNAL = "external"
    FAULT = "fault"
    INHIBITED = "inhibited"


class SystemState(str, Enum):
    IDLE = "idle"
    PREHEAT = "preheat"
    HEATING = "heating"
    COOLDOWN = "cooldown"
    FAULT = "fault"
    DISABLED = "disabled"


class InhibitReason(str, Enum):
    NONE = "none"
    DISABLED = "disabled"
    MANUAL = "manual"
    REQUEST_UNAVAILABLE = "request_unavailable"
    CIRCUIT_FAULT = "circuit_fault"
    BOILER_FAULT = "boiler_fault"
    NO_DELIVERY = "no_delivery"


class ParityReason(str, Enum):
    NONE = "none"
    HEAT_WITHOUT_DEMAND = "heat_without_demand"
    DEMAND_WITHOUT_HEAT = "demand_without_heat"
    GATE_FAULT = "gate_fault"
    UNEXPECTED_BOILER = "unexpected_boiler"
    EXTERNAL_OVERRUN_STUCK = "external_overrun_stuck"
    UNEXPECTED_CIRCUIT = "unexpected_circuit"


class BoilerInhibitReason(str, Enum):
    NONE = "none"
    UNAVAILABLE = "unavailable"
    FAULT = "fault"
    EXTERNAL_OFF = "external_off"
    COMMAND_FAILED = "command_failed"
    FEEDBACK_MISMATCH = "feedback_mismatch"


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class GateConfig:
    """A heat gate/blocker in a room.

    A gate is a switch or valve controlled by this integration.  It is not
    exposed to VTherm.
    """

    id: str
    name: str
    entity_id: str
    feedback_entity_id: str | None = None
    command_timeout: float = 5.0


@dataclass(frozen=True)
class RoomConfig:
    id: str
    name: str
    circuit_id: str
    # None means the room is driven by its own heat-request switch.
    request_entity_id: str | None
    request_kind: RequestSourceKind
    request_attribute: str | None = None
    request_threshold: float = 0.0
    request_invert: bool = False
    delivery_timeout: float = 300.0
    gates: tuple[GateConfig, ...] = ()
    enabled_by_default: bool = True
    inhibit_backend: InhibitBackend = InhibitBackend.SWITCH


@dataclass(frozen=True)
class CircuitConfig:
    id: str
    name: str
    mode: CircuitMode = CircuitMode.MANAGED
    # Managed circuits use switch_entity_id.  External circuits use
    # state_entity_id and are read-only.
    switch_entity_id: str | None = None
    state_entity_id: str | None = None
    feedback_entity_id: str | None = None
    fault_entity_id: str | None = None
    ready_entity_id: str | None = None
    overrun_mode: OverrunMode = OverrunMode.MANAGED
    overrun_seconds: float = 120.0
    external_overrun_timeout: float = 600.0
    preheat_seconds: float = 10.0


@dataclass(frozen=True)
class BoilerConfig:
    name: str
    mode: BoilerMode = BoilerMode.MANAGED
    switch_entity_id: str | None = None
    feedback_entity_id: str | None = None
    fault_entity_id: str | None = None
    ready_entity_id: str | None = None
    min_on_seconds: float = 300.0
    min_off_seconds: float = 180.0
    off_delay_seconds: float = 60.0
    response_timeout_seconds: float = 120.0


@dataclass(frozen=True)
class Timings:
    # A plant filter, not a thermostat emulation.  The thermostat's cycle is
    # unknown and changes with tuning, so these must stay far below the shortest
    # phase a thermostat produces: anything longer stretches the duty cycle and
    # delivers more heat than was asked for.
    demand_debounce: float = 5.0
    demand_hold: float = 30.0
    gate_command_timeout: float = 5.0
    command_timeout: float = 5.0
    retry_count: int = 3
    recovery_time: float = 60.0
    no_delivery_retry: float = 600.0
    startup_grace: float = 10.0
    reconcile_interval: float = 30.0


@dataclass(frozen=True)
class SystemConfig:
    id: str
    name: str
    boiler: BoilerConfig
    circuits: tuple[CircuitConfig, ...]
    rooms: tuple[RoomConfig, ...]
    timings: Timings = field(default_factory=Timings)
    automation_enabled: bool = True

    @property
    def circuits_by_id(self) -> dict[str, CircuitConfig]:
        return {circuit.id: circuit for circuit in self.circuits}

    @property
    def rooms_by_id(self) -> dict[str, RoomConfig]:
        return {room.id: room for room in self.rooms}

    @property
    def managed_circuits(self) -> tuple[CircuitConfig, ...]:
        return tuple(c for c in self.circuits if c.mode is CircuitMode.MANAGED)

    @property
    def external_circuits(self) -> tuple[CircuitConfig, ...]:
        return tuple(c for c in self.circuits if c.mode is CircuitMode.EXTERNAL)


# ---------------------------------------------------------------------------
# Inputs
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class HealthState:
    """Combined external and internal health of a device."""

    available: bool = True
    fault: bool = False
    feedback_ok: bool = True
    external_fault: bool | None = None
    external_ready: bool | None = None
    reason: str | None = None

    @property
    def ok(self) -> bool:
        if not self.available or self.fault or not self.feedback_ok:
            return False
        if self.external_fault is True:
            return False
        if self.external_ready is False:
            return False
        return True


@dataclass(frozen=True)
class GateInput:
    id: str
    open: bool = False
    available: bool = True
    fault: bool = False
    fault_reason: str | None = None
    feedback_open: bool | None = None
    commanded_open: bool | None = None
    last_command_at: float | None = None

    @property
    def effective_open(self) -> bool:
        # A faulted gate is assumed open, as requested.
        return self.open or self.fault or not self.available


@dataclass(frozen=True)
class RoomInput:
    enabled: bool
    request: bool
    request_available: bool = True
    manual_inhibit: bool = False
    gates: tuple[GateInput, ...] = ()


@dataclass(frozen=True)
class CircuitInput:
    id: str
    mode: CircuitMode = CircuitMode.MANAGED
    health: HealthState = field(default_factory=HealthState)
    on: bool = False
    feedback_on: bool | None = None
    external_state: bool | None = None

    @property
    def active(self) -> bool:
        if self.feedback_on is not None:
            return self.feedback_on
        if self.mode is CircuitMode.EXTERNAL and self.external_state is not None:
            return self.external_state
        return self.on


@dataclass(frozen=True)
class BoilerInput:
    mode: BoilerMode = BoilerMode.MANAGED
    health: HealthState = field(default_factory=HealthState)
    on: bool = False
    feedback_on: bool | None = None

    @property
    def active(self) -> bool:
        return self.feedback_on if self.feedback_on is not None else self.on


@dataclass(frozen=True)
class ExternalCircuitInput:
    id: str
    on: bool = False
    available: bool = True
    health: HealthState = field(default_factory=HealthState)


@dataclass(frozen=True)
class SystemInput:
    now: float
    boiler: BoilerInput
    circuits: dict[str, CircuitInput]
    rooms: dict[str, RoomInput]
    automation_enabled: bool = True
    external_circuits: dict[str, ExternalCircuitInput] = field(default_factory=dict)


# ---------------------------------------------------------------------------
# Runtime state (latches, timers)
# ---------------------------------------------------------------------------


@dataclass
class RoomLatch:
    manual_inhibit: bool = False
    no_delivery_since: float | None = None
    no_delivery_latched_at: float | None = None
    last_heating_at: float | None = None
    gate_fault_since: float | None = None
    demand_since: float | None = None
    # when the thermostat last asked, and kept asking past the debounce.  The
    # hold runs from here, never from the last decision, which would re-arm it
    # on every pass.
    last_request_at: float | None = None


@dataclass
class CircuitRuntime:
    was_on: bool = False
    last_on_at: float | None = None
    last_off_at: float | None = None
    overrun_until: float | None = None
    external_overrun_until: float | None = None
    last_demand_at: float | None = None
    was_demand: bool = False
    desired_on: bool = False


@dataclass
class BoilerRuntime:
    was_on: bool = False
    last_on_at: float | None = None
    last_off_at: float | None = None
    demand_since: float | None = None
    desired_on: bool = False


@dataclass
class EngineState:
    rooms: dict[str, RoomLatch] = field(default_factory=dict)
    circuits: dict[str, CircuitRuntime] = field(default_factory=dict)
    boiler: BoilerRuntime = field(default_factory=BoilerRuntime)
    first_circuit_on_at: float | None = None
    boiler_demand_off_since: float | None = None


# ---------------------------------------------------------------------------
# Decisions
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class GateDecision:
    id: str
    open: bool
    fault: bool
    commanded_open: bool
    reason: str | None = None


@dataclass(frozen=True)
class RoomDecision:
    room_id: str
    name: str
    enabled: bool
    request: bool
    wants_heat: bool
    demand: bool
    heating: bool
    inhibit: bool
    inhibit_reason: InhibitReason
    parity: bool
    parity_reason: ParityReason
    gate_open_effective: bool
    gate_fault: bool
    gate_commands: tuple[GateDecision, ...]
    state: RoomState
    no_delivery_pending: bool = False


@dataclass(frozen=True)
class CircuitDecision:
    circuit_id: str
    name: str
    mode: CircuitMode
    demand: bool
    desired_on: bool
    active: bool
    overrun: bool
    external_overrun: bool
    state: CircuitState
    health_ok: bool
    health_reason: str | None = None
    parity: ParityReason = ParityReason.NONE


@dataclass(frozen=True)
class BoilerDecision:
    mode: BoilerMode
    demand: bool
    desired_on: bool | None
    inhibited: bool
    inhibit_reason: BoilerInhibitReason
    unexpected_on: bool
    external_on: bool
    active: bool
    health_ok: bool
    health_reason: str | None = None
    state: BoilerState = BoilerState.OFF


@dataclass(frozen=True)
class ExternalCircuitDecision:
    circuit_id: str
    name: str
    on: bool
    available: bool
    state: CircuitState


@dataclass(frozen=True)
class SystemDecision:
    timestamp: float
    state: SystemState
    rooms: dict[str, RoomDecision]
    circuits: dict[str, CircuitDecision]
    boiler: BoilerDecision
    external_circuits: dict[str, ExternalCircuitDecision]
    parity_reasons: tuple[ParityReason, ...] = ()
