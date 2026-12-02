"""Coordinator and entity integration tests."""

from __future__ import annotations

import logging
import time

import pytest

pytest.importorskip("homeassistant")
pytest.importorskip("pytest_homeassistant_custom_component")

from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_mock_service,
)

from custom_components.multi2zone_heating.const import DOMAIN
from custom_components.multi2zone_heating.diagnostics import (
    async_get_config_entry_diagnostics,
)
from custom_components.multi2zone_heating.models import (
    InhibitReason,
    ParityReason,
    RequestSourceKind,
)


def _options(
    *,
    external_circuit: bool = False,
    circuit_feedback: str | None = None,
    gate_feedback: str | None = None,
    automation_enabled: bool = True,
    command_timeout: float = 5,
    keep_alive_enabled: bool = False,
) -> dict:
    circuits = [
        {
            "id": "circuit_1",
            "name": "Circuit 1",
            "mode": "managed",
            "switch_entity_id": "switch.circuit_1",
            "overrun_mode": "none",
            "overrun_seconds": 0,
            "external_overrun_timeout": 600,
            "preheat_seconds": 0,
        }
    ]
    if circuit_feedback:
        circuits[0]["feedback_entity_id"] = circuit_feedback
    if external_circuit:
        circuits.append(
            {
                "id": "external_1",
                "name": "External circuit",
                "mode": "external",
                "state_entity_id": "binary_sensor.external_circuit",
                "overrun_mode": "none",
                "overrun_seconds": 0,
                "external_overrun_timeout": 600,
                "preheat_seconds": 0,
            }
        )
    return {
        "boiler": {
            "name": "Boiler",
            "mode": "managed",
            "switch_entity_id": "switch.boiler",
            "min_on_seconds": 0,
            "min_off_seconds": 0,
            "off_delay_seconds": 0,
            "response_timeout_seconds": 0,
        },
        "circuits": circuits,
        "rooms": [
            {
                "id": "living",
                "name": "Living room",
                "circuit_id": "circuit_1",
                "request_entity_id": "climate.living",
                "request_kind": "climate",
                "request_attribute": "",
                "request_threshold": 0,
                "request_invert": False,
                "delivery_timeout": 300,
                "enabled_by_default": True,
                "inhibit_backend": "switch",
                "gates": [
                    {
                        "id": "gate_1",
                        "name": "Gate 1",
                        "switch_entity_id": "switch.gate_1",
                        **(
                            {"feedback_entity_id": gate_feedback}
                            if gate_feedback
                            else {}
                        ),
                        "gate_command_timeout": 5,
                    }
                ],
            }
        ],
        "timings": {
            "demand_debounce": 0,
            "demand_hold": 0,
            "gate_command_timeout": 5,
            "command_timeout": command_timeout,
            "retry_count": 1,
            "recovery_time": 0,
            "reconcile_interval": 30,
        },
        "keep_alive": {
            "keep_alive_enabled": keep_alive_enabled,
            "keep_alive_interval": 60,
            "keep_alive_targets": "circuits",
        },
        "automation_enabled": automation_enabled,
    }


async def _setup_entry(
    hass: HomeAssistant,
    *,
    external_circuit: bool = False,
    **option_overrides,
):
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={"system_name": "Home"},
        options=_options(external_circuit=external_circuit, **option_overrides),
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry, hass.data[DOMAIN][entry.entry_id]


async def test_coordinator_drives_boiler_circuit_and_gate(hass):
    hass.states.async_set(
        "climate.living",
        "heat",
        {"power_percent": 100, "current_temperature": 18, "temperature": 21},
    )
    hass.states.async_set("switch.boiler", "off")
    hass.states.async_set("switch.circuit_1", "off")
    hass.states.async_set("switch.gate_1", "off")

    turn_on = async_mock_service(hass, "switch", "turn_on")
    turn_off = async_mock_service(hass, "switch", "turn_off")

    entry, coordinator = await _setup_entry(hass)

    decision = coordinator.data
    assert decision.rooms["living"].demand is True
    assert decision.circuits["circuit_1"].desired_on is True
    assert decision.boiler.desired_on is True
    assert decision.boiler.demand is True

    assert {call.data["entity_id"] for call in turn_on} == {
        "switch.boiler",
        "switch.circuit_1",
        "switch.gate_1",
    }
    assert turn_off == []

    # Acknowledge the commands; the room must now report heating.
    hass.states.async_set("switch.boiler", "on")
    hass.states.async_set("switch.circuit_1", "on")
    hass.states.async_set("switch.gate_1", "on")
    await coordinator.async_refresh()
    await hass.async_block_till_done()

    decision = coordinator.data
    assert decision.rooms["living"].heating is True
    assert decision.rooms["living"].inhibit is False
    assert len(turn_on) == 3


