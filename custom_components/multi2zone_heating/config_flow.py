"""Config and options flow for Multi2Zone Heating."""

from __future__ import annotations

from typing import Any

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.core import callback
from homeassistant.helpers import selector

from .config import slugify
from .const import (
    CONF_AUTOMATION_ENABLED,
    CONF_BOILER,
    CONF_CIRCUIT,
    CONF_CIRCUITS,
    CONF_COMMAND_TIMEOUT,
    CONF_DELIVERY_TIMEOUT,
    CONF_DEMAND_DEBOUNCE,
    CONF_DEMAND_HOLD,
    CONF_ENABLED_BY_DEFAULT,
    CONF_EXTERNAL_OVERRUN_TIMEOUT,
    CONF_FEEDBACK_ENTITY,
    CONF_FAULT_ENTITY,
    CONF_GATE_COMMAND_TIMEOUT,
    CONF_GATES,
    CONF_ID,
    CONF_INHIBIT_BACKEND,
    CONF_KEEP_ALIVE,
    CONF_KEEP_ALIVE_ENABLED,
    CONF_KEEP_ALIVE_INTERVAL,
    CONF_KEEP_ALIVE_TARGETS,
    CONF_MIN_OFF,
    CONF_MIN_ON,
    CONF_MODE,
    CONF_NAME,
    CONF_OFF_DELAY,
    CONF_OVERRUN_MODE,
    CONF_OVERRUN_SECONDS,
    CONF_PREHEAT_SECONDS,
    CONF_READY_ENTITY,
    CONF_RECONCILE_INTERVAL,
    CONF_RECOVERY_TIME,
    CONF_REQUEST_ATTRIBUTE,
    CONF_REQUEST_ENTITY,
    CONF_REQUEST_INVERT,
    CONF_REQUEST_SOURCE,
    CONF_REQUEST_KIND,
    CONF_REQUEST_THRESHOLD,
    CONF_RESPONSE_TIMEOUT,
    CONF_RETRY_COUNT,
    CONF_ROOMS,
    CONF_STATE_ENTITY,
    CONF_SWITCH_ENTITY,
    CONF_SYSTEM_NAME,
    CONF_TIMINGS,
    DEFAULT_BOILER,
    DEFAULT_CIRCUIT,
    DEFAULT_KEEP_ALIVE,
    DEFAULT_ROOM,
    DEFAULT_TIMINGS,
    DOMAIN,
    KEEP_ALIVE_TARGETS,
)

BOILER_MODES = ["managed", "external"]
CIRCUIT_MODES = ["managed", "external"]
OVERRUN_MODES = ["managed", "external", "none"]
REQUEST_KINDS = ["climate", "switch", "binary_sensor", "input_boolean", "valve"]
REQUEST_SOURCES = ["climate", "switch"]
INHIBIT_BACKENDS = ["switch", "vtherm_api", "auto"]

ENTITY_SWITCH = selector.EntitySelector(
    selector.EntitySelectorConfig(domain=["switch", "input_boolean"])
)
ENTITY_STATE = selector.EntitySelector(
    selector.EntitySelectorConfig(
        domain=["switch", "binary_sensor", "input_boolean", "sensor"]
    )
)
ENTITY_FEEDBACK = selector.EntitySelector(
    selector.EntitySelectorConfig(domain=["switch", "binary_sensor", "input_boolean"])
)
ENTITY_REQUEST = selector.EntitySelector(
    selector.EntitySelectorConfig(
        domain=["climate", "switch", "binary_sensor", "input_boolean", "valve"]
    )
)
ENTITY_GATE = selector.EntitySelector(
    selector.EntitySelectorConfig(domain=["switch", "input_boolean", "valve"])
)


def _number(min_value=0, max_value=86400, step=1, unit=None) -> selector.NumberSelector:
    config = {
        "min": min_value,
        "max": max_value,
        "step": step,
        "mode": selector.NumberSelectorMode.BOX,
    }
    if unit is not None:
        config["unit_of_measurement"] = unit
    return selector.NumberSelector(selector.NumberSelectorConfig(**config))


