"""Config and options flow tests."""

from __future__ import annotations

import pytest

pytest.importorskip("homeassistant")
pytest.importorskip("pytest_homeassistant_custom_component")

from homeassistant import config_entries
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.multi2zone_heating.const import DOMAIN


async def test_user_flow_creates_system(hass):
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"system_name": "Home"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Home"
    assert result["data"] == {"system_name": "Home"}
    assert result["options"]["circuits"] == []
    assert result["options"]["rooms"] == []


async def test_options_flow_adds_boiler_circuit_and_room(hass):
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={"system_name": "Home"},
        options={
            "boiler": {"name": "Boiler", "mode": "managed"},
            "circuits": [],
            "rooms": [],
            "timings": {},
            "keep_alive": {},
        },
    )
    entry.add_to_hass(hass)

    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.MENU
    assert result["step_id"] == "init"

    # Boiler
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "boiler"}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "boiler"
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            "name": "Boiler",
            "mode": "managed",
            "switch_entity_id": "switch.boiler",
            "min_on_seconds": 0,
            "min_off_seconds": 0,
            "off_delay_seconds": 0,
            "response_timeout_seconds": 0,
        },
    )
    assert result["type"] is FlowResultType.MENU

    # Circuit
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "circuits"}
    )
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"choice": "add"}
    )
    assert result["step_id"] == "circuit_form"
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            "name": "Circuit 1",
            "mode": "managed",
            "switch_entity_id": "switch.circuit_1",
            "overrun_mode": "none",
            "overrun_seconds": 0,
            "external_overrun_timeout": 600,
            "preheat_seconds": 0,
        },
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "circuits"
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"choice": "back"}
    )
    assert result["type"] is FlowResultType.MENU

    # Room
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "rooms"}
    )
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"choice": "add"}
    )
    assert result["step_id"] == "room_form"
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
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
        },
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "rooms"
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"choice": "back"}
    )
    assert result["type"] is FlowResultType.MENU

    # Save
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "done"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY

    options = entry.options
    assert options["boiler"]["switch_entity_id"] == "switch.boiler"
    assert options["circuits"][0]["id"] == "circuit_1"
    assert options["rooms"][0]["id"] == "living_room"
    assert options["rooms"][0]["circuit_id"] == "circuit_1"


async def test_options_flow_rejects_managed_boiler_without_switch(hass):
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={"system_name": "Home"},
        options={"boiler": {}, "circuits": [], "rooms": []},
    )
    entry.add_to_hass(hass)

    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "boiler"}
    )
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            "name": "Boiler",
            "mode": "managed",
            "min_on_seconds": 0,
            "min_off_seconds": 0,
            "off_delay_seconds": 0,
            "response_timeout_seconds": 0,
        },
    )

    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "boiler"
    assert result["errors"] == {"base": "managed_boiler_requires_switch"}


async def test_options_flow_rejects_external_circuit_without_state(hass):
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={"system_name": "Home"},
        options={"boiler": {}, "circuits": [], "rooms": []},
    )
    entry.add_to_hass(hass)

    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "circuits"}
    )
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"choice": "add"}
    )
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            "name": "External circuit",
            "mode": "external",
            "overrun_mode": "none",
            "overrun_seconds": 0,
            "external_overrun_timeout": 600,
            "preheat_seconds": 0,
        },
    )

    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "circuit_form"
    assert result["errors"] == {"base": "external_circuit_requires_state"}


async def test_options_flow_rejects_room_without_managed_circuit(hass):
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={"system_name": "Home"},
        options={
            "boiler": {"name": "Boiler", "mode": "managed"},
            "circuits": [],
            "rooms": [],
        },
    )
    entry.add_to_hass(hass)

    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "rooms"}
    )
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"choice": "add"}
    )

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "no_managed_circuits"


async def test_options_flow_blocks_deleting_circuit_with_rooms(hass):
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={"system_name": "Home"},
        options={
            "boiler": {"name": "Boiler", "mode": "managed"},
            "circuits": [
                {
                    "id": "circuit_1",
                    "name": "Circuit 1",
                    "mode": "managed",
                    "switch_entity_id": "switch.circuit_1",
                }
            ],
            "rooms": [
                {
                    "id": "living",
                    "name": "Living room",
                    "circuit_id": "circuit_1",
                    "request_entity_id": "climate.living",
                    "request_kind": "climate",
                }
            ],
        },
    )
    entry.add_to_hass(hass)

    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "circuits"}
    )
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"choice": "delete:circuit_1"}
    )

    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "circuits"
    assert result["errors"] == {"base": "circuit_in_use"}
    assert result["description_placeholders"] == {"rooms": "Living room"}
    assert entry.options["circuits"][0]["id"] == "circuit_1"

    # Once the room is removed the circuit can be deleted.
    hass.config_entries.async_update_entry(
        entry, options={**entry.options, "rooms": []}
    )
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "circuits"}
    )
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"choice": "delete:circuit_1"}
    )

    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "circuits"
    assert result["errors"] == {}