async def test_coordinator_reports_heat_without_demand(hass):
    hass.states.async_set("climate.living", "heat", {"power_percent": 100})
    hass.states.async_set("switch.boiler", "on")
    hass.states.async_set("switch.circuit_1", "on")
    hass.states.async_set("switch.gate_1", "on")

    entry, coordinator = await _setup_entry(hass)

    # The switch platform is set up during entry setup, so register the mock
    # services afterwards to observe the commands sent by the next refresh.
    async_mock_service(hass, "switch", "turn_on")
    turn_off = async_mock_service(hass, "switch", "turn_off")

    hass.states.async_set("climate.living", "heat", {"power_percent": 0})
    await coordinator.async_refresh()
    await hass.async_block_till_done()

    decision = coordinator.data
    room = decision.rooms["living"]
    assert room.demand is False
    assert room.inhibit is False
    assert room.parity_reason is ParityReason.HEAT_WITHOUT_DEMAND
    assert {call.data["entity_id"] for call in turn_off} == {
        "switch.boiler",
        "switch.circuit_1",
        "switch.gate_1",
    }


async def test_coordinator_inhibits_on_circuit_fault(hass):
    hass.states.async_set("climate.living", "heat", {"power_percent": 100})
    hass.states.async_set("switch.boiler", "on")
    hass.states.async_set("switch.circuit_1", "unavailable")
    hass.states.async_set("switch.gate_1", "on")

    async_mock_service(hass, "switch", "turn_on")
    async_mock_service(hass, "switch", "turn_off")

    entry, coordinator = await _setup_entry(hass)
    await coordinator.async_refresh()

    room = coordinator.data.rooms["living"]
    assert room.demand is False
    assert room.inhibit is True
    assert room.inhibit_reason is InhibitReason.CIRCUIT_FAULT
    assert coordinator.data.boiler.demand is False


async def test_external_circuit_is_display_only_in_coordinator(hass):
    hass.states.async_set("switch.boiler", "off")
    hass.states.async_set("switch.circuit_1", "off")
    hass.states.async_set("switch.gate_1", "off")
    hass.states.async_set("binary_sensor.external_circuit", "on")

    async_mock_service(hass, "switch", "turn_on")
    async_mock_service(hass, "switch", "turn_off")

    entry, coordinator = await _setup_entry(hass, external_circuit=True)

    external = coordinator.data.external_circuits["external_1"]
    assert external.on is True
    assert external.state.value == "external"
    assert coordinator.data.boiler.demand is False


async def test_websocket_system_payload(hass, hass_ws_client):
    hass.states.async_set("climate.living", "heat", {"power_percent": 100})
    hass.states.async_set("switch.boiler", "on")
    hass.states.async_set("switch.circuit_1", "on")
    hass.states.async_set("switch.gate_1", "on")

    async_mock_service(hass, "switch", "turn_on")
    async_mock_service(hass, "switch", "turn_off")

    entry, coordinator = await _setup_entry(hass)

    client = await hass_ws_client(hass)
    await client.send_json(
        {
            "id": 1,
            "type": "multi2zone_heating/system",
            "entry_id": entry.entry_id,
        }
    )
    response = await client.receive_json()

    assert response["success"] is True
    result = response["result"]
    assert result["entry_id"] == entry.entry_id
    assert result["name"] == "Home"
    assert result["rooms"][0]["id"] == "living"
    assert result["rooms"][0]["demand"] is True
    assert result["circuits"][0]["id"] == "circuit_1"
    assert result["entities"]["state"]
    assert result["rooms"][0]["entities"]["demand"] == (
        "binary_sensor.living_room_demand"
    )
    # The card links a room, a circuit and the system to their device pages,
    # and reads the room's temperature from the thermostat it asks through.
    assert result["device_id"]
    assert result["rooms"][0]["device_id"]
    assert result["circuits"][0]["device_id"]
    assert result["rooms"][0]["device_id"] != result["device_id"]
    assert result["circuits"][0]["device_id"] != result["device_id"]
    assert result["rooms"][0]["request_entity_id"] == "climate.living"
    assert result["rooms"][0]["request_kind"] == "climate"
    # The room's switch is not part of the payload: for a room with a
    # thermostat it is an actuator, and showing it next to the request invited
    # exactly the confusion it has no answer to.
    assert "heat_request" not in result["rooms"][0]["entities"]


