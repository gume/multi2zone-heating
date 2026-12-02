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
            "request_source": "climate",
            "delivery_timeout": 300,
            "enabled_by_default": True,
            "inhibit_backend": "switch",
        },
    )
    assert result["step_id"] == "room_thermostat"
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            "request_entity_id": "climate.living",
            "request_kind": "climate",
            "request_attribute": "",
            "request_threshold": 0,
            "request_invert": False,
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


# ---- dropdown labels ----------------------------------------------------------

import ast
import json
from pathlib import Path

from homeassistant.helpers import selector

from custom_components.multi2zone_heating.config_flow import (
    BOILER_MODES,
    CIRCUIT_MODES,
    INHIBIT_BACKENDS,
    KEEP_ALIVE_TARGETS,
    OVERRUN_MODES,
    REQUEST_KINDS,
    _select,
)

TRANSLATIONS = json.loads(
    (
        Path(__file__).parents[1]
        / "custom_components"
        / "multi2zone_heating"
        / "translations"
        / "en.json"
    ).read_text()
)

SELECT_LISTS = {
    "boiler_mode": BOILER_MODES,
    "circuit_mode": CIRCUIT_MODES,
    "overrun_mode": OVERRUN_MODES,
    "request_kind": REQUEST_KINDS,
    "inhibit_backend": INHIBIT_BACKENDS,
    "keep_alive_targets": KEEP_ALIVE_TARGETS,
}


def test_every_dropdown_option_has_a_label():
    """No dropdown may show a raw key such as `circuits_and_boiler`."""

    for key, options in SELECT_LISTS.items():
        labels = TRANSLATIONS["selector"][key]["options"]
        assert set(options) == set(labels), f"{key}: {sorted(set(options) ^ set(labels))}"
        for option in options:
            assert labels[option] and "_" not in labels[option].split("(")[0].strip()


def test_every_select_call_passes_a_translation_key():
    """A `_select(...)` without a key renders the option values verbatim."""

    source = (
        Path(__file__).parents[1]
        / "custom_components"
        / "multi2zone_heating"
        / "config_flow.py"
    ).read_text()
    tree = ast.parse(source)
    calls = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "_select"
    ]
    assert calls, "the config flow should use _select"
    for call in calls:
        assert len(call.args) == 2, f"line {call.lineno}: _select needs a translation key"
        assert isinstance(call.args[1], ast.Constant) and isinstance(
            call.args[1].value, str
        ), f"line {call.lineno}: the translation key must be a literal"


def test_select_selector_carries_the_key():
    selected = _select(["a", "b"], "boiler_mode")
    assert isinstance(selected, selector.SelectSelector)
    assert selected.config["translation_key"] == "boiler_mode"
    assert selected.config["options"] == ["a", "b"]


async def test_keep_alive_step_has_translated_targets(hass):
    """The step the installer sees must offer labels, not option keys."""

    entry = MockConfigEntry(
        domain=DOMAIN,
        data={"system_name": "Home"},
        options={
            "boiler": {"name": "Boiler", "mode": "external"},
            "circuits": [],
            "rooms": [],
            "timings": {},
            "keep_alive": {},
        },
    )
    entry.add_to_hass(hass)

    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "keep_alive"}
    )
    assert result["step_id"] == "keep_alive"

    selects = [
        value
        for value in result["data_schema"].schema.values()
        if isinstance(value, selector.SelectSelector)
    ]
    assert selects, "the keep-alive step should have a dropdown"
    for selected in selects:
        key = selected.config["translation_key"]
        assert key and key in TRANSLATIONS["selector"]
        for option in selected.config["options"]:
            assert option in TRANSLATIONS["selector"][key]["options"]


def test_home_assistant_extracts_the_labels_from_our_file():
    """Home Assistant's own extractor has to find the labels in our file."""

    from homeassistant.helpers.translation import build_resources

    built = build_resources(
        {"multi2zone_heating": TRANSLATIONS}, {"multi2zone_heating"}, "selector"
    )
    options = built["multi2zone_heating"]["keep_alive_targets"]["options"]
    assert options["circuits_and_boiler"] == "Circuits and boiler"
    assert options["circuits"] == "Circuits only"
    assert (
        built["multi2zone_heating"]["boiler_mode"]["options"]["external"]
        == "Managed by another controller (observed only)"
    )


async def _room_form(hass, entry):
    """Walk the options flow to the room form and return the flow result."""

    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "rooms"}
    )
    return await hass.config_entries.options.async_configure(
        result["flow_id"], {"choice": "add"}
    )


def _entry_with_circuit(hass):
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={"system_name": "Home"},
        options={
            "boiler": {"name": "Boiler", "mode": "managed"},
            "circuits": [{"id": "circuit_1", "name": "Circuit 1", "mode": "managed"}],
            "rooms": [],
        },
    )
    entry.add_to_hass(hass)
    return entry


async def test_room_source_climate_asks_for_the_thermostat(hass):
    """Choosing a climate leads to the thermostat step, and it is required."""

    entry = _entry_with_circuit(hass)

    result = await _room_form(hass, entry)
    assert result["step_id"] == "room_form"

    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            "name": "Living room",
            "circuit_id": "circuit_1",
            "request_source": "climate",
            "delivery_timeout": 300,
            "enabled_by_default": True,
            "inhibit_backend": "switch",
        },
    )
    assert result["step_id"] == "room_thermostat"
    assert entry.options["rooms"] == []

    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            "request_entity_id": "climate.living",
            "request_kind": "climate",
            "request_attribute": "",
            "request_threshold": 0,
            "request_invert": False,
        },
    )
    assert result["step_id"] == "rooms"

    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"choice": "back"}
    )
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "done"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY

    room = entry.options["rooms"][0]
    assert room["request_source"] == "climate"
    assert room["request_entity_id"] == "climate.living"
    assert room["request_kind"] == "climate"


async def test_room_source_switch_skips_the_thermostat(hass):
    """Choosing the switch asks nothing else and leaves no thermostat behind."""

    entry = _entry_with_circuit(hass)

    result = await _room_form(hass, entry)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            "name": "Living room",
            "circuit_id": "circuit_1",
            "request_source": "switch",
            "delivery_timeout": 300,
            "enabled_by_default": True,
            "inhibit_backend": "switch",
        },
    )
    assert result["step_id"] == "rooms"

    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"choice": "back"}
    )
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "done"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY

    room = entry.options["rooms"][0]
    assert room["request_source"] == "switch"
    assert room["request_entity_id"] == ""
    assert room["request_kind"] == "switch"
