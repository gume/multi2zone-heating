"""Websocket API used by the Lovelace card."""

from __future__ import annotations

import voluptuous as vol
from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er

from .const import DOMAIN
from .diagnostics import serialize

WS_GET_SYSTEM = f"{DOMAIN}/system"
WS_LIST_SYSTEMS = f"{DOMAIN}/systems"


def _entity_id(registry, platform: str, unique_id: str) -> str | None:
    return registry.async_get_entity_id(platform, DOMAIN, unique_id)


def _system_payload(hass: HomeAssistant, entry_id: str, coordinator) -> dict:
    registry = er.async_get(hass)
    decision = coordinator.data
    config = coordinator.config

    def eid(platform: str, unique_id: str) -> str | None:
        return _entity_id(registry, platform, unique_id)

    def device_of(platform: str, unique_id: str) -> str | None:
        """The device an entity belongs to, so the card can link to it."""

        entity_id = eid(platform, unique_id)
        entry = registry.async_get(entity_id) if entity_id else None
        return entry.device_id if entry is not None else None

    def state_of(entity_id: str | None) -> str | None:
        if not entity_id:
            return None
        state = hass.states.get(entity_id)
        return state.state if state is not None else None

    rooms = []
    for room in config.rooms:
        room_decision = decision.rooms.get(room.id) if decision else None
        prefix = f"{entry_id}_room_{room.id}"
        rooms.append(
            {
                "id": room.id,
                "name": room.name,
                "circuit_id": room.circuit_id,
                "device_id": device_of("sensor", f"{prefix}_state"),
                # The room's thermostat is also its thermometer, and it is the
                # only temperature source the integration itself knows about.
                "request_entity_id": room.request_entity_id,
                "request_kind": room.request_kind.value,
                "enabled": coordinator.room_enabled.get(room.id, False),
                "state": room_decision.state.value if room_decision else None,
                "request": room_decision.request if room_decision else None,
                "demand": room_decision.demand if room_decision else None,
                "heating": room_decision.heating if room_decision else None,
                "inhibit": room_decision.inhibit if room_decision else None,
                "inhibit_reason": (
                    room_decision.inhibit_reason.value if room_decision else None
                ),
                "parity": room_decision.parity if room_decision else None,
                "parity_reason": (
                    room_decision.parity_reason.value if room_decision else None
                ),
                "gate_open": (
                    room_decision.gate_open_effective if room_decision else None
                ),
                "gate_fault": room_decision.gate_fault if room_decision else None,
                "gates": [
                    {
                        "id": gate.id,
                        "name": gate.name,
                        "entity_id": gate.entity_id,
                        "on": state_of(gate.entity_id) in ("on", "open"),
                    }
                    for gate in room.gates
                ],
                "entities": {
                    "heating": eid("switch", f"{prefix}_heating"),
                    "inhibition": eid("switch", f"{prefix}_inhibition"),
                    "demand": eid("binary_sensor", f"{prefix}_demand"),
                    "heating_active": eid(
                        "binary_sensor", f"{prefix}_heating_active"
                    ),
                    "heat_without_demand": eid(
                        "binary_sensor", f"{prefix}_heat_without_demand"
                    ),
                    "gate_open": eid("binary_sensor", f"{prefix}_gate_open"),
                    "gate_fault": eid("binary_sensor", f"{prefix}_gate_fault"),
                    "state": eid("sensor", f"{prefix}_state"),
                    "reason": eid("sensor", f"{prefix}_reason"),
                },
            }
        )

    circuits = []
    for circuit in config.managed_circuits:
        circuit_decision = decision.circuits.get(circuit.id) if decision else None
        prefix = f"{entry_id}_circuit_{circuit.id}"
        circuits.append(
            {
                "id": circuit.id,
                "name": circuit.name,
                "mode": circuit.mode.value,
                "device_id": device_of("sensor", f"{prefix}_state"),
                "switch_entity_id": circuit.switch_entity_id,
                "demand": circuit_decision.demand if circuit_decision else None,
                "desired_on": circuit_decision.desired_on if circuit_decision else None,
                "active": circuit_decision.active if circuit_decision else None,
                "overrun": circuit_decision.overrun if circuit_decision else None,
                "external_overrun": (
                    circuit_decision.external_overrun if circuit_decision else None
                ),
                "state": circuit_decision.state.value if circuit_decision else None,
                "healthy": circuit_decision.health_ok if circuit_decision else None,
                "parity": (
                    circuit_decision.parity.value if circuit_decision else None
                ),
                "entities": {
                    "demand": eid("binary_sensor", f"{prefix}_demand"),
                    "active": eid("binary_sensor", f"{prefix}_active"),
                    "healthy": eid("binary_sensor", f"{prefix}_healthy"),
                    "state": eid("sensor", f"{prefix}_state"),
                },
            }
        )

    external_circuits = []
    for circuit in config.external_circuits:
        circuit_decision = (
            decision.external_circuits.get(circuit.id) if decision else None
        )
        prefix = f"{entry_id}_external_{circuit.id}"
        external_circuits.append(
            {
                "id": circuit.id,
                "name": circuit.name,
                "device_id": device_of("sensor", f"{prefix}_state"),
                "on": circuit_decision.on if circuit_decision else None,
                "available": circuit_decision.available if circuit_decision else None,
                "state": circuit_decision.state.value if circuit_decision else None,
                "entities": {
                    "active": eid("binary_sensor", f"{prefix}_active"),
                    "state": eid("sensor", f"{prefix}_state"),
                },
            }
        )

    system_entities = {
        "automation": eid("switch", f"{entry_id}_automation"),
        "keep_alive": eid("switch", f"{entry_id}_keep_alive"),
        "keep_alive_interval": eid("number", f"{entry_id}_keep_alive_interval"),
        "boiler_inhibited": eid("binary_sensor", f"{entry_id}_boiler_inhibited"),
        "unexpected_boiler": eid("binary_sensor", f"{entry_id}_unexpected_boiler"),
        "parity": eid("binary_sensor", f"{entry_id}_parity"),
        "state": eid("sensor", f"{entry_id}_state"),
        "boiler_state": eid("sensor", f"{entry_id}_boiler_state"),
        "boiler_inhibit_reason": eid(
            "sensor", f"{entry_id}_boiler_inhibit_reason"
        ),
        "parity_reasons": eid("sensor", f"{entry_id}_parity_reasons"),
        "external_circuits": eid("sensor", f"{entry_id}_external_circuits"),
    }

    return {
        "entry_id": entry_id,
        "name": config.name,
        "device_id": device_of("sensor", f"{entry_id}_state"),
        "system_state": decision.state.value if decision else None,
        "boiler": serialize(decision.boiler) if decision else None,
        "parity_reasons": (
            [reason.value for reason in decision.parity_reasons] if decision else []
        ),
        "rooms": rooms,
        "circuits": circuits,
        "external_circuits": external_circuits,
        "entities": system_entities,
        "keep_alive": {
            "enabled": coordinator.options.keep_alive_enabled,
            "interval": coordinator.options.keep_alive_interval,
            "targets": coordinator.options.keep_alive_targets,
        },
    }


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_GET_SYSTEM,
        vol.Optional("entry_id"): str,
    }
)
@websocket_api.async_response
async def websocket_get_system(hass: HomeAssistant, connection, msg) -> None:
    coordinators = hass.data.get(DOMAIN, {})
    entry_id = msg.get("entry_id")
    if entry_id is None:
        if not coordinators:
            connection.send_error(msg["id"], "not_found", "No system configured")
            return
        entry_id = next(iter(coordinators))
    coordinator = coordinators.get(entry_id)
    if coordinator is None:
        connection.send_error(msg["id"], "not_found", "Unknown system")
        return
    connection.send_result(msg["id"], _system_payload(hass, entry_id, coordinator))


@websocket_api.websocket_command({vol.Required("type"): WS_LIST_SYSTEMS})
@callback
def websocket_list_systems(hass: HomeAssistant, connection, msg) -> None:
    coordinators = hass.data.get(DOMAIN, {})
    connection.send_result(
        msg["id"],
        [
            {
                "entry_id": entry_id,
                "name": coordinator.config.name,
                "state": (
                    coordinator.data.state.value if coordinator.data else None
                ),
            }
            for entry_id, coordinator in coordinators.items()
        ],
    )


def async_register_websocket_api(hass: HomeAssistant) -> None:
    if hass.data.get(f"{DOMAIN}_ws_registered"):
        return
    websocket_api.async_register_command(hass, websocket_get_system)
    websocket_api.async_register_command(hass, websocket_list_systems)
    hass.data[f"{DOMAIN}_ws_registered"] = True