async def test_entities_and_diagnostics(hass):
    hass.states.async_set("climate.living", "heat", {"power_percent": 100})
    hass.states.async_set("switch.boiler", "on")
    hass.states.async_set("switch.circuit_1", "on")
    hass.states.async_set("switch.gate_1", "on")

    entry, coordinator = await _setup_entry(hass)
    await hass.async_block_till_done()

    assert hass.states.get("switch.living_room_heating_enabled").state == "on"
    assert hass.states.get("switch.living_room_inhibition").state == "off"
    assert hass.states.get("binary_sensor.living_room_demand").state == "on"
    assert hass.states.get("binary_sensor.living_room_heating_active").state == "on"
    assert hass.states.get("binary_sensor.circuit_1_healthy").state == "on"
    assert hass.states.get("sensor.home_state").state == "heating"
    assert hass.states.get("sensor.circuit_1_state").state == "heating"

    diagnostics = await async_get_config_entry_diagnostics(hass, entry)
    assert diagnostics["config"]["name"] == "Home"
    assert diagnostics["decision"]["rooms"]["living"]["demand"] is True
    assert diagnostics["decision"]["boiler"]["demand"] is True


async def test_automation_disabled_turns_outputs_off(hass):
    hass.states.async_set("climate.living", "heat", {"power_percent": 100})
    hass.states.async_set("switch.boiler", "on")
    hass.states.async_set("switch.circuit_1", "on")
    hass.states.async_set("switch.gate_1", "on")

    turn_off = async_mock_service(hass, "switch", "turn_off")
    async_mock_service(hass, "switch", "turn_on")

    entry, coordinator = await _setup_entry(hass, automation_enabled=False)

    assert coordinator.data.state.value == "disabled"
    room = coordinator.data.rooms["living"]
    assert room.demand is False
    assert room.inhibit is True
    assert room.inhibit_reason is InhibitReason.DISABLED
    assert coordinator.data.circuits["circuit_1"].desired_on is False
    assert coordinator.data.boiler.desired_on is False
    assert {call.data["entity_id"] for call in turn_off} == {
        "switch.boiler",
        "switch.circuit_1",
        "switch.gate_1",
    }


async def test_set_manual_inhibit_service(hass):
    hass.states.async_set("climate.living", "heat", {"power_percent": 100})
    hass.states.async_set("switch.boiler", "on")
    hass.states.async_set("switch.circuit_1", "on")
    hass.states.async_set("switch.gate_1", "on")

    entry, coordinator = await _setup_entry(hass)

    turn_off = async_mock_service(hass, "switch", "turn_off")
    async_mock_service(hass, "switch", "turn_on")

    await hass.services.async_call(
        DOMAIN,
        "set_manual_inhibit",
        {"entry_id": entry.entry_id, "room_id": "living", "inhibit": True},
        blocking=True,
    )
    await hass.async_block_till_done()
    await coordinator.async_refresh()

    room = coordinator.data.rooms["living"]
    assert room.demand is False
    assert room.inhibit is True
    assert room.inhibit_reason is InhibitReason.MANUAL
    assert {call.data["entity_id"] for call in turn_off} == {
        "switch.boiler",
        "switch.circuit_1",
        "switch.gate_1",
    }


async def test_reset_health_service_clears_gate_fault(hass):
    hass.states.async_set("climate.living", "heat", {"power_percent": 100})
    hass.states.async_set("switch.boiler", "on")
    hass.states.async_set("switch.circuit_1", "on")
    hass.states.async_set("switch.gate_1", "off")

    entry, coordinator = await _setup_entry(hass)

    # Pretend the gate command has been outstanding longer than its timeout.
    coordinator._commands["switch.gate_1"].sent_at -= 10
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert coordinator.data.rooms["living"].gate_fault is True

    turn_on = async_mock_service(hass, "switch", "turn_on")

    await hass.services.async_call(
        DOMAIN,
        "reset_health",
        {"entry_id": entry.entry_id, "room_id": "living"},
        blocking=True,
    )
    await hass.async_block_till_done()

    assert coordinator.data.rooms["living"].gate_fault is False
    assert "switch.gate_1" in {call.data["entity_id"] for call in turn_on}


