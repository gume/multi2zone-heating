"""Runtime coordinator: reads HA state, runs the engine and applies commands."""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field, replace
from datetime import timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    ATTR_ENTITY_ID,
    SERVICE_TURN_OFF,
    SERVICE_TURN_ON,
    STATE_OFF,
    STATE_ON,
    STATE_OPEN,
    STATE_OPENING,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
)
from homeassistant.core import Event, HomeAssistant, State, callback
from homeassistant.helpers.event import async_track_state_change_event, async_track_time_interval
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .config import keep_alive_options, parse_system
from .const import (
    CONF_AUTOMATION_ENABLED,
    CONF_FEEDBACK_ENTITY,
    CONF_FAULT_ENTITY,
    CONF_GATES,
    CONF_READY_ENTITY,
    CONF_REQUEST_ATTRIBUTE,
    CONF_REQUEST_INVERT,
    CONF_REQUEST_KIND,
    CONF_REQUEST_THRESHOLD,
    CONF_STATE_ENTITY,
    CONF_SWITCH_ENTITY,
    DOMAIN,
    EVENT_CONFLICT,
    EVENT_PARITY,
    EVENT_UPDATED,
)

_STORAGE_VERSION = 1


def _storage_key(entry: ConfigEntry) -> str:
    """One store per config entry, so two systems do not share switches."""

    return f"{DOMAIN}.{entry.entry_id}"


from .engine import evaluate
from .models import (
    BoilerInput,
    BoilerMode,
    CircuitInput,
    CircuitMode,
    EngineState,
    ExternalCircuitInput,
    GateInput,
    HealthState,
    OverrunMode,
    RequestSourceKind,
    RoomInput,
    SystemConfig,
    SystemDecision,
    SystemInput,
)

_LOGGER = logging.getLogger(__name__)

_UNAVAILABLE_STATES = {STATE_UNAVAILABLE, STATE_UNKNOWN, "none", ""}
_VALVE_OPEN_STATES = {STATE_OPEN, STATE_OPENING}
_SERVICE_BY_DOMAIN = {
    "switch": (SERVICE_TURN_ON, SERVICE_TURN_OFF),
    "input_boolean": (SERVICE_TURN_ON, SERVICE_TURN_OFF),
    "valve": ("open_valve", "close_valve"),
}


@dataclass
class CommandTrack:
    """Tracks one command until the device acknowledges it."""

    desired: bool
    sent_at: float
    retries: int
    acknowledged: bool = False


@dataclass
class CoordinatorOptions:
    keep_alive_enabled: bool = True
    keep_alive_interval: int = 60
    keep_alive_targets: str = "circuits"


