"""Truth-table tests for the pure control engine."""

from __future__ import annotations

from custom_components.multi2zone_heating.engine import evaluate
from custom_components.multi2zone_heating.models import (
    GateInput,
    HealthState,
    InhibitReason,
    ParityReason,
    RoomState,
    SystemState,
)
from tests.helpers import (
    initial_state,
    make_boiler,
    make_gate,
    make_inputs,
    make_room,
    make_system,
    make_timings,
)


def test_heating_when_request_and_plant_on():
    config = make_system()
    decision, _ = evaluate(config, initial_state(), make_inputs(config))

    room = decision.rooms["r1"]
    assert room.wants_heat is True
    assert room.demand is True
    assert room.heating is True
    assert room.inhibit is False
    assert room.parity is False
    assert room.state is RoomState.HEATING

    assert decision.circuits["c1"].demand is True
    assert decision.boiler.demand is True
    assert decision.state is SystemState.HEATING


def test_disabled_room_inhibits_and_does_not_demand():
    config = make_system()
    decision, _ = evaluate(
        config, initial_state(), make_inputs(config, enabled=False)
    )

    room = decision.rooms["r1"]
    assert room.demand is False
    assert room.heating is False
    assert room.inhibit is True
    assert room.inhibit_reason is InhibitReason.DISABLED
    assert room.state is RoomState.OFF
    assert decision.circuits["c1"].demand is False
    assert decision.boiler.demand is False


def test_request_unavailable_inhibits():
    config = make_system()
    decision, _ = evaluate(
        config,
        initial_state(),
        make_inputs(config, request_available=False),
    )

    room = decision.rooms["r1"]
    assert room.demand is False
    assert room.inhibit is True
    assert room.inhibit_reason is InhibitReason.REQUEST_UNAVAILABLE


def test_manual_inhibit():
    config = make_system()
    decision, _ = evaluate(
        config, initial_state(), make_inputs(config, manual_inhibit=True)
    )

    room = decision.rooms["r1"]
    assert room.demand is False
    assert room.inhibit is True
    assert room.inhibit_reason is InhibitReason.MANUAL


def test_circuit_fault_inhibits_room_and_boiler_does_not_demand():
    config = make_system()
    decision, _ = evaluate(
        config,
        initial_state(),
        make_inputs(config, circuit_health=HealthState(fault=True, reason="fault")),
    )

    room = decision.rooms["r1"]
    assert room.demand is False
    assert room.inhibit is True
    assert room.inhibit_reason is InhibitReason.CIRCUIT_FAULT
    assert decision.circuits["c1"].health_ok is False
    assert decision.boiler.demand is False
    assert decision.state is SystemState.FAULT


def test_boiler_fault_inhibits_room():
    config = make_system()
    decision, _ = evaluate(
        config,
        initial_state(),
        make_inputs(config, boiler_health=HealthState(fault=True, reason="fault")),
    )

    room = decision.rooms["r1"]
    assert room.demand is False
    assert room.inhibit is True
    assert room.inhibit_reason is InhibitReason.BOILER_FAULT
    assert decision.state is SystemState.FAULT


def test_request_off_gate_closed_is_clean():
    config = make_system(rooms=[make_room(gates=(make_gate(),))])
    decision, _ = evaluate(
        config,
        initial_state(),
        make_inputs(
            config,
            request=False,
            gates={"r1": (GateInput(id="g1", open=False),)},
        ),
    )

    room = decision.rooms["r1"]
    assert room.demand is False
    assert room.heating is False
    assert room.inhibit is False
    assert room.parity is False
    assert room.gate_open_effective is False
    assert room.state is RoomState.IDLE
    assert room.gate_commands[0].commanded_open is False


def test_request_off_gate_open_is_heat_without_demand():
    config = make_system(rooms=[make_room(gates=(make_gate(),))])
    decision, _ = evaluate(
        config,
        initial_state(),
        make_inputs(
            config,
            request=False,
            gates={"r1": (GateInput(id="g1", open=True),)},
        ),
    )

    room = decision.rooms["r1"]
    assert room.demand is False
    assert room.heating is False
    assert room.inhibit is False
    assert room.parity is True
    assert room.parity_reason is ParityReason.HEAT_WITHOUT_DEMAND
    assert room.state is RoomState.PASSIVE_HEAT