async def test_keep_alive_resends_on_and_never_touches_external(hass):
    hass.states.async_set("climate.living", "heat", {"power_percent": 100})
    hass.states.async_set("switch.boiler", "on")
    hass.states.async_set("switch.circuit_1", "on")
    hass.states.async_set("switch.gate_1", "on")
    hass.states.async_set("binary_sensor.external_circuit", "on")

    entry, coordinator = await _setup_entry(
        hass, external_circuit=True, keep_alive_enabled=True
    )

    turn_on = async_mock_service(hass, "switch", "turn_on")
    turn_off = async_mock_service(hass, "switch", "turn_off")

    await coordinator._async_keep_alive(None)

    assert {call.data["entity_id"] for call in turn_on} == {"switch.circuit_1"}
    assert turn_off == []


async def test_circuit_feedback_mismatch_inhibits_room(hass):
    hass.states.async_set("climate.living", "heat", {"power_percent": 100})
    hass.states.async_set("switch.boiler", "on")
    hass.states.async_set("switch.circuit_1", "on")
    hass.states.async_set("switch.gate_1", "on")
    hass.states.async_set("binary_sensor.circuit_flow", "off")

    entry, coordinator = await _setup_entry(
        hass, circuit_feedback="binary_sensor.circuit_flow", command_timeout=0
    )

    await coordinator.async_refresh()
    await hass.async_block_till_done()

    circuit = coordinator.data.circuits["circuit_1"]
    assert circuit.health_ok is False
    assert circuit.health_reason == "feedback_mismatch"
    room = coordinator.data.rooms["living"]
    assert room.demand is False
    assert room.inhibit is True
    assert room.inhibit_reason is InhibitReason.CIRCUIT_FAULT


async def test_gate_feedback_mismatch_fails_open_and_reports(hass):
    hass.states.async_set("climate.living", "heat", {"power_percent": 100})
    hass.states.async_set("switch.boiler", "on")
    hass.states.async_set("switch.circuit_1", "on")
    hass.states.async_set("switch.gate_1", "off")
    hass.states.async_set("binary_sensor.gate_feedback", "off")

    entry, coordinator = await _setup_entry(
        hass, gate_feedback="binary_sensor.gate_feedback"
    )

    # The switch acknowledges the command, but the feedback contact does not.
    hass.states.async_set("switch.gate_1", "on")
    coordinator._last_gate_command["switch.gate_1"] = (
        True,
        time.monotonic() - 10,
    )
    await coordinator.async_refresh()
    await hass.async_block_till_done()

    room = coordinator.data.rooms["living"]
    assert room.gate_fault is True
    assert room.parity_reason is ParityReason.GATE_FAULT
    assert room.inhibit is False


