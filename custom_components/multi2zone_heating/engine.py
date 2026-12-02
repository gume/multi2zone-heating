"""Deterministic control engine for Multi2Zone Heating.

The engine is deliberately free of Home Assistant imports.  It receives the
current configuration, the latched runtime state and the current input snapshot
and returns a complete decision plus the next latched state.  All timing is
driven by ``inputs.now`` so the same code can be replayed in tests and in the
simulator.
"""

from __future__ import annotations

from dataclasses import replace

from .models import (
    BoilerDecision,
    BoilerInhibitReason,
    BoilerMode,
    BoilerState,
    CircuitDecision,
    CircuitInput,
    CircuitMode,
    CircuitRuntime,
    CircuitState,
    EngineState,
    ExternalCircuitDecision,
    GateDecision,
    GateInput,
    HealthState,
    InhibitReason,
    OverrunMode,
    ParityReason,
    RoomDecision,
    RoomInput,
    RoomLatch,
    RoomState,
    SystemConfig,
    SystemDecision,
    SystemInput,
    SystemState,
)


def _clone_state(state: EngineState) -> EngineState:
    """Deep-enough copy so callers can keep the previous snapshot."""

    return EngineState(
        rooms={key: replace(latch) for key, latch in state.rooms.items()},
        circuits={key: replace(runtime) for key, runtime in state.circuits.items()},
        boiler=replace(state.boiler),
        first_circuit_on_at=state.first_circuit_on_at,
        boiler_demand_off_since=state.boiler_demand_off_since,
    )


def _health(inputs: SystemInput, circuit_id: str) -> HealthState:
    circuit = inputs.circuits.get(circuit_id)
    if circuit is None:
        return HealthState(available=False, reason="circuit_not_provided")
    return circuit.health


def _circuit_input(inputs: SystemInput, circuit_id: str) -> CircuitInput:
    return inputs.circuits.get(
        circuit_id,
        CircuitInput(id=circuit_id, health=HealthState(available=False, reason="circuit_not_provided")),
    )


def _gate_decisions(
    room,
    room_input: RoomInput,
    demand: bool,
    now: float,
) -> tuple[tuple[GateDecision, ...], bool, bool]:
    """Return gate decisions, whether any gate faulted and effective open state."""

    provided = {gate.id: gate for gate in room_input.gates}
    decisions: list[GateDecision] = []
    any_open = False
    any_fault = False

    for gate in room.gates:
        gate_input = provided.get(gate.id)
        if gate_input is None:
            gate_input = GateInput(
                id=gate.id,
                available=False,
                fault=True,
                fault_reason="gate_not_provided",
            )

        commanded = demand
        actual = (
            gate_input.feedback_open
            if gate_input.feedback_open is not None
            else gate_input.open
        )

        fault = gate_input.fault or not gate_input.available
        reason = gate_input.fault_reason

        # Command acknowledgement: only flag after the gate-specific timeout.
        if (
            not fault
            and gate_input.commanded_open is not None
            and gate_input.last_command_at is not None
            and now - gate_input.last_command_at >= gate.command_timeout
            and actual != gate_input.commanded_open
        ):
            fault = True
            reason = "command_timeout"

        # Direct commanded/feedback mismatch.
        if (
            not fault
            and gate_input.feedback_open is not None
            and gate_input.open != gate_input.feedback_open
            and gate_input.last_command_at is not None
            and now - gate_input.last_command_at >= gate.command_timeout
        ):
            fault = True
            reason = "feedback_mismatch"

        effective_open = gate_input.effective_open or fault
        any_open = any_open or effective_open
        any_fault = any_fault or fault

        decisions.append(
            GateDecision(
                id=gate.id,
                open=effective_open,
                fault=fault,
                commanded_open=commanded,
                reason=reason,
            )
        )

    gate_open_effective = (not room.gates) or any_open
    return tuple(decisions), any_fault, gate_open_effective