def test_request_off_without_gate_is_heat_without_demand():
    config = make_system(boiler=make_boiler(off_delay_seconds=60))
    decision, _ = evaluate(
        config, initial_state(), make_inputs(config, request=False)
    )

    room = decision.rooms["r1"]
    assert room.inhibit is False
    assert room.parity_reason is ParityReason.HEAT_WITHOUT_DEMAND
    assert decision.parity_reasons == (ParityReason.HEAT_WITHOUT_DEMAND,)


def test_disabled_room_with_open_gate_reports_parity_not_inhibit_only():
    config = make_system(rooms=[make_room(gates=(make_gate(),))])
    decision, _ = evaluate(
        config,
        initial_state(),
        make_inputs(
            config,
            enabled=False,
            gates={"r1": (GateInput(id="g1", open=True),)},
        ),
    )

    room = decision.rooms["r1"]
    assert room.inhibit is True
    assert room.inhibit_reason is InhibitReason.DISABLED
    assert room.parity_reason is ParityReason.HEAT_WITHOUT_DEMAND


def test_gate_fault_is_assumed_open_and_reported():
    config = make_system(rooms=[make_room(gates=(make_gate(),))])
    decision, _ = evaluate(
        config,
        initial_state(),
        make_inputs(
            config,
            gates={
                "r1": (
                    GateInput(
                        id="g1",
                        open=False,
                        fault=True,
                        fault_reason="unavailable",
                    ),
                )
            },
        ),
    )

    room = decision.rooms["r1"]
    assert room.gate_fault is True
    assert room.gate_open_effective is True
    assert room.heating is True
    assert room.inhibit is False
    assert room.parity_reason is ParityReason.GATE_FAULT


def test_gate_command_timeout_is_a_fault_and_fails_open():
    config = make_system(rooms=[make_room(gates=(make_gate(),))])
    decision, _ = evaluate(
        config,
        initial_state(),
        make_inputs(
            config,
            now=100,
            gates={
                "r1": (
                    GateInput(
                        id="g1",
                        open=False,
                        commanded_open=True,
                        last_command_at=90,
                    ),
                )
            },
        ),
    )

    room = decision.rooms["r1"]
    assert room.gate_fault is True
    assert room.gate_open_effective is True
    assert room.heating is True
    assert room.parity_reason is ParityReason.GATE_FAULT


def test_multiple_gates_any_open_wins():
    config = make_system(
        rooms=[make_room(gates=(make_gate(), make_gate(id="g2", name="Gate 2")))],
    )
    decision, _ = evaluate(
        config,
        initial_state(),
        make_inputs(
            config,
            gates={
                "r1": (
                    GateInput(id="g1", open=False),
                    GateInput(id="g2", open=True),
                )
            },
        ),
    )

    room = decision.rooms["r1"]
    assert room.gate_open_effective is True
    assert room.heating is True
    assert [command.commanded_open for command in room.gate_commands] == [True, True]


def test_demand_without_heat_then_no_delivery_inhibit():
    config = make_system(
        rooms=[make_room(gates=(make_gate(),), delivery_timeout=10)]
    )
    state = initial_state()
    gates = {"r1": (GateInput(id="g1", open=False),)}

    first, state = evaluate(
        config, state, make_inputs(config, now=100, gates=gates)
    )
    assert first.rooms["r1"].demand is True
    assert first.rooms["r1"].heating is False
    assert first.rooms["r1"].inhibit is False
    assert first.rooms["r1"].parity_reason is ParityReason.DEMAND_WITHOUT_HEAT

    second, _ = evaluate(
        config, state, make_inputs(config, now=111, gates=gates)
    )
    room = second.rooms["r1"]
    assert room.demand is True
    assert room.heating is False
    assert room.inhibit is True
    assert room.inhibit_reason is InhibitReason.NO_DELIVERY
    assert room.no_delivery_pending is True


