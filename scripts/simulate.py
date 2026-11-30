#!/usr/bin/env python3
"""A small way to play with the pure engine without Home Assistant.

Run:

    python3 scripts/simulate.py                # default demo
    python3 scripts/simulate.py --rooms 3 --steps 12 --step 600
    python3 scripts/simulate.py --room-a 3 --room-b 1

The script uses the same building blocks as the automated tests: the pure
engine, the in-process fake plant and the sample system builder.
"""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from custom_components.multi2zone_heating.engine import evaluate  # noqa: E402
from test_environment.fake_plant import (  # noqa: E402
    FakeBoiler,
    FakeCircuit,
    FakeGate,
    FakePlant,
    FakeRoom,
)
from tests.helpers import (  # noqa: E402
    GateInput,
    initial_state,
    make_gate,
    make_inputs,
    make_room,
    make_system,
    make_timings,
)


def build(args: argparse.Namespace) -> tuple[FakePlant, object]:
    rooms = [
        make_room(
            room_id=f"room{i}",
            gates=(make_gate(gate_id=f"gate{i}"),),
            enabled_by_default=True,
        )
        for i in range(1, args.rooms + 1)
    ]
    # Use the same wall clock for the engine and the plant so timeouts work.
    timings = make_timings(demand_debounce=args.debounce, demand_hold=0.0)
    config = make_system(rooms=rooms, timings=timings)

    plant = FakePlant(
        rooms=[
            FakeRoom(
                id=f"room{i}",
                circuit_id="c1",
                gate_ids=[f"gate{i}"],
                temperature=args.room_a if i == 1 else args.room_b,
                target=args.target,
            )
            for i in range(1, args.rooms + 1)
        ],
        circuits=[FakeCircuit(id="c1", on=True, feedback=True)],
        boiler=FakeBoiler(on=True, feedback=True),
        gates=[FakeGate(id=f"gate{i}", open=True, feedback=True)
               for i in range(1, args.rooms + 1)],
        outdoor=args.outdoor,
    )
    return plant, config


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rooms", type=int, default=2)
    parser.add_argument("--room-a", type=float, default=18.0)
    parser.add_argument("--room-b", type=float, default=20.0)
    parser.add_argument("--target", type=float, default=21.0)
    parser.add_argument("--outdoor", type=float, default=5.0)
    parser.add_argument("--step", type=float, default=600.0)
    parser.add_argument("--steps", type=int, default=8)
    parser.add_argument("--debounce", type=float, default=0.0)
    args = parser.parse_args()

    plant, config = build(args)
    state = initial_state()

    header = (
        f"{'t(s)':>7} {'boiler':>7} "
        + " ".join(f"{room:>9}" for room in plant.rooms)
        + "  demand"
    )
    print(header)
    print("-" * len(header))

    now = 0.0
    for _ in range(args.steps):
        decision, state = evaluate(
            config,
            state,
            make_inputs(
                config,
                now=now,
                gates={
                    room.id: tuple(
                        GateInput(
                            id=gate.id,
                            open=gate.open,
                            feedback_open=gate.feedback,
                        )
                        for gate in plant.gates.values()
                        if gate.id in room.gate_ids
                    )
                    for room in plant.rooms.values()
                },
                # The plant model produces the request.
                request={room.id: room.request for room in plant.rooms.values()},
                circuit_on={
                    circuit.id: circuit.on
                    for circuit in plant.circuits.values()
                },
                boiler_on=plant.boiler.on,
            ),
        )

        # Apply the decided commands to the plant.
        for circuit_id, circuit_decision in decision.circuits.items():
            circuit = plant.circuits[circuit_id]
            circuit.on = circuit.feedback = bool(circuit_decision.desired_on)
        if decision.boiler.desired_on is not None:
            plant.boiler.on = plant.boiler.feedback = decision.boiler.desired_on
        for room_decision in decision.rooms.values():
            for gate_decision in room_decision.gate_commands:
                gate = plant.gates[gate_decision.id]
                gate.open = gate.feedback = bool(gate_decision.commanded_open)

        demands = sum(1 for room in decision.rooms.values() if room.demand)
        print(
            f"{now:7.0f} {'on' if plant.boiler.on else 'off':>7} "
            + " ".join(
                f"{room.temperature:5.2f}{'*' if plant.heating(room) else ' '}"
                for room in plant.rooms.values()
            )
            + f"  {demands}/{len(decision.rooms)}"
        )

        plant.advance(args.step, step=min(10.0, args.step))
        now += args.step

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
