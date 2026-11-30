"""Unit tests for the in-process fake plant."""

from __future__ import annotations

from test_environment.fake_plant import (
    FakeBoiler,
    FakeCircuit,
    FakeGate,
    FakePlant,
    FakeRoom,
)


def _plant(**overrides) -> FakePlant:
    values = {
        "rooms": [
            FakeRoom(
                id="living",
                circuit_id="c1",
                gate_ids=["g1"],
                temperature=18.0,
                target=21.0,
            )
        ],
        "circuits": [FakeCircuit(id="c1")],
        "boiler": FakeBoiler(),
        "gates": [FakeGate(id="g1")],
    }
    values.update(overrides)
    return FakePlant(**values)


def test_heat_requires_boiler_circuit_and_open_gates():
    plant = _plant()
    room = plant.room("living")

    assert plant.heating(room) is False

    plant.boiler.on = True
    plant.circuit("c1").on = True
    assert plant.heating(room) is False

    plant.gate("g1").open = True
    assert plant.heating(room) is True


def test_temperature_rises_when_heating_and_falls_towards_outdoor():
    plant = _plant()
    plant.boiler.on = True
    plant.circuit("c1").on = True
    plant.gate("g1").open = True
    plant.rooms["living"].target = 30.0

    start = plant.room("living").temperature
    plant.advance(600)
    assert plant.room("living").temperature > start

    hot = plant.room("living").temperature
    plant.boiler.on = False
    plant.advance(600)
    assert plant.room("living").temperature < hot


def test_request_uses_hysteresis():
    plant = _plant()
    room = plant.room("living")
    room.target = 21.0

    plant.set_temperature("living", 20.9)
    assert room.request is True

    plant.set_temperature("living", 21.1)
    assert room.request is True  # still inside the band

    plant.set_temperature("living", 21.3)
    assert room.request is False

    plant.set_temperature("living", 20.7)
    assert room.request is True


def test_switch_calls_drive_actuators_and_feedback():
    plant = _plant()

    plant.handle_switch("switch.boiler", True)
    plant.handle_switch("switch.c1", True)
    plant.handle_switch("switch.g1", True)

    assert plant.boiler.on is True
    assert plant.boiler.feedback is True
    assert plant.circuit("c1").on is True
    assert plant.circuit("c1").feedback is True
    assert plant.gate("g1").open is True

    states = plant.hass_states()
    assert states["switch.boiler"] == "on"
    assert states["switch.c1"] == "on"
    assert states["binary_sensor.living_request"] == "on"
