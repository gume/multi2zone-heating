"""A deterministic in-process plant used before the real simulator is available.

The base simulator is a separate project.  This module implements the same
observable contract for local tests: it owns room temperatures, actuator states
and feedback contacts, and it exposes them as Home Assistant entity states.

It is intentionally small and dependency free so the closed-loop tests can run
with the pure engine and with the Home Assistant test plugin.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class FakeGate:
    """A heat gate between a circuit and a room."""

    id: str
    open: bool = False
    feedback: bool = False


@dataclass
class FakeCircuit:
    """A managed circuit with a switch and an optional flow contact."""

    id: str
    on: bool = False
    feedback: bool = False


@dataclass
class FakeBoiler:
    """A managed boiler with a switch and a flow contact."""

    on: bool = False
    feedback: bool = False


@dataclass
class FakeRoom:
    """A room with a simple first-order thermal model."""

    id: str
    circuit_id: str
    gate_ids: list[str] = field(default_factory=list)
    temperature: float = 18.0
    target: float = 21.0
    request: bool = True

    @property
    def request_entity_id(self) -> str:
        return f"binary_sensor.{self.id}_request"


class FakePlant:
    """A small plant that can be stepped deterministically.

    Temperatures move towards the room target while heat is delivered and
    towards the outdoor temperature otherwise.  The request has a small
    hysteresis so it does not chatter around the target.
    """

    HEAT_RATE = 0.001  # degrees per second while heating
    LOSS_RATE = 0.0001  # fraction of the indoor/outdoor gap per second

    def __init__(
        self,
        *,
        rooms: list[FakeRoom],
        circuits: list[FakeCircuit],
        boiler: FakeBoiler | None = None,
        gates: list[FakeGate] | None = None,
        outdoor: float = 5.0,
    ) -> None:
        self.rooms = {room.id: room for room in rooms}
        self.circuits = {circuit.id: circuit for circuit in circuits}
        self.boiler = boiler or FakeBoiler()
        self.gates = {gate.id: gate for gate in (gates or [])}
        self.outdoor = outdoor

    # ------------------------------------------------------------------
    # Topology helpers
    # ------------------------------------------------------------------
    def gate(self, gate_id: str) -> FakeGate:
        return self.gates[gate_id]

    def circuit(self, circuit_id: str) -> FakeCircuit:
        return self.circuits[circuit_id]

    def room(self, room_id: str) -> FakeRoom:
        return self.rooms[room_id]

    def heating(self, room: FakeRoom) -> bool:
        """Whether the room currently receives heat."""

        circuit = self.circuits.get(room.circuit_id)
        if circuit is None or not circuit.on or not self.boiler.on:
            return False
        return all(self.gates[gate_id].open for gate_id in room.gate_ids)

    # ------------------------------------------------------------------
    # Simulation
    # ------------------------------------------------------------------
    def advance(self, seconds: float, *, step: float = 1.0) -> None:
        """Advance the plant by ``seconds`` in deterministic steps."""

        remaining = float(seconds)
        while remaining > 0:
            dt = min(step, remaining)
            for room in self.rooms.values():
                if self.heating(room):
                    room.temperature += self.HEAT_RATE * dt
                else:
                    room.temperature += (
                        self.outdoor - room.temperature
                    ) * self.LOSS_RATE * dt
                self._update_request(room)
            remaining -= dt

    def _update_request(self, room: FakeRoom) -> None:
        if room.temperature <= room.target - 0.2:
            room.request = True
        elif room.temperature >= room.target + 0.2:
            room.request = False

    def set_target(self, room_id: str, target: float) -> None:
        room = self.rooms[room_id]
        room.target = target
        self._update_request(room)

    def set_temperature(self, room_id: str, temperature: float) -> None:
        room = self.rooms[room_id]
        room.temperature = temperature
        self._update_request(room)

    def set_outdoor(self, temperature: float) -> None:
        self.outdoor = temperature

    # ------------------------------------------------------------------
    # Actuators and feedback
    # ------------------------------------------------------------------
    def handle_switch(self, entity_id: str, on: bool) -> None:
        """Apply a switch service call to the plant."""

        if entity_id == "switch.boiler":
            self.boiler.on = on
            self.boiler.feedback = on
            return
        circuit = self.circuits.get(entity_id.removeprefix("switch."))
        if circuit is not None:
            circuit.on = on
            circuit.feedback = on
            return
        gate = self.gates.get(entity_id.removeprefix("switch."))
        if gate is not None:
            gate.open = on
            gate.feedback = on

    def handle_valve(self, entity_id: str, opened: bool) -> None:
        if entity_id in self.gates:
            gate = self.gates[entity_id.removeprefix("valve.")]
            gate.open = opened
            gate.feedback = opened

    # ------------------------------------------------------------------
    # Home Assistant view
    # ------------------------------------------------------------------
    def hass_states(self) -> dict[str, str]:
        """Return the entity states this plant wants Home Assistant to show."""

        states: dict[str, str] = {
            "switch.boiler": "on" if self.boiler.on else "off",
            "binary_sensor.boiler_flow": "on" if self.boiler.feedback else "off",
            "sensor.outdoor_temperature": str(self.outdoor),
        }
        for circuit in self.circuits.values():
            states[f"switch.{circuit.id}"] = "on" if circuit.on else "off"
            states[f"binary_sensor.{circuit.id}_flow"] = (
                "on" if circuit.feedback else "off"
            )
        for gate in self.gates.values():
            states[f"switch.{gate.id}"] = "on" if gate.open else "off"
        for room in self.rooms.values():
            states[room.request_entity_id] = "on" if room.request else "off"
            states[f"sensor.{room.id}_temperature"] = str(room.temperature)
        return states

    def sync(self, hass) -> None:
        """Write the plant state to Home Assistant."""

        for entity_id, state in self.hass_states().items():
            hass.states.async_set(entity_id, state)