def _select(options: list[str], translation_key: str) -> selector.SelectSelector:
    """A dropdown whose option labels come from the translations."""

    return selector.SelectSelector(
        selector.SelectSelectorConfig(
            options=options,
            mode=selector.SelectSelectorMode.DROPDOWN,
            translation_key=translation_key,
        )
    )


def _select_options(options: list[dict[str, str]]) -> selector.SelectSelector:
    return selector.SelectSelector(
        selector.SelectSelectorConfig(
            options=options, mode=selector.SelectSelectorMode.DROPDOWN
        )
    )


def _choice_schema(options: list[dict[str, str]]) -> vol.Schema:
    return vol.Schema({vol.Required("choice"): _select_options(options)})


def _entity_optional(key: str, selector_obj, default: str | None = None):
    if default:
        return vol.Optional(key, default=default)
    return vol.Optional(key)


class Multi2ZoneConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Create a Multi2Zone system."""

    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None):
        if user_input is not None:
            name = user_input[CONF_SYSTEM_NAME].strip()
            await self.async_set_unique_id(slugify(name))
            self._abort_if_unique_id_configured()
            options = {
                CONF_BOILER: {
                    CONF_NAME: "Boiler",
                    CONF_MODE: "managed",
                },
                CONF_CIRCUITS: [],
                CONF_ROOMS: [],
                CONF_TIMINGS: dict(DEFAULT_TIMINGS),
                CONF_KEEP_ALIVE: dict(DEFAULT_KEEP_ALIVE),
                CONF_AUTOMATION_ENABLED: True,
            }
            return self.async_create_entry(
                title=name,
                data={CONF_SYSTEM_NAME: name},
                options=options,
            )

        schema = vol.Schema(
            {
                vol.Required(CONF_SYSTEM_NAME, default="Heating"): str,
            }
        )
        return self.async_show_form(step_id="user", data_schema=schema)

    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        return Multi2ZoneOptionsFlow()


class Multi2ZoneOptionsFlow(config_entries.OptionsFlow):
    """Edit boiler, circuits, rooms, gates and timings."""

    def __init__(self) -> None:
        self._options: dict[str, Any] = {}
        self._selected_circuit: dict[str, Any] | None = None
        self._selected_room: dict[str, Any] | None = None
        self._pending_room: dict[str, Any] | None = None
        self._selected_gate: dict[str, Any] | None = None
        self._room_for_gate: dict[str, Any] | None = None
        self._blocked_circuit_rooms: list[str] = []

    async def async_step_init(self, user_input: dict[str, Any] | None = None):
        if not self._options:
            self._options = {
                CONF_BOILER: dict(DEFAULT_BOILER),
                CONF_CIRCUITS: [],
                CONF_ROOMS: [],
                CONF_TIMINGS: dict(DEFAULT_TIMINGS),
                CONF_KEEP_ALIVE: dict(DEFAULT_KEEP_ALIVE),
                **dict(self.config_entry.options),
            }
        return self.async_show_menu(
            step_id="init",
            menu_options=[
                "boiler",
                "circuits",
                "rooms",
                "timings",
                "keep_alive",
                "done",
            ],
        )

    # ------------------------------------------------------------------
    # Boiler
    # ------------------------------------------------------------------
    async def async_step_boiler(self, user_input: dict[str, Any] | None = None):
        boiler = {**DEFAULT_BOILER, **self._options.get(CONF_BOILER, {})}
        errors: dict[str, str] = {}

        if user_input is not None:
            mode = user_input.get(CONF_MODE, "managed")
            if mode == "managed" and not user_input.get(CONF_SWITCH_ENTITY):
                errors["base"] = "managed_boiler_requires_switch"
            elif mode == "external" and not (
                user_input.get(CONF_FEEDBACK_ENTITY)
                or user_input.get(CONF_SWITCH_ENTITY)
            ):
                errors["base"] = "external_boiler_requires_state"
            if not errors:
                self._options[CONF_BOILER] = user_input
                return await self.async_step_init()
            boiler = {**boiler, **user_input}

        schema = vol.Schema(
            {
                vol.Required(CONF_NAME, default=boiler.get(CONF_NAME, "Boiler")): str,
                vol.Required(
                    CONF_MODE, default=boiler.get(CONF_MODE, "managed")
                ): _select(BOILER_MODES, "boiler_mode"),
                _entity_optional(
                    CONF_SWITCH_ENTITY,
                    ENTITY_SWITCH,
                    boiler.get(CONF_SWITCH_ENTITY),
                ): ENTITY_SWITCH,
                _entity_optional(
                    CONF_FEEDBACK_ENTITY,
                    ENTITY_FEEDBACK,
                    boiler.get(CONF_FEEDBACK_ENTITY),
                ): ENTITY_FEEDBACK,
                _entity_optional(
                    CONF_FAULT_ENTITY,
                    ENTITY_FEEDBACK,
                    boiler.get(CONF_FAULT_ENTITY),
                ): ENTITY_FEEDBACK,
                _entity_optional(
                    CONF_READY_ENTITY,
                    ENTITY_FEEDBACK,
                    boiler.get(CONF_READY_ENTITY),
                ): ENTITY_FEEDBACK,
                vol.Optional(
                    CONF_MIN_ON, default=boiler.get(CONF_MIN_ON, 300)
                ): _number(0, 3600, 10),
                vol.Optional(
                    CONF_MIN_OFF, default=boiler.get(CONF_MIN_OFF, 180)
                ): _number(0, 3600, 10),
                vol.Optional(
                    CONF_OFF_DELAY, default=boiler.get(CONF_OFF_DELAY, 60)
                ): _number(0, 3600, 10),
                vol.Optional(
                    CONF_RESPONSE_TIMEOUT,
                    default=boiler.get(CONF_RESPONSE_TIMEOUT, 120),
                ): _number(0, 3600, 10),
            }
        )
        return self.async_show_form(
            step_id="boiler", data_schema=schema, errors=errors
        )

    # ------------------------------------------------------------------
    # Circuits
    # ------------------------------------------------------------------
    async def async_step_circuits(self, user_input: dict[str, Any] | None = None):
        circuits = self._options.get(CONF_CIRCUITS, [])
        errors: dict[str, str] = {}
        self._blocked_circuit_rooms = []

        if user_input is not None:
            choice = user_input["choice"]
            if choice == "add":
                self._selected_circuit = None
                return await self.async_step_circuit_form()
            if choice == "back":
                return await self.async_step_init()
            action, _, circuit_id = choice.partition(":")
            target = next((c for c in circuits if c.get(CONF_ID) == circuit_id), None)
            if target is None:
                return await self.async_step_circuits()
            if action == "edit":
                self._selected_circuit = target
                return await self.async_step_circuit_form()
            if action == "delete":
                in_use = [
                    room.get(CONF_NAME, room.get(CONF_ID))
                    for room in self._options.get(CONF_ROOMS, [])
                    if room.get(CONF_CIRCUIT) == circuit_id
                ]
                if in_use:
                    errors["base"] = "circuit_in_use"
                    self._blocked_circuit_rooms = in_use
                else:
                    self._options[CONF_CIRCUITS] = [
                        c for c in circuits if c.get(CONF_ID) != circuit_id
                    ]
                    return await self.async_step_circuits()

        options = [{"value": "add", "label": "Add a circuit"}]
        for circuit in circuits:
            label = circuit.get(CONF_NAME, circuit.get(CONF_ID))
            options.append({"value": f"edit:{circuit.get(CONF_ID)}", "label": f"Edit {label}"})
        for circuit in circuits:
            label = circuit.get(CONF_NAME, circuit.get(CONF_ID))
            options.append(
                {"value": f"delete:{circuit.get(CONF_ID)}", "label": f"Delete {label}"}
            )
        options.append({"value": "back", "label": "Back"})
        return self.async_show_form(
            step_id="circuits",
            data_schema=_choice_schema(options),
            errors=errors,
            description_placeholders={
                "rooms": ", ".join(self._blocked_circuit_rooms)
            },
        )

    async def async_step_circuit_form(self, user_input: dict[str, Any] | None = None):
        circuit = {**DEFAULT_CIRCUIT, **(self._selected_circuit or {})}
        errors: dict[str, str] = {}

        if user_input is not None:
            mode = user_input.get(CONF_MODE, "managed")
            if mode == "managed" and not user_input.get(CONF_SWITCH_ENTITY):
                errors["base"] = "managed_circuit_requires_switch"
            elif mode == "external" and not (
                user_input.get(CONF_STATE_ENTITY)
                or user_input.get(CONF_SWITCH_ENTITY)
            ):
                errors["base"] = "external_circuit_requires_state"
            if not errors:
                name = user_input[CONF_NAME].strip()
                circuit_id = circuit.get(CONF_ID) or slugify(name)
                existing = [
                    c
                    for c in self._options.get(CONF_CIRCUITS, [])
                    if c.get(CONF_ID) != circuit_id
                ]
                entry = {
                    **user_input,
                    CONF_ID: circuit_id,
                    CONF_NAME: name,
                }
                self._options[CONF_CIRCUITS] = [*existing, entry]
                self._selected_circuit = None
                return await self.async_step_circuits()
            circuit = {**circuit, **user_input}

        schema = vol.Schema(
            {
                vol.Required(CONF_NAME, default=circuit.get(CONF_NAME, "")): str,
                vol.Required(
                    CONF_MODE, default=circuit.get(CONF_MODE, "managed")
                ): _select(CIRCUIT_MODES, "circuit_mode"),
                _entity_optional(
                    CONF_SWITCH_ENTITY,
                    ENTITY_SWITCH,
                    circuit.get(CONF_SWITCH_ENTITY),
                ): ENTITY_SWITCH,
                _entity_optional(
                    CONF_STATE_ENTITY,
                    ENTITY_STATE,
                    circuit.get(CONF_STATE_ENTITY),
                ): ENTITY_STATE,
                _entity_optional(
                    CONF_FEEDBACK_ENTITY,
                    ENTITY_FEEDBACK,
                    circuit.get(CONF_FEEDBACK_ENTITY),
                ): ENTITY_FEEDBACK,
                _entity_optional(
                    CONF_FAULT_ENTITY,
                    ENTITY_FEEDBACK,
                    circuit.get(CONF_FAULT_ENTITY),
                ): ENTITY_FEEDBACK,
                _entity_optional(
                    CONF_READY_ENTITY,
                    ENTITY_FEEDBACK,
                    circuit.get(CONF_READY_ENTITY),
                ): ENTITY_FEEDBACK,
                vol.Optional(
                    CONF_OVERRUN_MODE,
                    default=circuit.get(CONF_OVERRUN_MODE, "managed"),
                ): _select(OVERRUN_MODES, "overrun_mode"),
                vol.Optional(
                    CONF_OVERRUN_SECONDS,
                    default=circuit.get(CONF_OVERRUN_SECONDS, 120),
                ): _number(0, 3600, 10),
                vol.Optional(
                    CONF_EXTERNAL_OVERRUN_TIMEOUT,
                    default=circuit.get(CONF_EXTERNAL_OVERRUN_TIMEOUT, 600),
                ): _number(0, 7200, 10),
                vol.Optional(
                    CONF_PREHEAT_SECONDS,
                    default=circuit.get(CONF_PREHEAT_SECONDS, 10),
                ): _number(0, 600, 1),
            }
        )
        return self.async_show_form(
            step_id="circuit_form", data_schema=schema, errors=errors
        )

    # ------------------------------------------------------------------
    # Rooms
    # ------------------------------------------------------------------
    async def async_step_rooms(self, user_input: dict[str, Any] | None = None):
        rooms = self._options.get(CONF_ROOMS, [])
        if user_input is not None:
            choice = user_input["choice"]
            if choice == "add":
                self._selected_room = None
                return await self.async_step_room_form()
            if choice == "back":
                return await self.async_step_init()
            action, _, room_id = choice.partition(":")
            target = next((r for r in rooms if r.get(CONF_ID) == room_id), None)
            if target is None:
                return await self.async_step_rooms()
            if action == "edit":
                self._selected_room = target
                return await self.async_step_room_form()
            if action == "gates":
                self._room_for_gate = target
                return await self.async_step_gates()
            if action == "delete":
                self._options[CONF_ROOMS] = [
                    r for r in rooms if r.get(CONF_ID) != room_id
                ]
                return await self.async_step_rooms()

        options = [{"value": "add", "label": "Add a room"}]
        for room in rooms:
            label = room.get(CONF_NAME, room.get(CONF_ID))
            options.append({"value": f"edit:{room.get(CONF_ID)}", "label": f"Edit {label}"})
            options.append(
                {"value": f"gates:{room.get(CONF_ID)}", "label": f"Gates: {label}"}
            )
            options.append(
                {"value": f"delete:{room.get(CONF_ID)}", "label": f"Delete {label}"}
            )
        options.append({"value": "back", "label": "Back"})
        return self.async_show_form(step_id="rooms", data_schema=_choice_schema(options))

    async def async_step_room_form(self, user_input: dict[str, Any] | None = None):
        room = {**DEFAULT_ROOM, **(self._selected_room or {})}
        circuits = self._options.get(CONF_CIRCUITS, [])
        managed = [c for c in circuits if c.get(CONF_MODE, "managed") == "managed"]
        circuit_options = [
            {
                "value": c.get(CONF_ID),
                "label": c.get(CONF_NAME, c.get(CONF_ID)),
            }
            for c in managed
        ]

        if not managed:
            return self.async_abort(reason="no_managed_circuits")

        if user_input is not None:
            name = user_input[CONF_NAME].strip()
            room_id = room.get(CONF_ID) or slugify(name)
            source = user_input.get(CONF_REQUEST_SOURCE, "climate")
            pending = {
                **room,
                **user_input,
                CONF_ID: room_id,
                CONF_NAME: name,
                CONF_REQUEST_SOURCE: source,
                CONF_GATES: room.get(CONF_GATES, []),
            }
            if source == "switch":
                # One source per room: nothing left here that could be read as
                # a second answer.
                pending[CONF_REQUEST_ENTITY] = ""
                pending[CONF_REQUEST_KIND] = "switch"
                self._store_room(pending)
                return await self.async_step_rooms()
            self._pending_room = pending
            return await self.async_step_room_thermostat()

        source_default = (
            "climate" if room.get(CONF_REQUEST_SOURCE) != "switch" else "switch"
        )
        schema_dict: dict[Any, Any] = {
            vol.Required(CONF_NAME, default=room.get(CONF_NAME, "")): str,
            vol.Required(
                CONF_CIRCUIT,
                default=room.get(CONF_CIRCUIT)
                or (circuit_options[0]["value"] if circuit_options else ""),
            ): _select_options(circuit_options),
            vol.Required(
                CONF_REQUEST_SOURCE, default=source_default
            ): _select(REQUEST_SOURCES, "request_source"),
            vol.Optional(
                CONF_DELIVERY_TIMEOUT,
                default=room.get(CONF_DELIVERY_TIMEOUT, 300),
            ): _number(0, 3600, 10),
            vol.Optional(
                CONF_ENABLED_BY_DEFAULT,
                default=room.get(CONF_ENABLED_BY_DEFAULT, True),
            ): selector.BooleanSelector(),
            vol.Optional(
                CONF_INHIBIT_BACKEND,
                default=room.get(CONF_INHIBIT_BACKEND, "switch"),
            ): _select(INHIBIT_BACKENDS, "inhibit_backend"),
        }
        return self.async_show_form(
            step_id="room_form", data_schema=vol.Schema(schema_dict)
        )

    async def async_step_room_thermostat(
        self, user_input: dict[str, Any] | None = None
    ):
        """Ask which thermostat asks for heat, when the room has one."""

        room = self._pending_room or {}
        if room is None:
            return await self.async_step_room_form()

        if user_input is not None:
            entity = (user_input.get(CONF_REQUEST_ENTITY) or "").strip()
            if entity:
                self._store_room(
                    {
                        **room,
                        **user_input,
                        CONF_REQUEST_ENTITY: entity,
                        CONF_REQUEST_SOURCE: "climate",
                    }
                )
                return await self.async_step_rooms()

        schema_dict: dict[Any, Any] = {
            vol.Required(
                CONF_REQUEST_ENTITY, default=room.get(CONF_REQUEST_ENTITY, "")
            ): ENTITY_REQUEST,
            vol.Required(
                CONF_REQUEST_KIND, default=room.get(CONF_REQUEST_KIND, "climate")
            ): _select(REQUEST_KINDS, "request_kind"),
            vol.Optional(
                CONF_REQUEST_ATTRIBUTE,
                default=room.get(CONF_REQUEST_ATTRIBUTE, ""),
            ): str,
            vol.Optional(
                CONF_REQUEST_THRESHOLD,
                default=room.get(CONF_REQUEST_THRESHOLD, 0),
            ): _number(0, 100, 1),
            vol.Optional(
                CONF_REQUEST_INVERT,
                default=room.get(CONF_REQUEST_INVERT, False),
            ): selector.BooleanSelector(),
        }
        return self.async_show_form(
            step_id="room_thermostat", data_schema=vol.Schema(schema_dict)
        )

    def _store_room(self, entry: dict[str, Any]) -> None:
        """Replace the room with this id and leave the room list."""

        existing = [
            r
            for r in self._options.get(CONF_ROOMS, [])
            if r.get(CONF_ID) != entry[CONF_ID]
        ]
        self._options[CONF_ROOMS] = [*existing, entry]
        self._selected_room = None
        self._pending_room = None

    # ------------------------------------------------------------------
    # Gates
    # ------------------------------------------------------------------
    async def async_step_gates(self, user_input: dict[str, Any] | None = None):
        room = self._room_for_gate or {}
        gates = room.get(CONF_GATES, [])
        if user_input is not None:
            choice = user_input["choice"]
            if choice == "add":
                self._selected_gate = None
                return await self.async_step_gate_form()
            if choice == "back":
                return await self.async_step_rooms()
            action, _, gate_id = choice.partition(":")
            target = next((g for g in gates if g.get(CONF_ID) == gate_id), None)
            if target is None:
                return await self.async_step_gates()
            if action == "edit":
                self._selected_gate = target
                return await self.async_step_gate_form()
            if action == "delete":
                self._update_room_gates(
                    [g for g in gates if g.get(CONF_ID) != gate_id]
                )
                return await self.async_step_gates()

        options = [{"value": "add", "label": "Add a gate"}]
        for gate in gates:
            label = gate.get(CONF_NAME, gate.get(CONF_ID))
            options.append({"value": f"edit:{gate.get(CONF_ID)}", "label": f"Edit {label}"})
            options.append(
                {"value": f"delete:{gate.get(CONF_ID)}", "label": f"Delete {label}"}
            )
        options.append({"value": "back", "label": "Back"})
        return self.async_show_form(step_id="gates", data_schema=_choice_schema(options))

    async def async_step_gate_form(self, user_input: dict[str, Any] | None = None):
        gate = {
            **{CONF_GATE_COMMAND_TIMEOUT: 5.0},
            **(self._selected_gate or {}),
        }
        if user_input is not None:
            name = user_input[CONF_NAME].strip()
            gate_id = gate.get(CONF_ID) or slugify(name)
            gates = [
                g
                for g in (self._room_for_gate or {}).get(CONF_GATES, [])
                if g.get(CONF_ID) != gate_id
            ]
            gates.append({**user_input, CONF_ID: gate_id, CONF_NAME: name})
            self._update_room_gates(gates)
            self._selected_gate = None
            return await self.async_step_gates()

        existing_gate = gate.get(CONF_SWITCH_ENTITY)
        gate_key = (
            vol.Optional(CONF_SWITCH_ENTITY, default=existing_gate)
            if existing_gate
            else vol.Required(CONF_SWITCH_ENTITY)
        )
        schema = vol.Schema(
            {
                vol.Required(CONF_NAME, default=gate.get(CONF_NAME, "")): str,
                gate_key: ENTITY_GATE,
                _entity_optional(
                    CONF_FEEDBACK_ENTITY,
                    ENTITY_FEEDBACK,
                    gate.get(CONF_FEEDBACK_ENTITY),
                ): ENTITY_FEEDBACK,
                vol.Optional(
                    CONF_GATE_COMMAND_TIMEOUT,
                    default=gate.get(CONF_GATE_COMMAND_TIMEOUT, 5),
                ): _number(1, 600, 1),
            }
        )
        return self.async_show_form(step_id="gate_form", data_schema=schema)

    def _update_room_gates(self, gates: list[dict[str, Any]]) -> None:
        if self._room_for_gate is None:
            return
        room_id = self._room_for_gate.get(CONF_ID)
        rooms = []
        for room in self._options.get(CONF_ROOMS, []):
            if room.get(CONF_ID) == room_id:
                room = {**room, CONF_GATES: gates}
                self._room_for_gate = room
            rooms.append(room)
        self._options[CONF_ROOMS] = rooms

    # ------------------------------------------------------------------
    # Timings and keep-alive
    # ------------------------------------------------------------------
    async def async_step_timings(self, user_input: dict[str, Any] | None = None):
        timings = {**DEFAULT_TIMINGS, **self._options.get(CONF_TIMINGS, {})}
        if user_input is not None:
            self._options[CONF_TIMINGS] = user_input
            return await self.async_step_init()
        schema = vol.Schema(
            {
                vol.Optional(
                    CONF_DEMAND_DEBOUNCE,
                    default=timings.get(CONF_DEMAND_DEBOUNCE, 30),
                ): _number(0, 3600, 5),
                vol.Optional(
                    CONF_DEMAND_HOLD, default=timings.get(CONF_DEMAND_HOLD, 120)
                ): _number(0, 3600, 5),
                vol.Optional(
                    CONF_GATE_COMMAND_TIMEOUT,
                    default=timings.get(CONF_GATE_COMMAND_TIMEOUT, 5),
                ): _number(1, 600, 1),
                vol.Optional(
                    CONF_COMMAND_TIMEOUT,
                    default=timings.get(CONF_COMMAND_TIMEOUT, 5),
                ): _number(1, 600, 1),
                vol.Optional(
                    CONF_RETRY_COUNT, default=timings.get(CONF_RETRY_COUNT, 3)
                ): _number(0, 10, 1),
                vol.Optional(
                    CONF_RECOVERY_TIME,
                    default=timings.get(CONF_RECOVERY_TIME, 60),
                ): _number(0, 3600, 5),
                vol.Optional(
                    CONF_RECONCILE_INTERVAL,
                    default=timings.get(CONF_RECONCILE_INTERVAL, 30),
                ): _number(10, 3600, 5),
            }
        )
        return self.async_show_form(step_id="timings", data_schema=schema)

    async def async_step_keep_alive(self, user_input: dict[str, Any] | None = None):
        keep_alive = {**DEFAULT_KEEP_ALIVE, **self._options.get(CONF_KEEP_ALIVE, {})}
        if user_input is not None:
            self._options[CONF_KEEP_ALIVE] = user_input
            return await self.async_step_init()
        schema = vol.Schema(
            {
                vol.Optional(
                    CONF_KEEP_ALIVE_ENABLED,
                    default=keep_alive.get(CONF_KEEP_ALIVE_ENABLED, True),
                ): selector.BooleanSelector(),
                vol.Optional(
                    CONF_KEEP_ALIVE_INTERVAL,
                    default=keep_alive.get(CONF_KEEP_ALIVE_INTERVAL, 60),
                ): _number(10, 3600, 5),
                vol.Optional(
                    CONF_KEEP_ALIVE_TARGETS,
                    default=keep_alive.get(CONF_KEEP_ALIVE_TARGETS, "circuits"),
                ): _select(KEEP_ALIVE_TARGETS, "keep_alive_targets"),
            }
        )
        return self.async_show_form(step_id="keep_alive", data_schema=schema)

    async def async_step_done(self, user_input: dict[str, Any] | None = None):
        return self.async_create_entry(title="", data=self._options)