def evaluate(
    config: SystemConfig,
    state: EngineState,
    inputs: SystemInput,
) -> tuple[SystemDecision, EngineState]:
    """Evaluate one control cycle.

    The function is pure: the supplied ``state`` is never mutated.  Callers must
    persist the returned state.
    """

    now = inputs.now
    timings = config.timings
    automation_active = config.automation_enabled and inputs.automation_enabled
    new_state = _clone_state(state)

    for room in config.rooms:
        new_state.rooms.setdefault(room.id, RoomLatch())
    for circuit in config.managed_circuits:
        new_state.circuits.setdefault(circuit.id, CircuitRuntime())

    boiler_input = inputs.boiler
    boiler_health = boiler_input.health
    boiler_active = boiler_input.active

    # ------------------------------------------------------------------
    # Pass 1 - room intent, actionable demand and gate commands
    # ------------------------------------------------------------------
    room_data: dict[str, tuple[RoomInput, bool, bool, tuple[GateDecision, ...], bool, bool]] = {}
    room_demands: dict[str, bool] = {}

    for room in config.rooms:
        room_input = inputs.rooms.get(
            room.id,
            RoomInput(enabled=False, request=False, request_available=False),
        )
        latch = new_state.rooms[room.id]

        circuit_health = _health(inputs, room.circuit_id)
        path_healthy = circuit_health.ok and boiler_health.ok

        wants_heat = (
            automation_active
            and room_input.enabled
            and room_input.request_available
            and room_input.request
            and not room_input.manual_inhibit
        )

        # Debounce the rising edge and hold the falling edge.  A disabled or
        # unhealthy room never holds demand.
        if wants_heat and path_healthy:
            if latch.demand_since is None:
                latch.demand_since = now
            debounced = (now - latch.demand_since) >= timings.demand_debounce
        else:
            latch.demand_since = None
            debounced = False

        # The hold runs from the last time the thermostat asked and kept asking
        # past the debounce.  Anchoring it on the decision instead would re-arm
        # the window on every pass - the engine runs every reconcile interval -
        # and a single request would hold the plant on for ever.
        holding = (
            not debounced
            and room_input.enabled
            and path_healthy
            and latch.last_request_at is not None
            and (now - latch.last_request_at) < timings.demand_hold
        )
        demand = debounced or holding

        if debounced:
            latch.last_request_at = now

        gate_decisions, gate_fault, gate_open_effective = _gate_decisions(
            room, room_input, demand, now
        )

        room_data[room.id] = (
            room_input,
            wants_heat,
            demand,
            gate_decisions,
            gate_fault,
            gate_open_effective,
        )
        room_demands[room.id] = demand

    # ------------------------------------------------------------------
    # Pass 2 - circuit demand and boiler demand
    # ------------------------------------------------------------------
    managed_ids = {circuit.id for circuit in config.managed_circuits}
    circuit_demands: dict[str, bool] = {circuit_id: False for circuit_id in managed_ids}
    for room in config.rooms:
        if room.circuit_id in circuit_demands:
            circuit_demands[room.circuit_id] = (
                circuit_demands[room.circuit_id] or room_demands[room.id]
            )

    boiler_demand = any(circuit_demands.values())

    boiler_runtime = new_state.boiler
    if boiler_demand:
        if boiler_runtime.demand_since is None:
            boiler_runtime.demand_since = now
        new_state.boiler_demand_off_since = None
    else:
        boiler_runtime.demand_since = None
        if new_state.boiler_demand_off_since is None:
            new_state.boiler_demand_off_since = now

    # Boiler command / desired state.
    desired_on: bool | None
    if boiler_input.mode is BoilerMode.MANAGED:
        if not automation_active:
            desired_on = False
        elif boiler_demand:
            desired_on = True
            # Respect the minimum off time.
            if (
                not boiler_input.on
                and boiler_runtime.last_off_at is not None
                and (now - boiler_runtime.last_off_at) < config.boiler.min_off_seconds
            ):
                desired_on = False
        else:
            desired_on = False
            # Respect the minimum on time and the configured off delay.
            if (
                boiler_input.on
                and boiler_runtime.last_on_at is not None
                and (now - boiler_runtime.last_on_at) < config.boiler.min_on_seconds
            ):
                desired_on = True
            elif (
                new_state.boiler_demand_off_since is not None
                and (now - new_state.boiler_demand_off_since) < config.boiler.off_delay_seconds
            ):
                desired_on = True
    else:
        # External boiler: the integration never commands it.
        desired_on = None

    # Boiler inhibition.
    boiler_inhibit_reason = BoilerInhibitReason.NONE
    if not boiler_health.available:
        boiler_inhibit_reason = BoilerInhibitReason.UNAVAILABLE
    elif not boiler_health.ok:
        boiler_inhibit_reason = BoilerInhibitReason.FAULT
    elif (
        boiler_input.mode is BoilerMode.EXTERNAL
        and boiler_demand
        and not boiler_active
        and boiler_runtime.demand_since is not None
        and (now - boiler_runtime.demand_since) >= config.boiler.response_timeout_seconds
    ):
        boiler_inhibit_reason = BoilerInhibitReason.EXTERNAL_OFF
    elif (
        boiler_input.mode is BoilerMode.MANAGED
        and desired_on
        and not boiler_active
        and boiler_runtime.demand_since is not None
        and (now - boiler_runtime.demand_since) >= config.boiler.response_timeout_seconds
    ):
        boiler_inhibit_reason = BoilerInhibitReason.COMMAND_FAILED

    boiler_inhibited = boiler_inhibit_reason is not BoilerInhibitReason.NONE

    # Boiler on without demand (after the off delay and response grace).  An
    # external boiler belongs to another controller, so its run-on is not parity.
    unexpected_on = False
    if (
        boiler_input.mode is BoilerMode.MANAGED
        and boiler_active
        and not boiler_demand
        and new_state.boiler_demand_off_since is not None
        and (now - new_state.boiler_demand_off_since)
        >= config.boiler.off_delay_seconds + config.boiler.response_timeout_seconds
    ):
        unexpected_on = True

    if boiler_inhibited:
        boiler_state = BoilerState.INHIBITED
    elif not boiler_health.ok:
        boiler_state = BoilerState.FAULT
    elif boiler_input.mode is BoilerMode.EXTERNAL:
        boiler_state = BoilerState.EXTERNAL if boiler_active else BoilerState.OFF
    elif boiler_active and boiler_demand:
        boiler_state = BoilerState.HEATING
    elif boiler_active and not boiler_demand:
        boiler_state = BoilerState.COOLDOWN
    elif desired_on:
        boiler_state = BoilerState.PREHEAT
    else:
        boiler_state = BoilerState.OFF

    boiler_decision = BoilerDecision(
        mode=boiler_input.mode,
        demand=boiler_demand,
        desired_on=desired_on,
        inhibited=boiler_inhibited,
        inhibit_reason=boiler_inhibit_reason,
        unexpected_on=unexpected_on,
        external_on=boiler_active and boiler_input.mode is BoilerMode.EXTERNAL,
        active=boiler_active,
        health_ok=boiler_health.ok,
        health_reason=boiler_health.reason,
        state=boiler_state,
    )

    # ------------------------------------------------------------------
    # Pass 3 - circuit decisions (preheat, overrun, parity)
    # ------------------------------------------------------------------
    circuit_decisions: dict[str, CircuitDecision] = {}
    parity_reasons: list[ParityReason] = []
    if unexpected_on:
        parity_reasons.append(ParityReason.UNEXPECTED_BOILER)

    for circuit in config.managed_circuits:
        runtime = new_state.circuits[circuit.id]
        circuit_input = _circuit_input(inputs, circuit.id)
        health = circuit_input.health
        demand = circuit_demands.get(circuit.id, False)

        if demand:
            runtime.overrun_until = None
            runtime.last_demand_at = now
        else:
            if runtime.was_demand and circuit.overrun_mode is OverrunMode.MANAGED:
                runtime.overrun_until = now + circuit.overrun_seconds
            runtime.last_demand_at = runtime.last_demand_at or now

        overrun = bool(
            not demand
            and runtime.overrun_until is not None
            and now < runtime.overrun_until
        )

        desired = demand or overrun

        # Preheat: keep the circuit closed until the managed boiler is running
        # (or the preheat window has elapsed).
        preheat = False
        if (
            demand
            and boiler_input.mode is BoilerMode.MANAGED
            and not boiler_active
            and boiler_runtime.demand_since is not None
            and (now - boiler_runtime.demand_since) < circuit.preheat_seconds
        ):
            desired = False
            preheat = True

        if not automation_active:
            desired = False
            overrun = False
            preheat = False

        external_overrun = bool(
            not demand
            and circuit.overrun_mode is OverrunMode.EXTERNAL
            and circuit_input.active
        )
        overrun_stuck = bool(
            external_overrun
            and runtime.last_demand_at is not None
            and (now - runtime.last_demand_at) >= circuit.external_overrun_timeout
        )
        unexpected_circuit = bool(
            not demand
            and not external_overrun
            and not overrun
            and circuit_input.active
            and runtime.last_demand_at is not None
            and (now - runtime.last_demand_at)
            >= config.boiler.off_delay_seconds + config.boiler.response_timeout_seconds
        )

        parity = ParityReason.NONE
        if overrun_stuck:
            parity = ParityReason.EXTERNAL_OVERRUN_STUCK
        elif unexpected_circuit:
            parity = ParityReason.UNEXPECTED_CIRCUIT

        if not health.ok:
            circuit_state = CircuitState.FAULT
        elif overrun:
            circuit_state = CircuitState.OVERRUN
        elif preheat:
            circuit_state = CircuitState.PREHEAT
        elif demand and circuit_input.active:
            circuit_state = CircuitState.HEATING
        else:
            circuit_state = CircuitState.OFF

        if parity is not ParityReason.NONE:
            parity_reasons.append(parity)

        circuit_decisions[circuit.id] = CircuitDecision(
            circuit_id=circuit.id,
            name=circuit.name,
            mode=circuit.mode,
            demand=demand,
            desired_on=desired,
            active=circuit_input.active,
            overrun=overrun,
            external_overrun=external_overrun,
            state=circuit_state,
            health_ok=health.ok,
            health_reason=health.reason,
            parity=parity,
        )

        runtime.was_demand = demand
        runtime.desired_on = desired
        was_on = runtime.was_on
        if circuit_input.active and not was_on:
            runtime.last_on_at = now
        elif not circuit_input.active and was_on:
            runtime.last_off_at = now
        runtime.was_on = circuit_input.active

    # ------------------------------------------------------------------
    # Pass 4 - room heating, inhibition and parity
    # ------------------------------------------------------------------
    room_decisions: dict[str, RoomDecision] = {}

    for room in config.rooms:
        room_input, wants_heat, demand, gate_decisions, gate_fault, gate_open_effective = room_data[room.id]
        latch = new_state.rooms[room.id]
        circuit_input = _circuit_input(inputs, room.circuit_id)
        circuit_active = circuit_input.active
        circuit_health = circuit_input.health

        heating = bool(
            demand
            and circuit_active
            and boiler_active
            and gate_open_effective
        )

        # No-delivery latch: demand is actionable but heat never arrives.
        if demand and not heating:
            if latch.no_delivery_since is None:
                latch.no_delivery_since = now
            if (now - latch.no_delivery_since) >= room.delivery_timeout:
                latch.no_delivery_latched_at = now
        elif heating:
            latch.no_delivery_since = None
            latch.no_delivery_latched_at = None
        else:
            # Nothing is demanded or delivered: stop counting, and let the latch
            # retry.  An inhibited thermostat never asks for heat, so a latch
            # that only cleared on delivery would lock the room for good.
            latch.no_delivery_since = None
            if (
                latch.no_delivery_latched_at is not None
                and (now - latch.no_delivery_latched_at) >= timings.no_delivery_retry
            ):
                latch.no_delivery_latched_at = None

        if heating:
            latch.last_heating_at = now

        inhibit_reason = InhibitReason.NONE
        if not automation_active or not room_input.enabled:
            inhibit_reason = InhibitReason.DISABLED
        elif room_input.manual_inhibit:
            inhibit_reason = InhibitReason.MANUAL
        elif not room_input.request_available:
            inhibit_reason = InhibitReason.REQUEST_UNAVAILABLE
        elif not circuit_health.ok:
            inhibit_reason = InhibitReason.CIRCUIT_FAULT
        elif not boiler_health.ok:
            inhibit_reason = InhibitReason.BOILER_FAULT
        elif latch.no_delivery_latched_at is not None:
            inhibit_reason = InhibitReason.NO_DELIVERY

        inhibit = inhibit_reason is not InhibitReason.NONE

        circuit_decision = circuit_decisions.get(room.circuit_id)
        overrun_expected = bool(
            circuit_decision
            and (circuit_decision.overrun or circuit_decision.external_overrun)
        )
        heat_without_demand = bool(
            not wants_heat
            and not demand
            and circuit_active
            and boiler_active
            and gate_open_effective
            and not overrun_expected
        )

        parity = ParityReason.NONE
        if heat_without_demand:
            parity = ParityReason.HEAT_WITHOUT_DEMAND
        elif gate_fault:
            parity = ParityReason.GATE_FAULT
        elif demand and not heating:
            parity = ParityReason.DEMAND_WITHOUT_HEAT

        if parity is not ParityReason.NONE:
            parity_reasons.append(parity)

        if not room_input.enabled:
            room_state = RoomState.OFF
        elif inhibit:
            room_state = RoomState.INHIBITED
        elif heating:
            room_state = RoomState.HEATING
        elif demand:
            room_state = RoomState.WAITING
        elif heat_without_demand:
            room_state = RoomState.PASSIVE_HEAT
        else:
            room_state = RoomState.IDLE

        room_decisions[room.id] = RoomDecision(
            room_id=room.id,
            name=room.name,
            enabled=room_input.enabled,
            request=room_input.request,
            wants_heat=wants_heat,
            demand=demand,
            heating=heating,
            inhibit=inhibit,
            inhibit_reason=inhibit_reason,
            parity=parity is not ParityReason.NONE,
            parity_reason=parity,
            gate_open_effective=gate_open_effective,
            gate_fault=gate_fault,
            gate_commands=gate_decisions,
            state=room_state,
            no_delivery_pending=latch.no_delivery_latched_at is not None,
        )

    # ------------------------------------------------------------------
    # Pass 5 - external (display-only) circuits
    # ------------------------------------------------------------------
    external_decisions: dict[str, ExternalCircuitDecision] = {}
    for circuit in config.external_circuits:
        circuit_input = inputs.external_circuits.get(circuit.id)
        if circuit_input is None:
            external_decisions[circuit.id] = ExternalCircuitDecision(
                circuit_id=circuit.id,
                name=circuit.name,
                on=False,
                available=False,
                state=CircuitState.FAULT,
            )
            continue
        external_decisions[circuit.id] = ExternalCircuitDecision(
            circuit_id=circuit.id,
            name=circuit.name,
            on=circuit_input.on,
            available=circuit_input.available,
            state=(
                CircuitState.EXTERNAL
                if circuit_input.on and circuit_input.available
                else CircuitState.FAULT
                if not circuit_input.available
                else CircuitState.OFF
            ),
        )

    # ------------------------------------------------------------------
    # System state
    # ------------------------------------------------------------------
    if not config.automation_enabled or not inputs.automation_enabled:
        system_state = SystemState.DISABLED
    elif not boiler_health.ok or any(
        not _health(inputs, circuit.id).ok for circuit in config.managed_circuits
    ):
        system_state = SystemState.FAULT
    elif boiler_demand:
        system_state = SystemState.HEATING if boiler_active else SystemState.PREHEAT
    elif boiler_active:
        system_state = SystemState.COOLDOWN
    else:
        system_state = SystemState.IDLE

    decision = SystemDecision(
        timestamp=now,
        state=system_state,
        rooms=room_decisions,
        circuits=circuit_decisions,
        boiler=boiler_decision,
        external_circuits=external_decisions,
        parity_reasons=tuple(dict.fromkeys(parity_reasons)),
    )

    was_on = new_state.boiler.was_on
    if boiler_active and not was_on:
        new_state.boiler.last_on_at = now
    elif not boiler_active and was_on:
        new_state.boiler.last_off_at = now
    new_state.boiler.was_on = boiler_active
    new_state.boiler.desired_on = bool(desired_on)

    return decision, new_state