class Multi2ZoneCoordinator(DataUpdateCoordinator[SystemDecision]):
    """Owns the engine state and the Home Assistant side effects."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.entry = entry
        self.config: SystemConfig = parse_system(entry)
        ka = keep_alive_options(entry)
        self.options = CoordinatorOptions(
            keep_alive_enabled=ka["enabled"],
            keep_alive_interval=ka["interval"],
            keep_alive_targets=ka["targets"],
        )
        self.state = EngineState()
        self.room_enabled: dict[str, bool] = {
            room.id: room.enabled_by_default for room in self.config.rooms
        }
        self.manual_inhibit: dict[str, bool] = {
            room.id: False for room in self.config.rooms
        }
        self.heat_request: dict[str, bool] = {
            room.id: False for room in self.config.rooms
        }
        self._commands: dict[str, CommandTrack] = {}
        self._health_faults: dict[str, float] = {}
        self._missing_warned: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {}
        self._last_gate_command: dict[str, tuple[bool, float]] = {}
        self._gate_entities = {
            gate.entity_id for room in self.config.rooms for gate in room.gates
        }
        self._runtime: dict[str, Any] = {}
        self._store: Store[dict[str, Any]] | None = None
        self._unsubscribers: list[Any] = []
        self._keep_alive_unsub: Any | None = None
        self._last_parity: tuple[str, ...] = ()
        self._applying = False
        self._started = False

        interval = max(10.0, float(self.config.timings.reconcile_interval))
        super().__init__(
            hass,
            _LOGGER,
            name=f"{DOMAIN}:{self.config.name}",
            update_interval=timedelta(seconds=interval),
        )

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------
    async def async_load_switches(self) -> None:
        """Restore the switches that are the user's, not the configuration's.

        A switch that only lives in memory forgets itself on every restart,
        which matters most for the master switch: if automation was off, a
        restart must not run the system for one evaluation before the entity
        restores its own state.  Reading it before the first pass avoids that
        window entirely.
        """

        self._store = Store(self.hass, _STORAGE_VERSION, _storage_key(self.entry))
        stored = await self._store.async_load()
        if not isinstance(stored, dict):
            stored = {}
        self._runtime = dict(stored)
        enabled = stored.get(CONF_AUTOMATION_ENABLED)
        if isinstance(enabled, bool):
            self.config = replace(self.config, automation_enabled=enabled)

    async def async_start(self) -> None:
        """Start listening to referenced entities."""

        if self._started:
            return
        self._started = True

        self._warn_filter_vs_duty_cycle()

        entities = self._referenced_entities()
        if entities:
            self._unsubscribers.append(
                async_track_state_change_event(
                    self.hass, sorted(entities), self._async_state_changed
                )
            )

        if self.options.keep_alive_enabled:
            self._keep_alive_unsub = async_track_time_interval(
                self.hass,
                self._async_keep_alive,
                timedelta(seconds=max(10, self.options.keep_alive_interval)),
            )

    def _warn_filter_vs_duty_cycle(self) -> None:
        """Say when the demand filter is long enough to change the duty cycle.

        A room that reads its request from its own switch hands the plant that
        switch's duty cycle.  Holding the falling edge for longer than the
        cycle's off phase, or delaying the rising edge past its on phase, makes
        the plant deliver more heat than the thermostat asked for.  The cycle
        length is the thermostat's business and changes with tuning, so this is
        a warning, not a rule.
        """

        timings = self.config.timings
        switch_rooms = [
            room.id for room in self.config.rooms if room.request_entity_id is None
        ]
        if not switch_rooms:
            return
        if timings.demand_hold < 60 and timings.demand_debounce < 30:
            return
        _LOGGER.warning(
            "demand_debounce=%.0fs and demand_hold=%.0fs apply to %s, which read "
            "their heat request from a switch: that switch is their duty cycle, "
            "so a long hold stretches every off phase and a long debounce delays "
            "every on phase. The plant then delivers more heat than the "
            "thermostats asked for. Keep both well below the shortest phase your "
            "thermostat produces",
            timings.demand_debounce,
            timings.demand_hold,
            ", ".join(sorted(switch_rooms)),
        )

    async def async_shutdown(self) -> None:
        """Remove listeners and timers."""

        for unsub in self._unsubscribers:
            unsub()
        self._unsubscribers.clear()
        if self._keep_alive_unsub is not None:
            self._keep_alive_unsub()
            self._keep_alive_unsub = None
        self._started = False
        await super().async_shutdown()

    def _referenced_entities(self) -> set[str]:
        entities: set[str] = set()
        if self.config.boiler.switch_entity_id:
            entities.add(self.config.boiler.switch_entity_id)
        if self.config.boiler.feedback_entity_id:
            entities.add(self.config.boiler.feedback_entity_id)
        if self.config.boiler.fault_entity_id:
            entities.add(self.config.boiler.fault_entity_id)
        if self.config.boiler.ready_entity_id:
            entities.add(self.config.boiler.ready_entity_id)
        for circuit in self.config.circuits:
            for entity_id in (
                circuit.switch_entity_id,
                circuit.state_entity_id,
                circuit.feedback_entity_id,
                circuit.fault_entity_id,
                circuit.ready_entity_id,
            ):
                if entity_id:
                    entities.add(entity_id)
        for room in self.config.rooms:
            if room.request_entity_id:
                entities.add(room.request_entity_id)
            for gate in room.gates:
                entities.add(gate.entity_id)
                if gate.feedback_entity_id:
                    entities.add(gate.feedback_entity_id)
        return entities

    @callback
    def _async_state_changed(self, event: Event) -> None:
        if self._applying:
            return
        self.hass.async_create_task(self.async_request_refresh())

    # ------------------------------------------------------------------
    # State reading
    # ------------------------------------------------------------------
    def _state(self, entity_id: str | None) -> State | None:
        if not entity_id:
            return None
        state = self.hass.states.get(entity_id)
        if state is None or state.state in _UNAVAILABLE_STATES:
            return None
        return state

    def _is_on(self, entity_id: str | None) -> bool | None:
        state = self._state(entity_id)
        if state is None:
            return None
        if state.domain == "valve":
            if state.state in _VALVE_OPEN_STATES:
                return True
            position = state.attributes.get("current_position")
            if position is not None:
                try:
                    return float(position) > 0
                except (TypeError, ValueError):
                    return None
            return False
        return state.state in {STATE_ON, STATE_OPEN}

    def _request(self, room) -> tuple[bool, bool]:
        """Return (request, available)."""

        if room.request_entity_id is None:
            # The room's own heat-request switch is the demand source.
            return self.heat_request.get(room.id, False), True

        state = self.hass.states.get(room.request_entity_id)
        if state is None or state.state in _UNAVAILABLE_STATES:
            return False, False

        kind = room.request_kind
        if kind is RequestSourceKind.CLIMATE:
            value = None
            attribute = room.request_attribute
            if attribute:
                value = state.attributes.get(attribute)
            else:
                for candidate in ("power_percent", "valve_open_percent"):
                    if candidate in state.attributes:
                        value = state.attributes.get(candidate)
                        break
            if value is not None:
                try:
                    request = float(value) > room.request_threshold
                except (TypeError, ValueError):
                    request = False
            elif state.attributes.get("hvac_action") is not None:
                request = state.attributes.get("hvac_action") == "heating"
            elif state.state == "heat":
                current = state.attributes.get("current_temperature")
                target = state.attributes.get("temperature")
                try:
                    request = float(current) < float(target)
                except (TypeError, ValueError):
                    request = True
            else:
                request = False
        elif kind is RequestSourceKind.VALVE:
            request = self._is_on(room.request_entity_id) is True
        else:
            request = state.state in {STATE_ON, STATE_OPEN}

        if room.request_invert:
            request = not request
        return request, True

    def _feedback_ok(
        self,
        key: str,
        feedback_entity_id: str | None,
        actual: bool | None,
        allow_run_on: bool = False,
    ) -> bool:
        if not feedback_entity_id:
            return True
        feedback = self._is_on(feedback_entity_id)
        if feedback is None or actual is None:
            return True
        if feedback == actual:
            self._health_faults.pop(f"feedback:{key}", None)
            return True
        if allow_run_on and feedback is True and actual is False:
            # The circuit is commanded off but its pump still runs: that is the
            # controller's after-run, not a fault.
            self._health_faults.pop(f"feedback:{key}", None)
            return True
        since = self._health_faults.get(f"feedback:{key}")
        now = time.monotonic()
        if since is None:
            self._health_faults[f"feedback:{key}"] = now
            return True
        return (now - since) < self.config.timings.command_timeout

    def _health(
        self,
        key: str,
        required: tuple[str | None, ...],
        fault_entity_id: str | None = None,
        ready_entity_id: str | None = None,
        feedback_entity_id: str | None = None,
        actual: bool | None = None,
        allow_run_on: bool = False,
    ) -> HealthState:
        availability_entities = [
            entity_id for entity_id in required if entity_id
        ]
        for entity_id in (feedback_entity_id, fault_entity_id, ready_entity_id):
            if entity_id and entity_id not in availability_entities:
                availability_entities.append(entity_id)
        # An entity that is not in the state machine at all is a configuration
        # mistake: warn once and ignore it, so an optional helper that was never
        # created cannot make the whole device unusable.  An entity that exists
        # but cannot be read is a real unavailability.
        absent = [
            entity_id
            for entity_id in availability_entities
            if self.hass.states.get(entity_id) is None
        ]
        missing = [
            entity_id
            for entity_id in availability_entities
            if entity_id not in absent and self._state(entity_id) is None
        ]
        available = not missing
        signature = (tuple(absent), tuple(missing))
        if any(signature) and self._missing_warned.get(key) != signature:
            self._missing_warned[key] = signature
            if absent:
                _LOGGER.warning(
                    "%s: %s is configured but does not exist; ignoring it",
                    key,
                    ", ".join(absent),
                )
            if missing:
                _LOGGER.warning(
                    "%s: cannot read %s, so it is treated as unavailable",
                    key,
                    ", ".join(missing),
                )
        elif not any(signature) and self._missing_warned.pop(key, None) is not None:
            _LOGGER.info("%s: everything it reads is available again", key)
        fault = self._is_on(fault_entity_id) is True
        external_ready = None
        if ready_entity_id:
            external_ready = self._is_on(ready_entity_id) is not False
        command_fault = self._health_faults.get(key)
        if command_fault is None:
            for entity_id in required:
                if entity_id and entity_id in self._health_faults:
                    command_fault = self._health_faults[entity_id]
                    break
        feedback_ok = self._feedback_ok(
            key, feedback_entity_id, actual, allow_run_on
        )
        return HealthState(
            available=available,
            fault=fault or command_fault is not None,
            feedback_ok=feedback_ok,
            external_fault=fault if fault_entity_id else None,
            external_ready=external_ready,
            reason=(
                f"unavailable:{','.join(missing)}"
                if missing
                else "unavailable"
                if not available
                else "command_failed"
                if command_fault is not None
                else "feedback_mismatch"
                if not feedback_ok
                else "external_fault"
                if fault
                else None
            ),
        )

    def _build_inputs(self, now: float) -> SystemInput:
        # Boiler -------------------------------------------------------
        boiler_entity = (
            self.config.boiler.switch_entity_id
            if self.config.boiler.mode is BoilerMode.MANAGED
            else self.config.boiler.feedback_entity_id
            or self.config.boiler.switch_entity_id
        )
        boiler_on = self._is_on(boiler_entity) is True
        boiler_feedback = self._is_on(self.config.boiler.feedback_entity_id)
        boiler_health = self._health(
            "boiler",
            (boiler_entity,),
            fault_entity_id=self.config.boiler.fault_entity_id,
            ready_entity_id=self.config.boiler.ready_entity_id,
            feedback_entity_id=self.config.boiler.feedback_entity_id,
            actual=boiler_on,
        )
        boiler_input = BoilerInput(
            mode=self.config.boiler.mode,
            health=boiler_health,
            on=boiler_on,
            feedback_on=boiler_feedback,
        )

        # Managed circuits --------------------------------------------
        circuits: dict[str, CircuitInput] = {}
        for circuit in self.config.managed_circuits:
            entity_id = circuit.switch_entity_id
            actual = self._is_on(entity_id)
            feedback = self._is_on(circuit.feedback_entity_id)
            circuits[circuit.id] = CircuitInput(
                id=circuit.id,
                mode=CircuitMode.MANAGED,
                health=self._health(
                    f"circuit:{circuit.id}",
                    (entity_id,),
                    fault_entity_id=circuit.fault_entity_id,
                    ready_entity_id=circuit.ready_entity_id,
                    feedback_entity_id=circuit.feedback_entity_id,
                    actual=actual,
                    allow_run_on=circuit.overrun_mode is OverrunMode.EXTERNAL,
                ),
                on=actual is True,
                feedback_on=feedback,
            )

        # Rooms --------------------------------------------------------
        rooms: dict[str, RoomInput] = {}
        for room in self.config.rooms:
            request, request_available = self._request(room)
            gates: list[GateInput] = []
            for gate in room.gates:
                actual = self._is_on(gate.entity_id)
                feedback = self._is_on(gate.feedback_entity_id)
                track = self._commands.get(gate.entity_id)
                last = self._last_gate_command.get(gate.entity_id)
                if track is not None:
                    commanded_open: bool | None = track.desired
                    last_command_at: float | None = track.sent_at
                elif last is not None:
                    commanded_open, last_command_at = last
                else:
                    commanded_open = None
                    last_command_at = None
                gates.append(
                    GateInput(
                        id=gate.id,
                        open=actual is True,
                        available=self._state(gate.entity_id) is not None,
                        feedback_open=feedback,
                        commanded_open=commanded_open,
                        last_command_at=last_command_at,
                    )
                )
            rooms[room.id] = RoomInput(
                enabled=self.room_enabled.get(room.id, room.enabled_by_default),
                request=request,
                request_available=request_available,
                manual_inhibit=self.manual_inhibit.get(room.id, False),
                gates=tuple(gates),
            )

        # External circuits -------------------------------------------
        external: dict[str, ExternalCircuitInput] = {}
        for circuit in self.config.external_circuits:
            state = self._state(circuit.state_entity_id or circuit.switch_entity_id)
            external[circuit.id] = ExternalCircuitInput(
                id=circuit.id,
                on=self._is_on(circuit.state_entity_id or circuit.switch_entity_id) is True,
                available=state is not None,
                health=self._health(
                    f"external:{circuit.id}",
                    (circuit.state_entity_id or circuit.switch_entity_id,),
                    fault_entity_id=circuit.fault_entity_id,
                    ready_entity_id=circuit.ready_entity_id,
                ),
            )

        return SystemInput(
            now=now,
            boiler=boiler_input,
            circuits=circuits,
            rooms=rooms,
            automation_enabled=self.config.automation_enabled,
            external_circuits=external,
        )

    # ------------------------------------------------------------------
    # Main update
    # ------------------------------------------------------------------
    async def _async_update_data(self) -> SystemDecision:
        try:
            now = time.monotonic()
            inputs = self._build_inputs(now)
            decision, new_state = evaluate(self.config, self.state, inputs)
            self.state = new_state
            await self._apply_commands(decision, now)
            self._fire_events(decision)
            return decision
        except Exception as err:  # pragma: no cover - defensive
            raise UpdateFailed(str(err)) from err

    # ------------------------------------------------------------------
    # Command application
    # ------------------------------------------------------------------
    async def _apply_commands(self, decision: SystemDecision, now: float) -> None:
        self._applying = True
        try:
            for room in self.config.rooms:
                room_decision = decision.rooms.get(room.id)
                if room_decision is None:
                    continue
                for gate_decision in room_decision.gate_commands:
                    gate = next((g for g in room.gates if g.id == gate_decision.id), None)
                    if gate is None:
                        continue
                    await self._apply_entity(
                        gate.entity_id, gate_decision.commanded_open, now, "gate"
                    )

            for circuit in self.config.managed_circuits:
                circuit_decision = decision.circuits.get(circuit.id)
                if circuit_decision is None or not circuit.switch_entity_id:
                    continue
                await self._apply_entity(
                    circuit.switch_entity_id,
                    circuit_decision.desired_on,
                    now,
                    "circuit",
                )

            if (
                self.config.boiler.mode is BoilerMode.MANAGED
                and self.config.boiler.switch_entity_id
                and decision.boiler.desired_on is not None
            ):
                await self._apply_entity(
                    self.config.boiler.switch_entity_id,
                    decision.boiler.desired_on,
                    now,
                    "boiler",
                )
        finally:
            self._applying = False

    async def _apply_entity(
        self, entity_id: str, desired: bool, now: float, kind: str
    ) -> None:
        if entity_id.split(".")[0] not in _SERVICE_BY_DOMAIN:
            return

        actual = self._is_on(entity_id)
        track = self._commands.get(entity_id)

        if actual is None:
            # The state is unknown or the entity is unavailable.  Sending a
            # command would be a guess, and a guess here can switch the plant
            # off during a restart.  The health pass reports the condition.
            return

        if actual is desired:
            if track is not None:
                track.acknowledged = True
                self._commands.pop(entity_id, None)
            self._health_faults.pop(entity_id, None)
            return

        if track is not None and track.desired == desired and not track.acknowledged:
            elapsed = now - track.sent_at
            if elapsed < self.config.timings.command_timeout:
                return
            if track.retries > 0:
                track.retries -= 1
                track.sent_at = now
            else:
                self._health_faults.setdefault(entity_id, now)
                self._log_conflict(kind, entity_id, desired, actual)
                return
        else:
            track = CommandTrack(
                desired=desired,
                sent_at=now,
                retries=max(0, self.config.timings.retry_count - 1),
            )
            self._commands[entity_id] = track

        domain = entity_id.split(".")[0]
        on_service, off_service = _SERVICE_BY_DOMAIN[domain]
        service = on_service if desired else off_service
        if not await self._call_service(domain, service, entity_id):
            return
        if kind == "gate":
            self._last_gate_command[entity_id] = (desired, now)

    async def _call_service(
        self, domain: str, service: str, entity_id: str
    ) -> bool:
        """Call a service without letting a missing platform break the update."""

        try:
            await self.hass.services.async_call(
                domain,
                service,
                {ATTR_ENTITY_ID: entity_id},
                blocking=False,
            )
        except Exception as err:  # pragma: no cover - depends on loaded platforms
            _LOGGER.warning(
                "Cannot call %s.%s for %s: %s", domain, service, entity_id, err
            )
            self._health_faults.setdefault(entity_id, time.monotonic())
            return False
        return True

    def _log_conflict(
        self, kind: str, entity_id: str, desired: bool, actual: bool | None
    ) -> None:
        _LOGGER.warning(
            "Conflict on %s %s: desired=%s actual=%s", kind, entity_id, desired, actual
        )
        self.hass.bus.async_fire(
            EVENT_CONFLICT,
            {
                "entry_id": self.entry.entry_id,
                "kind": kind,
                "entity_id": entity_id,
                "desired": desired,
                "actual": actual,
            },
        )

    # ------------------------------------------------------------------
    # Keep-alive
    # ------------------------------------------------------------------
    async def _async_keep_alive(self, _now) -> None:
        if not self.options.keep_alive_enabled or self.data is None:
            return
        decision = self.data
        targets = self.options.keep_alive_targets
        now = time.monotonic()

        for circuit in self.config.managed_circuits:
            circuit_decision = decision.circuits.get(circuit.id)
            if (
                circuit_decision is not None
                and circuit_decision.desired_on
                and circuit.switch_entity_id
            ):
                await self._send_on(circuit.switch_entity_id, now)

        if targets in {"circuits_and_boiler", "all_managed"}:
            if (
                self.config.boiler.mode is BoilerMode.MANAGED
                and decision.boiler.desired_on
                and self.config.boiler.switch_entity_id
            ):
                await self._send_on(self.config.boiler.switch_entity_id, now)

        if targets == "all_managed":
            for room in self.config.rooms:
                room_decision = decision.rooms.get(room.id)
                if room_decision is None:
                    continue
                for gate_decision in room_decision.gate_commands:
                    if not gate_decision.commanded_open:
                        continue
                    gate = next(
                        (g for g in room.gates if g.id == gate_decision.id), None
                    )
                    if gate is not None:
                        await self._send_on(gate.entity_id, now)

    async def _send_on(self, entity_id: str, now: float) -> None:
        domain = entity_id.split(".")[0]
        if domain not in _SERVICE_BY_DOMAIN:
            return
        on_service, _ = _SERVICE_BY_DOMAIN[domain]
        track = self._commands.get(entity_id)
        if track is not None and track.desired and not track.acknowledged:
            # An unacknowledged command is already in flight.
            if now - track.sent_at < self.config.timings.command_timeout:
                return
        self._commands[entity_id] = CommandTrack(
            desired=True,
            sent_at=now,
            retries=max(0, self.config.timings.retry_count - 1),
        )
        if not await self._call_service(domain, on_service, entity_id):
            return
        if entity_id in self._gate_entities:
            self._last_gate_command[entity_id] = (True, now)

    # ------------------------------------------------------------------
    # Events
    # ------------------------------------------------------------------
    def _fire_events(self, decision: SystemDecision) -> None:
        reasons = tuple(reason.value for reason in decision.parity_reasons)
        if reasons and reasons != self._last_parity:
            self.hass.bus.async_fire(
                EVENT_PARITY,
                {
                    "entry_id": self.entry.entry_id,
                    "reasons": list(reasons),
                    "rooms": {
                        room_id: room.parity_reason.value
                        for room_id, room in decision.rooms.items()
                        if room.parity
                    },
                    "circuits": {
                        circuit_id: circuit.parity.value
                        for circuit_id, circuit in decision.circuits.items()
                        if circuit.parity.value != "none"
                    },
                },
            )
        self._last_parity = reasons
        self.hass.bus.async_fire(
            EVENT_UPDATED,
            {
                "entry_id": self.entry.entry_id,
                "system_state": decision.state.value,
                "boiler_demand": decision.boiler.demand,
                "boiler_active": decision.boiler.active,
                "parity_reasons": list(reasons),
                "rooms": {
                    room_id: room.state.value
                    for room_id, room in decision.rooms.items()
                },
                "circuits": {
                    circuit_id: circuit.state.value
                    for circuit_id, circuit in decision.circuits.items()
                },
            },
        )

    # ------------------------------------------------------------------
    # Entity-facing helpers
    # ------------------------------------------------------------------
    @property
    def system_id(self) -> str:
        return self.config.id

    def room_decision(self, room_id: str):
        if self.data is None:
            return None
        return self.data.rooms.get(room_id)

    def circuit_decision(self, circuit_id: str):
        if self.data is None:
            return None
        return self.data.circuits.get(circuit_id)

    def external_circuit_decision(self, circuit_id: str):
        if self.data is None:
            return None
        return self.data.external_circuits.get(circuit_id)

    def set_room_enabled(self, room_id: str, enabled: bool) -> None:
        self.room_enabled[room_id] = enabled
        self.hass.async_create_task(self.async_request_refresh())

    def set_room_heat_request(self, room_id: str, request: bool) -> None:
        """Record the demand written to a room's own heat-request switch."""

        self.heat_request[room_id] = request
        self.hass.async_create_task(self.async_request_refresh())

    def set_manual_inhibit(self, room_id: str, inhibit: bool) -> None:
        self.manual_inhibit[room_id] = inhibit
        self.hass.async_create_task(self.async_request_refresh())

    def reset_health(self, room_id: str | None = None) -> None:
        """Clear latched health faults for one room or for the whole system."""

        if room_id is None:
            self._health_faults.clear()
            self._commands.clear()
            self._last_gate_command.clear()
            for latch in self.state.rooms.values():
                latch.no_delivery_since = None
                latch.no_delivery_latched_at = None
            return

        room = self.config.rooms_by_id.get(room_id)
        if room is None:
            return

        latch = self.state.rooms.get(room_id)
        if latch is not None:
            latch.no_delivery_since = None
            latch.no_delivery_latched_at = None

        entity_ids = {room.request_entity_id} if room.request_entity_id else set()
        circuit = self.config.circuits_by_id.get(room.circuit_id)
        if circuit is not None:
            for entity_id in (
                circuit.switch_entity_id,
                circuit.feedback_entity_id,
                circuit.fault_entity_id,
                circuit.ready_entity_id,
            ):
                if entity_id:
                    entity_ids.add(entity_id)

        for gate in room.gates:
            entity_ids.add(gate.entity_id)
            if gate.feedback_entity_id:
                entity_ids.add(gate.feedback_entity_id)
            self._commands.pop(gate.entity_id, None)
            self._last_gate_command.pop(gate.entity_id, None)

        circuit_key = f"circuit:{room.circuit_id}"
        for key in list(self._health_faults):
            if (
                key in entity_ids
                or key in {circuit_key, f"feedback:{circuit_key}"}
                or any(key.endswith(f":{entity_id}") for entity_id in entity_ids)
            ):
                self._health_faults.pop(key, None)

    def set_automation_enabled(self, enabled: bool) -> None:
        if self.config.automation_enabled == enabled:
            return
        self.config = replace(self.config, automation_enabled=enabled)
        self.hass.async_create_task(self._async_save_switches())
        self.hass.async_create_task(self.async_request_refresh())

    async def _async_save_switches(self) -> None:
        if self._store is None:
            return
        self._runtime[CONF_AUTOMATION_ENABLED] = self.config.automation_enabled
        await self._store.async_save(self._runtime)

    def set_keep_alive_enabled(self, enabled: bool) -> None:
        self.options.keep_alive_enabled = enabled
        if self._keep_alive_unsub is not None:
            self._keep_alive_unsub()
            self._keep_alive_unsub = None
        if enabled and self._started:
            self._keep_alive_unsub = async_track_time_interval(
                self.hass,
                self._async_keep_alive,
                timedelta(seconds=max(10, self.options.keep_alive_interval)),
            )
        self.async_update_listeners()

    def set_keep_alive_interval(self, seconds: int) -> None:
        self.options.keep_alive_interval = max(10, int(seconds))
        if self.options.keep_alive_enabled:
            self.set_keep_alive_enabled(True)

