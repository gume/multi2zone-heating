"""Closed-loop test: fake plant <-> Home Assistant <-> coordinator."""

from __future__ import annotations

import pytest

pytest.importorskip("homeassistant")
pytest.importorskip("pytest_homeassistant_custom_component")

from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.multi2zone_heating.const import DOMAIN
from custom_components.multi2zone_heating.models import InhibitReason
from test_environment.fake_plant import (
    FakeBoiler,
    FakeCircuit,
    FakeGate,
    FakePlant,
    FakeRoom,
)


def _options() -> dict:
    return {
        "boiler": {
            "name": "Boiler",
            "mode": "managed",
            "switch_entity_id": "switch.boiler",
            "feedback_entity_id": "binary_sensor.boiler_flow",
            "min_on_seconds": 0,
            "min_off_seconds": 0,
            "off_delay_seconds": 0,
            "response_timeout_seconds": 0,
        },
        "circuits": [
            {
                "id": "circuit_1",
                "name": "Circuit 1",
                "mode": "managed",
                "switch_entity_id": "switch.circuit_1",
                "feedback_entity_id": "binary_sensor.circuit_1_flow",
                "overrun_mode": "none",
                "overrun_seconds": 0,
                "external_overrun_timeout": 600,
                "preheat_seconds": 0,
            }
        ],
        "rooms": [
            {
                "id": "living",
                "name": "Living room",
                "circuit_id": "circuit_1",
                "request_entity_id": "binary_sensor.living_request",
                "request_kind": "binary_sensor",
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
                        "gate_command_timeout": 5,
                    }
                ],
            }
        ],
        "timings": {
            "demand_debounce": 0,
            "demand_hold": 0,
            "gate_command_timeout": 5,
            "command_timeout": 5,
            "retry_count": 1,
            "recovery_time": 0,
            "reconcile_interval": 30,
        },
        "keep_alive": {
            "keep_alive_enabled": False,
            "keep_alive_interval": 60,
            "keep_alive_targets": "circuits",
        },
        "automation_enabled": True,
    }


def _make_plant() -> FakePlant:
    return FakePlant(
        rooms=[
            FakeRoom(
                id="living",
                circuit_id="circuit_1",
                gate_ids=["gate_1"],
                temperature=18.0,
                target=21.0,
            )
        ],
        circuits=[FakeCircuit(id="circuit_1", on=True, feedback=True)],
        boiler=FakeBoiler(on=True, feedback=True),
        gates=[FakeGate(id="gate_1", open=True, feedback=True)],
    )


def _wire_services(
    hass: HomeAssistant, plant: FakePlant, *, sync: bool = True
) -> None:
    async def turn_on(call):
        plant.handle_switch(call.data["entity_id"], True)
        if sync:
            plant.sync(hass)

    async def turn_off(call):
        plant.handle_switch(call.data["entity_id"], False)
        if sync:
            plant.sync(hass)

    hass.services.async_register("switch", "turn_on", turn_on)
    hass.services.async_register("switch", "turn_off", turn_off)


async def test_plant_heats_room_and_releases_demand(hass: HomeAssistant):
    plant = _make_plant()
    plant.sync(hass)

    entry = MockConfigEntry(
        domain=DOMAIN, data={"system_name": "Home"}, options=_options()
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    coordinator = hass.data[DOMAIN][entry.entry_id]
    _wire_services(hass, plant)

    # The room asks for heat, so every managed output is driven on.
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert plant.boiler.on is True
    assert plant.circuit("circuit_1").on is True
    assert plant.gate("gate_1").open is True
    assert coordinator.data.rooms["living"].demand is True

    # Heating raises the room temperature.
    before = plant.room("living").temperature
    plant.advance(600)
    plant.sync(hass)
    await hass.async_block_till_done()
    after = plant.room("living").temperature
    assert after > before

    # Overshoot the target so the request drops, then let demand settle.
    plant.set_target("living", 17.0)
    plant.advance(60)
    plant.sync(hass)
    await coordinator.async_refresh()
    await hass.async_block_till_done()

    room = coordinator.data.rooms["living"]
    assert room.demand is False
    assert room.inhibit is False
    assert room.inhibit_reason is InhibitReason.NONE
    assert plant.boiler.on is False
    assert plant.circuit("circuit_1").on is False
    assert plant.gate("gate_1").open is False


async def test_plant_reports_unavailable_request_as_inhibit(hass: HomeAssistant):
    plant = _make_plant()
    plant.sync(hass)

    entry = MockConfigEntry(
        domain=DOMAIN, data={"system_name": "Home"}, options=_options()
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    coordinator = hass.data[DOMAIN][entry.entry_id]
    _wire_services(hass, plant, sync=False)

    hass.states.async_set("binary_sensor.living_request", "unavailable")
    await coordinator.async_refresh()
    await hass.async_block_till_done()

    room = coordinator.data.rooms["living"]
    assert room.demand is False
    assert room.inhibit is True
    assert room.inhibit_reason is InhibitReason.REQUEST_UNAVAILABLE
    assert plant.boiler.on is False