def test_automation_disabled_stops_all_managed_outputs():
    config = make_system(
        rooms=[make_room(gates=(make_gate(),), enabled_by_default=True)]
    )
    state = initial_state()
    gates = {"r1": (GateInput(id="g1", open=True),)}

    decision, state = evaluate(
        config,
        state,
        make_inputs(
            config,
            now=100,
            gates=gates,
            automation_enabled=False,
            circuit_on=True,
            boiler_on=True,
        ),
    )

    room = decision.rooms["r1"]
    assert room.demand is False
    assert room.inhibit is True
    assert room.inhibit_reason is InhibitReason.DISABLED
    assert room.gate_commands[0].commanded_open is False
    assert decision.circuits["c1"].desired_on is False
    assert decision.boiler.desired_on is False
    assert decision.state is SystemState.DISABLED


def test_demand_hold_keeps_demand_after_request_drops():
    config = make_system(timings=make_timings(demand_hold=60))
    state = initial_state()

    first, state = evaluate(config, state, make_inputs(config, now=100))
    assert first.rooms["r1"].demand is True

    second, state = evaluate(
        config, state, make_inputs(config, now=110, request=False)
    )
    assert second.rooms["r1"].demand is True
    assert second.rooms["r1"].parity is False

    third, _ = evaluate(config, state, make_inputs(config, now=170, request=False))
    assert third.rooms["r1"].demand is False


def test_no_delivery_latch_retries_when_nothing_is_demanded():
    """An inhibited thermostat stops demanding: the latch must not deadlock."""

    config = make_system(
        rooms=[make_room(gates=(make_gate(),), delivery_timeout=10)],
        timings=make_timings(no_delivery_retry=60),
    )
    state = initial_state()
    gates = {"r1": (GateInput(id="g1", open=False),)}

    _, state = evaluate(config, state, make_inputs(config, now=100, gates=gates))
    latched, state = evaluate(config, state, make_inputs(config, now=111, gates=gates))
    assert latched.rooms["r1"].inhibit_reason is InhibitReason.NO_DELIVERY

    # Still latched inside the retry window, with the request gone.
    held, state = evaluate(config, state, make_inputs(config, now=140, request=False))
    assert held.rooms["r1"].inhibit_reason is InhibitReason.NO_DELIVERY

    # Past the retry window the latch clears, so heat can be asked for again.
    cleared, _ = evaluate(config, state, make_inputs(config, now=180, request=False))
    assert cleared.rooms["r1"].inhibit is False
    assert cleared.rooms["r1"].inhibit_reason is InhibitReason.NONE


def test_hold_expires_while_the_engine_keeps_refreshing():
    """A hold must end even when the engine runs faster than the window.

    The coordinator reconciles every 30 s by default, and any state change
    triggers another pass.  A hold anchored on the decision instead of on the
    request re-arms itself on every pass, so one request held the plant on for
    ever: that is the "demand on, request off, nine minutes" report.
    """

    config = make_system(timings=make_timings(demand_hold=60, demand_debounce=0))
    state = initial_state()

    decision, state = evaluate(config, state, make_inputs(config, now=100))
    assert decision.rooms["r1"].demand is True

    seen: list[tuple[float, bool]] = []
    for step in range(1, 13):
        now = 100 + step * 25
        decision, state = evaluate(
            config, state, make_inputs(config, now=now, request=False)
        )
        seen.append((now, decision.rooms["r1"].demand))

    assert seen[0] == (125, True)  # inside the 60 s window
    assert seen[1] == (150, True)  # 50 s, still inside
    assert all(demand is False for now, demand in seen if now - 100 >= 60)


def test_a_blip_shorter_than_the_debounce_never_holds():
    """Ignoring a short request must not turn it into a long hold."""

    config = make_system(timings=make_timings(demand_hold=60, demand_debounce=10))
    state = initial_state()

    first, state = evaluate(config, state, make_inputs(config, now=100))
    assert first.rooms["r1"].demand is False

    second, state = evaluate(
        config, state, make_inputs(config, now=105, request=False)
    )
    assert second.rooms["r1"].demand is False

    third, _ = evaluate(config, state, make_inputs(config, now=115, request=False))
    assert third.rooms["r1"].demand is False
