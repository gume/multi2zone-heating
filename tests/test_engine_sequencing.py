"""Sequencing, boiler-mode and external-circuit tests."""

from __future__ import annotations

from custom_components.multi2zone_heating.engine import evaluate
from custom_components.multi2zone_heating.models import (
    BoilerInhibitReason,
    BoilerMode,
    BoilerState,
    CircuitMode,
    CircuitState,
    ExternalCircuitInput,
    InhibitReason,
    OverrunMode,
    ParityReason,
    SystemState,
)
from tests.helpers import (
    initial_state,
    make_boiler,
    make_circuit,
    make_inputs,
    make_room,
    make_system,
)


def test_external_circuit_is_display_only_and_does_not_demand_boiler():
    config = make_system(
        rooms=[],
        circuits=[
            make_circuit(),
            make_circuit(
                id="c2",
                name="External circuit",
                mode=CircuitMode.EXTERNAL,
                switch_entity_id=None,
                state_entity_id="binary_sensor.external_circuit",
            ),
        ],
    )
    decision, _ = evaluate(
        config,
        initial_state(),
        make_inputs(
            config,
            boiler_on=False,
            external_circuits={"c2": ExternalCircuitInput(id="c2", on=True)},
        ),
    )

    external = decision.external_circuits["c2"]
    assert external.on is True
    assert external.state is CircuitState.EXTERNAL
    assert decision.boiler.demand is False
    assert decision.boiler.desired_on is False
    assert "c2" not in decision.circuits
    assert decision.state is SystemState.IDLE


def test_external_circuit_unavailable_is_reported_without_control_effect():
    config = make_system(
        rooms=[],
        circuits=[
            make_circuit(),
            make_circuit(
                id="c2",
                name="External circuit",
                mode=CircuitMode.EXTERNAL,
                switch_entity_id=None,
                state_entity_id="binary_sensor.external_circuit",
            ),
        ],
    )
    decision, _ = evaluate(
        config,
        initial_state(),
        make_inputs(
            config,
            boiler_on=False,
            external_circuits={
                "c2": ExternalCircuitInput(id="c2", on=False, available=False)
            },
        ),
    )

    external = decision.external_circuits["c2"]
    assert external.available is False
    assert external.state is CircuitState.FAULT
    assert decision.boiler.demand is False


def test_managed_overrun_keeps_circuit_on_after_demand_ends():
    config = make_system(
        circuits=[
            make_circuit(overrun_mode=OverrunMode.MANAGED, overrun_seconds=60)
        ]
    )
    state = initial_state()

    first, state = evaluate(config, state, make_inputs(config, now=100))
    assert first.circuits["c1"].desired_on is True

    second, state = evaluate(
        config, state, make_inputs(config, now=110, request=False)
    )
    assert second.circuits["c1"].overrun is True
    assert second.circuits["c1"].desired_on is True
    assert second.circuits["c1"].state is CircuitState.OVERRUN
    assert second.rooms["r1"].parity is False

    third, _ = evaluate(config, state, make_inputs(config, now=171, request=False))
    assert third.circuits["c1"].overrun is False
    assert third.circuits["c1"].desired_on is False


def test_external_overrun_is_accepted_then_reported_as_stuck():
    config = make_system(
        circuits=[
            make_circuit(
                overrun_mode=OverrunMode.EXTERNAL,
                external_overrun_timeout=60,
            )
        ]
    )
    state = initial_state()

    _, state = evaluate(config, state, make_inputs(config, now=100))
    accepted, state = evaluate(
        config, state, make_inputs(config, now=110, request=False)
    )
    assert accepted.circuits["c1"].external_overrun is True
    assert accepted.circuits["c1"].parity is ParityReason.NONE
    assert accepted.rooms["r1"].parity is False

    stuck, _ = evaluate(
        config, state, make_inputs(config, now=171, request=False)
    )
    assert stuck.circuits["c1"].external_overrun is True
    assert stuck.circuits["c1"].parity is ParityReason.EXTERNAL_OVERRUN_STUCK
    assert ParityReason.EXTERNAL_OVERRUN_STUCK in stuck.parity_reasons


def test_external_boiler_off_is_reported_and_rooms_stop_delivering():
    config = make_system(
        rooms=[make_room(delivery_timeout=5)],
        boiler=make_boiler(
            mode=BoilerMode.EXTERNAL,
            switch_entity_id=None,
            feedback_entity_id="binary_sensor.boiler_feedback",
            response_timeout_seconds=10,
        ),
    )
    state = initial_state()

    first, state = evaluate(
        config,
        state,
        make_inputs(config, now=100, boiler_on=False, boiler_mode=BoilerMode.EXTERNAL),
    )
    assert first.boiler.demand is True
    assert first.boiler.inhibit_reason is BoilerInhibitReason.NONE

    second, _ = evaluate(
        config,
        state,
        make_inputs(config, now=111, boiler_on=False, boiler_mode=BoilerMode.EXTERNAL),
    )
    assert second.boiler.inhibited is True
    assert second.boiler.inhibit_reason is BoilerInhibitReason.EXTERNAL_OFF
    assert second.boiler.state is BoilerState.INHIBITED
    assert second.rooms["r1"].inhibit_reason is InhibitReason.NO_DELIVERY