async def test_room_without_request_entity_uses_heat_request_switch(hass):
    options = _options()
    options["rooms"][0].pop("request_entity_id")

    hass.states.async_set("switch.boiler", "off")
    hass.states.async_set("switch.circuit_1", "off")
    hass.states.async_set("switch.gate_1", "off")

    entry = MockConfigEntry(
        domain=DOMAIN, data={"system_name": "Home"}, options=options
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    coordinator = hass.data[DOMAIN][entry.entry_id]

    room = coordinator.config.rooms_by_id["living"]
    assert room.request_entity_id is None
    assert room.request_kind is RequestSourceKind.SWITCH

    entity = hass.data["entity_components"]["switch"].get_entity(
        "switch.living_room_heat_request"
    )
    assert entity is not None
    assert entity.state == "off"
    assert coordinator.data.rooms["living"].demand is False

    turn_on = async_mock_service(hass, "switch", "turn_on")
    await entity.async_turn_on()
    await coordinator.async_refresh()
    await hass.async_block_till_done()

    assert entity.state == "on"
    assert coordinator.data.rooms["living"].demand is True
    assert coordinator.data.boiler.desired_on is True
    assert {"switch.boiler", "switch.circuit_1"} <= {
        call.data["entity_id"] for call in turn_on
    }

    await entity.async_turn_off()
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert entity.state == "off"
    assert coordinator.data.rooms["living"].demand is False


async def test_circuit_run_on_is_not_a_fault_with_external_overrun(hass):
    """A pump that runs on after the command is off belongs to the controller."""

    options = _options(circuit_feedback="binary_sensor.circuit_flow")
    options["circuits"][0]["overrun_mode"] = "external"
    options["circuits"][0]["external_overrun_timeout"] = 600

    hass.states.async_set("switch.boiler", "on")
    hass.states.async_set("switch.circuit_1", "off")
    hass.states.async_set("switch.gate_1", "on")
    hass.states.async_set("binary_sensor.circuit_flow", "on")

    entry = MockConfigEntry(
        domain=DOMAIN, data={"system_name": "Home"}, options=options
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    coordinator = hass.data[DOMAIN][entry.entry_id]

    await coordinator.async_refresh()
    await hass.async_block_till_done()

    assert coordinator.data.circuits["circuit_1"].health_ok is True


async def test_unknown_plant_state_is_never_commanded(hass):
    """An unknown or unavailable state must not be answered with a command.

    This is the restart race: an entity that is available but still `unknown`
    would otherwise be treated as a mismatch and switched off.
    """

    hass.states.async_set("climate.living", "heat", {"power_percent": 100})
    hass.states.async_set("switch.boiler", "unknown")
    hass.states.async_set("switch.circuit_1", "unknown")
    hass.states.async_set("switch.gate_1", "unknown")

    turn_on = async_mock_service(hass, "switch", "turn_on")
    turn_off = async_mock_service(hass, "switch", "turn_off")

    entry, coordinator = await _setup_entry(hass)
    await coordinator.async_refresh()
    await hass.async_block_till_done()

    # The engine still decides (here: no delivery, so nothing desired); the
    # coordinator simply refuses to act on a plant state it cannot read.
    assert coordinator.data.state.value == "fault"
    assert turn_on == []
    assert turn_off == []


async def test_unavailable_entity_is_not_commanded(hass):
    """Same guard for an entity that is explicitly unavailable."""

    hass.states.async_set("climate.living", "heat", {"power_percent": 0})
    hass.states.async_set("switch.boiler", "on")
    hass.states.async_set("switch.circuit_1", "unavailable")
    hass.states.async_set("switch.gate_1", "on")

    turn_on = async_mock_service(hass, "switch", "turn_on")
    turn_off = async_mock_service(hass, "switch", "turn_off")

    entry, coordinator = await _setup_entry(hass)
    await coordinator.async_refresh()
    await hass.async_block_till_done()

    assert "switch.circuit_1" not in {
        call.data["entity_id"] for call in turn_on + turn_off
    }


async def test_system_switches_report_on_and_off(hass):
    """The master and keep-alive switches must not render as `unknown`."""

    hass.states.async_set("climate.living", "heat", {"power_percent": 0})
    hass.states.async_set("switch.boiler", "off")
    hass.states.async_set("switch.circuit_1", "off")
    hass.states.async_set("switch.gate_1", "off")

    entry, coordinator = await _setup_entry(hass)
    coordinator.set_keep_alive_enabled(True)
    coordinator.async_update_listeners()
    await hass.async_block_till_done()

    states = {
        state.entity_id: state.state for state in hass.states.async_all("switch")
    }
    automation = [eid for eid in states if eid.endswith("_automation")]
    keep_alive = [eid for eid in states if eid.endswith("_keep_alive")]
    assert len(automation) == 1 and len(keep_alive) == 1
    assert states[automation[0]] == "on"
    assert states[keep_alive[0]] == "on"

    await hass.services.async_call(
        "switch", "turn_off", {"entity_id": automation[0]}, blocking=True
    )
    await hass.async_block_till_done()

    assert coordinator.config.automation_enabled is False
    assert hass.states.get(automation[0]).state == "off"


async def test_absent_optional_helper_is_ignored_with_a_warning(hass, caplog):
    """An optional contact that was never created must not stop the heating.

    This is the trap: `ready` is optional in the form, so pointing it at a
    template that does not exist yet has to be a warning, not a shutdown.
    """

    import logging

    options = _options()
    options["boiler"]["mode"] = "external"
    options["boiler"]["feedback_entity_id"] = "binary_sensor.heater"
    options["boiler"]["ready_entity_id"] = "binary_sensor.heating_ready"

    hass.states.async_set("binary_sensor.heater", "on")
    hass.states.async_set("climate.living", "heat", {"power_percent": 100})
    hass.states.async_set("switch.boiler", "on")
    hass.states.async_set("switch.circuit_1", "on")
    hass.states.async_set("switch.gate_1", "on")

    entry = MockConfigEntry(
        domain=DOMAIN, data={"system_name": "Home"}, options=options
    )
    entry.add_to_hass(hass)
    with caplog.at_level(logging.WARNING):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    coordinator = hass.data[DOMAIN][entry.entry_id]

    boiler = coordinator.data.boiler
    assert boiler.inhibited is False
    assert boiler.health_ok is True
    assert coordinator.data.rooms["living"].inhibit_reason is InhibitReason.NONE
    assert any(
        "binary_sensor.heating_ready" in record.getMessage()
        and "does not exist" in record.getMessage()
        for record in caplog.records
        if record.levelno >= logging.WARNING
    )


async def test_external_boiler_needs_only_feedback(hass):
    """External mode: no switch, no fault, no ready. Feedback alone is enough."""

    options = _options()
    options["boiler"]["mode"] = "external"
    options["boiler"].pop("switch_entity_id")
    options["boiler"]["feedback_entity_id"] = "binary_sensor.heater"

    hass.states.async_set("binary_sensor.heater", "on")
    hass.states.async_set("climate.living", "heat", {"power_percent": 100})
    hass.states.async_set("switch.circuit_1", "on")
    hass.states.async_set("switch.gate_1", "on")

    entry = MockConfigEntry(
        domain=DOMAIN, data={"system_name": "Home"}, options=options
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    coordinator = hass.data[DOMAIN][entry.entry_id]

    boiler = coordinator.data.boiler
    assert boiler.active is True
    assert boiler.inhibited is False
    assert coordinator.data.rooms["living"].inhibit_reason is InhibitReason.NONE


async def test_unknown_feedback_poisons_the_boiler_and_says_so(hass, caplog):
    """A reading of `unknown` is not `off`: it makes the device unavailable."""

    import logging

    options = _options()
    options["boiler"]["mode"] = "external"
    options["boiler"].pop("switch_entity_id")
    options["boiler"]["feedback_entity_id"] = "binary_sensor.heater"

    hass.states.async_set("binary_sensor.heater", "unknown")
    hass.states.async_set("climate.living", "heat", {"power_percent": 100})
    hass.states.async_set("switch.circuit_1", "on")
    hass.states.async_set("switch.gate_1", "on")

    entry = MockConfigEntry(
        domain=DOMAIN, data={"system_name": "Home"}, options=options
    )
    entry.add_to_hass(hass)
    with caplog.at_level(logging.WARNING):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    coordinator = hass.data[DOMAIN][entry.entry_id]

    boiler = coordinator.data.boiler
    assert boiler.inhibited is True
    assert "binary_sensor.heater" in (boiler.health_reason or "")
    assert coordinator.data.rooms["living"].inhibit_reason is InhibitReason.BOILER_FAULT
    assert any(
        "binary_sensor.heater" in record.getMessage()
        for record in caplog.records
        if record.levelno >= logging.WARNING
    )


async def test_room_switch_role_follows_the_request_source(hass):
    """With a thermostat the room's switch is an actuator, not a request."""

    hass.states.async_set(
        "climate.living",
        "heat",
        {"power_percent": 0, "current_temperature": 21, "temperature": 19},
    )
    hass.states.async_set("switch.boiler", "off")
    hass.states.async_set("switch.circuit_1", "off")
    hass.states.async_set("switch.gate_1", "off")

    entry, coordinator = await _setup_entry(hass)
    await hass.async_block_till_done()

    # The name follows the role, and so does the entity id of a fresh install.
    entity = hass.data["entity_components"]["switch"].get_entity(
        "switch.living_room_virtual_heater"
    )
    assert entity.name == "Virtual heater"
    assert entity.extra_state_attributes["role"] == "actuator"
    assert entity.extra_state_attributes["read_as_request"] is False
    assert entity.extra_state_attributes["request_source"] == "climate.living"

    # Cycling the actuator must not turn into a demand: the thermostat says no.
    await entity.async_turn_on()
    await coordinator.async_refresh()
    await hass.async_block_till_done()

    assert entity.state == "on"
    assert coordinator.data.rooms["living"].demand is False
    assert coordinator.data.boiler.desired_on is False


async def test_room_switch_is_the_request_without_a_thermostat(hass):
    """Without a thermostat the room's switch is read, and named for it."""

    options = _options()
    options["rooms"][0]["request_source"] = "switch"
    options["rooms"][0]["request_entity_id"] = ""

    hass.states.async_set("switch.boiler", "off")
    hass.states.async_set("switch.circuit_1", "off")
    hass.states.async_set("switch.gate_1", "off")

    entry = MockConfigEntry(
        domain=DOMAIN, data={"system_name": "Home"}, options=options
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    coordinator = hass.data[DOMAIN][entry.entry_id]

    entity = hass.data["entity_components"]["switch"].get_entity(
        "switch.living_room_heat_request"
    )
    assert entity.name == "Heat request"
    assert entity.extra_state_attributes["role"] == "request source"
    assert entity.extra_state_attributes["read_as_request"] is True

    await entity.async_turn_on()
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert coordinator.data.rooms["living"].demand is True


async def test_long_hold_on_a_switch_fed_room_warns(hass, caplog):
    """A hold wider than a thermostat's cycle changes what the plant delivers."""

    options = _options()
    options["rooms"][0].pop("request_entity_id")
    options["timings"]["demand_hold"] = 120
    options["timings"]["demand_debounce"] = 30

    hass.states.async_set("switch.boiler", "off")
    hass.states.async_set("switch.circuit_1", "off")
    hass.states.async_set("switch.gate_1", "off")

    entry = MockConfigEntry(
        domain=DOMAIN, data={"system_name": "Home"}, options=options
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    warnings = [
        record.getMessage()
        for record in caplog.records
        if record.levelno >= logging.WARNING
    ]
    assert any("duty cycle" in message for message in warnings)


async def test_long_hold_on_a_thermostat_fed_room_is_silent(hass, caplog):
    """A level from a thermostat does not drop between cycles, so nothing to warn."""

    options = _options()
    options["timings"]["demand_hold"] = 120

    hass.states.async_set(
        "climate.living",
        "heat",
        {"power_percent": 32, "current_temperature": 19, "temperature": 21},
    )
    hass.states.async_set("switch.boiler", "on")
    hass.states.async_set("switch.circuit_1", "on")
    hass.states.async_set("switch.gate_1", "on")

    entry = MockConfigEntry(
        domain=DOMAIN, data={"system_name": "Home"}, options=options
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    warnings = [
        record.getMessage()
        for record in caplog.records
        if record.levelno >= logging.WARNING
    ]
    assert not any("duty cycle" in message for message in warnings)


def test_demand_filter_defaults_stay_short():
    """The defaults must not be able to distort a five-minute cycle."""

    from custom_components.multi2zone_heating.models import Timings

    timings = Timings()
    assert timings.demand_debounce == 5.0
    assert timings.demand_hold == 30.0


async def test_automation_switch_survives_a_restart(hass):
    """The master switch is the user's, so a restart must not turn it back on."""

    hass.states.async_set(
        "climate.living",
        "heat",
        {"power_percent": 100, "current_temperature": 18, "temperature": 21},
    )
    hass.states.async_set("switch.boiler", "on")
    hass.states.async_set("switch.circuit_1", "on")
    hass.states.async_set("switch.gate_1", "on")

    entry, coordinator = await _setup_entry(hass)
    await hass.async_block_till_done()
    assert coordinator.config.automation_enabled is True

    switch = hass.data["entity_components"]["switch"].get_entity(
        "switch.home_automation"
    )
    await switch.async_turn_off()
    await hass.async_block_till_done()
    assert coordinator.config.automation_enabled is False

    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()

    reloaded = hass.data[DOMAIN][entry.entry_id]
    assert reloaded.config.automation_enabled is False
    assert hass.states.get("switch.home_automation").state == "off"
    # the first evaluation after the restart must already know it is off
    assert reloaded.data.rooms["living"].demand is False
    assert reloaded.data.boiler.desired_on is False
