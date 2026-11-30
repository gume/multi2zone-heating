"""Lifecycle: reloads, unloads, registry metadata and device hierarchy."""

from __future__ import annotations

import pytest

pytest.importorskip("homeassistant")
pytest.importorskip("pytest_homeassistant_custom_component")

from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_mock_service,
)

from custom_components.multi2zone_heating.const import DOMAIN
from tests.test_coordinator import _options


async def _add_entry(hass: HomeAssistant) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN, data={"system_name": "Home"}, options=_options()
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def test_relogin_does_not_duplicate_entities(hass: HomeAssistant):
    hass.states.async_set("climate.living", "heat", {"power_percent": 100})
    hass.states.async_set("switch.boiler", "on")
    hass.states.async_set("switch.circuit_1", "on")
    hass.states.async_set("switch.gate_1", "on")
    async_mock_service(hass, "switch", "turn_on")
    async_mock_service(hass, "switch", "turn_off")

    entry = await _add_entry(hass)
    registry = er.async_get(hass)
    before = {
        entity.entity_id
        for entity in registry.entities.values()
        if entity.platform == DOMAIN
    }
    assert before

    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()

    after = {
        entity.entity_id
        for entity in registry.entities.values()
        if entity.platform == DOMAIN
    }
    assert after == before
    assert hass.states.get("sensor.home_state") is not None


async def test_unload_removes_listeners(hass: HomeAssistant):
    hass.states.async_set("climate.living", "heat", {"power_percent": 100})
    entry = await _add_entry(hass)
    coordinator = hass.data[DOMAIN][entry.entry_id]
    assert coordinator._started is True

    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()

    assert coordinator._started is False
    assert entry.entry_id not in hass.data[DOMAIN]


async def test_diagnostics_are_reported_as_diagnostic_entities(hass: HomeAssistant):
    entry = await _add_entry(hass)
    registry = er.async_get(hass)

    def entry_of(entity_id: str):
        return registry.async_get(entity_id)

    assert entry_of("sensor.home_parity_reasons").entity_category is (
        EntityCategory.DIAGNOSTIC
    )
    assert entry_of("sensor.home_boiler_inhibit_reason").entity_category is (
        EntityCategory.DIAGNOSTIC
    )
    assert entry_of("sensor.living_room_reason").entity_category is (
        EntityCategory.DIAGNOSTIC
    )
    # Primary state entities stay visible.
    assert entry_of("sensor.home_state").entity_category is None


async def test_room_and_circuit_devices_belong_to_the_system(hass: HomeAssistant):
    entry = await _add_entry(hass)
    registry = dr.async_get(hass)

    def by_identifier(identifier: str):
        return registry.async_get_device_by_identifier(
            (DOMAIN, identifier), entry.entry_id
        )

    system = by_identifier(entry.entry_id)
    assert system is not None
    assert system.model == "Heating coordinator"

    room = by_identifier(f"{entry.entry_id}_room_living")
    assert room is not None
    assert room.via_device_id == system.id

    circuit = by_identifier(f"{entry.entry_id}_circuit_circuit_1")
    assert circuit is not None
    assert circuit.via_device_id == system.id