def test_external_boiler_running_has_no_command():
    config = make_system(
        boiler=make_boiler(
            mode=BoilerMode.EXTERNAL,
            switch_entity_id=None,
            feedback_entity_id="binary_sensor.boiler_feedback",
        )
    )
    decision, _ = evaluate(
        config,
        initial_state(),
        make_inputs(config, boiler_on=True, boiler_mode=BoilerMode.EXTERNAL),
    )

    assert decision.boiler.desired_on is None
    assert decision.boiler.external_on is True
    assert decision.boiler.state is BoilerState.EXTERNAL


def test_unexpected_boiler_on_without_demand():
    config = make_system(
        boiler=make_boiler(off_delay_seconds=0, response_timeout_seconds=0)
    )
    decision, _ = evaluate(
        config,
        initial_state(),
        make_inputs(config, request=False, circuit_on=False, boiler_on=True),
    )

    assert decision.boiler.demand is False
    assert decision.boiler.unexpected_on is True
    assert decision.boiler.state is BoilerState.COOLDOWN
    assert ParityReason.UNEXPECTED_BOILER in decision.parity_reasons


def test_boiler_min_on_time_is_respected():
    config = make_system(boiler=make_boiler(min_on_seconds=60))
    state = initial_state()

    first, state = evaluate(config, state, make_inputs(config, now=100))
    assert first.boiler.desired_on is True

    second, state = evaluate(
        config, state, make_inputs(config, now=110, request=False)
    )
    assert second.boiler.demand is False
    assert second.boiler.desired_on is True

    third, _ = evaluate(config, state, make_inputs(config, now=171, request=False))
    assert third.boiler.desired_on is False


def test_boiler_min_off_time_is_respected():
    config = make_system(boiler=make_boiler(min_off_seconds=60))
    state = initial_state()

    _, state = evaluate(
        config, state, make_inputs(config, now=100, request=False, boiler_on=True)
    )
    _, state = evaluate(
        config, state, make_inputs(config, now=110, request=False, boiler_on=False)
    )

    blocked, state = evaluate(
        config, state, make_inputs(config, now=120, request=True, boiler_on=False)
    )
    assert blocked.boiler.demand is True
    assert blocked.boiler.desired_on is False

    allowed, _ = evaluate(
        config, state, make_inputs(config, now=171, request=True, boiler_on=False)
    )
    assert allowed.boiler.desired_on is True


def test_circuit_preheat_waits_for_boiler_start():
    config = make_system(
        circuits=[make_circuit(preheat_seconds=10)],
        boiler=make_boiler(),
    )
    state = initial_state()

    first, state = evaluate(
        config, state, make_inputs(config, now=100, boiler_on=False)
    )
    assert first.circuits["c1"].desired_on is False
    assert first.circuits["c1"].state is CircuitState.PREHEAT

    second, _ = evaluate(
        config, state, make_inputs(config, now=111, boiler_on=False)
    )
    assert second.circuits["c1"].desired_on is True


def test_preheat_is_skipped_when_boiler_is_already_running():
    config = make_system(
        circuits=[make_circuit(preheat_seconds=10)],
        boiler=make_boiler(),
    )
    decision, _ = evaluate(config, initial_state(), make_inputs(config, boiler_on=True))
    assert decision.circuits["c1"].desired_on is True


def test_automation_disabled_reports_system_disabled():
    config = make_system()
    decision, _ = evaluate(
        config,
        initial_state(),
        make_inputs(config, automation_enabled=False),
    )
    assert decision.state is SystemState.DISABLED


def test_external_boiler_run_on_is_not_parity():
    """An externally owned boiler may run without demand: that is not parity."""

    config = make_system(
        boiler=make_boiler(
            mode=BoilerMode.EXTERNAL,
            switch_entity_id=None,
            off_delay_seconds=0,
            response_timeout_seconds=0,
        )
    )
    decision, _ = evaluate(
        config,
        initial_state(),
        make_inputs(
            config,
            request=False,
            circuit_on=False,
            boiler_on=True,
            boiler_mode=BoilerMode.EXTERNAL,
        ),
    )

    assert decision.boiler.demand is False
    assert decision.boiler.unexpected_on is False
    assert ParityReason.UNEXPECTED_BOILER not in decision.parity_reasons
