"""Configuration parsing helpers.

The config entry stores plain JSON-compatible dictionaries so that the options
flow can edit them easily.  This module validates that data and turns it into
the immutable dataclasses used by the pure control engine.
"""

from __future__ import annotations

import re

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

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
    CONF_NO_DELIVERY_RETRY,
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
    CONF_REQUEST_KIND,
    CONF_REQUEST_SOURCE,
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
)
from .models import (
    BoilerConfig,
    BoilerMode,
    CircuitConfig,
    CircuitMode,
    GateConfig,
    InhibitBackend,
    OverrunMode,
    RequestSourceKind,
    RoomConfig,
    SystemConfig,
    Timings,
)

_SLUG_RE = re.compile(r"[^a-z0-9]+")


def slugify(value: str) -> str:
    """Return a stable identifier-friendly slug."""

    slug = _SLUG_RE.sub("_", value.strip().lower()).strip("_")
    return slug or "item"


def _as_float(value, default: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _as_bool(value, default: bool) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    return str(value).lower() in {"1", "true", "on", "yes"}


def _unique_id(prefix: str, item: dict, used: set[str]) -> str:
    base = item.get(CONF_ID) or slugify(item.get(CONF_NAME, prefix))
    candidate = base
    counter = 2
    while candidate in used:
        candidate = f"{base}_{counter}"
        counter += 1
    used.add(candidate)
    return candidate


def parse_system(entry: ConfigEntry) -> SystemConfig:
    """Build a :class:`SystemConfig` from a config entry."""

    data = {**entry.data, **entry.options}
    system_name = data.get(CONF_SYSTEM_NAME) or entry.title or "Multi2Zone"

    boiler_data = {**DEFAULT_BOILER, **(data.get(CONF_BOILER) or {})}
    boiler = BoilerConfig(
        name=boiler_data.get(CONF_NAME) or "Boiler",
        mode=BoilerMode(boiler_data.get(CONF_MODE, "managed")),
        switch_entity_id=boiler_data.get(CONF_SWITCH_ENTITY) or None,
        feedback_entity_id=boiler_data.get(CONF_FEEDBACK_ENTITY) or None,
        fault_entity_id=boiler_data.get(CONF_FAULT_ENTITY) or None,
        ready_entity_id=boiler_data.get(CONF_READY_ENTITY) or None,
        min_on_seconds=_as_float(boiler_data.get(CONF_MIN_ON), 300.0),
        min_off_seconds=_as_float(boiler_data.get(CONF_MIN_OFF), 180.0),
        off_delay_seconds=_as_float(boiler_data.get(CONF_OFF_DELAY), 60.0),
        response_timeout_seconds=_as_float(
            boiler_data.get(CONF_RESPONSE_TIMEOUT), 120.0
        ),
    )

    circuits: list[CircuitConfig] = []
    used_circuits: set[str] = set()
    for item in data.get(CONF_CIRCUITS) or []:
        merged = {**DEFAULT_CIRCUIT, **item}
        circuit_id = _unique_id("circuit", merged, used_circuits)
        circuits.append(
            CircuitConfig(
                id=circuit_id,
                name=merged.get(CONF_NAME) or circuit_id.replace("_", " ").title(),
                mode=CircuitMode(merged.get(CONF_MODE, "managed")),
                switch_entity_id=merged.get(CONF_SWITCH_ENTITY) or None,
                state_entity_id=merged.get(CONF_STATE_ENTITY) or None,
                feedback_entity_id=merged.get(CONF_FEEDBACK_ENTITY) or None,
                fault_entity_id=merged.get(CONF_FAULT_ENTITY) or None,
                ready_entity_id=merged.get(CONF_READY_ENTITY) or None,
                overrun_mode=OverrunMode(merged.get(CONF_OVERRUN_MODE, "managed")),
                overrun_seconds=_as_float(merged.get(CONF_OVERRUN_SECONDS), 120.0),
                external_overrun_timeout=_as_float(
                    merged.get(CONF_EXTERNAL_OVERRUN_TIMEOUT), 600.0
                ),
                preheat_seconds=_as_float(merged.get(CONF_PREHEAT_SECONDS), 10.0),
            )
        )

    managed_circuit_ids = {
        circuit.id
        for circuit in circuits
        if circuit.mode is CircuitMode.MANAGED
    }
    rooms: list[RoomConfig] = []
    used_rooms: set[str] = set()
    for item in data.get(CONF_ROOMS) or []:
        merged = {**DEFAULT_ROOM, **item}
        room_id = _unique_id("room", merged, used_rooms)
        circuit_id = merged.get(CONF_CIRCUIT) or ""
        if circuit_id not in managed_circuit_ids:
            # Skip rooms that reference a missing or external circuit instead
            # of creating a silently broken system.
            continue

        # One request source per room: either an external thermostat or the
        # room's own heat-request switch.  Whichever is configured, the other
        # is not consulted, so a room never has two answers.
        request_source = merged.get(CONF_REQUEST_SOURCE) or (
            "climate" if merged.get(CONF_REQUEST_ENTITY) else "switch"
        )
        if request_source == "switch":
            request_entity_id = None
            request_kind = RequestSourceKind.SWITCH
        else:
            request_entity_id = merged.get(CONF_REQUEST_ENTITY) or None
            request_kind = (
                RequestSourceKind(merged.get(CONF_REQUEST_KIND, "climate"))
                if request_entity_id
                else RequestSourceKind.SWITCH
            )

        gates: list[GateConfig] = []
        used_gates: set[str] = set()
        for gate in merged.get(CONF_GATES) or []:
            entity_id = gate.get(CONF_SWITCH_ENTITY)
            if not entity_id:
                continue
            gate_id = _unique_id("gate", gate, used_gates)
            gates.append(
                GateConfig(
                    id=gate_id,
                    name=gate.get(CONF_NAME) or gate_id.replace("_", " ").title(),
                    entity_id=entity_id,
                    feedback_entity_id=gate.get(CONF_FEEDBACK_ENTITY) or None,
                    command_timeout=_as_float(
                        gate.get(CONF_GATE_COMMAND_TIMEOUT), 5.0
                    ),
                )
            )

        rooms.append(
            RoomConfig(
                id=room_id,
                name=merged.get(CONF_NAME) or room_id.replace("_", " ").title(),
                circuit_id=circuit_id,
                request_entity_id=request_entity_id,
                request_kind=request_kind,
                request_attribute=merged.get(CONF_REQUEST_ATTRIBUTE) or None,
                request_threshold=_as_float(
                    merged.get(CONF_REQUEST_THRESHOLD), 0.0
                ),
                request_invert=_as_bool(merged.get(CONF_REQUEST_INVERT), False),
                delivery_timeout=_as_float(
                    merged.get(CONF_DELIVERY_TIMEOUT), 300.0
                ),
                gates=tuple(gates),
                enabled_by_default=_as_bool(
                    merged.get(CONF_ENABLED_BY_DEFAULT), True
                ),
                inhibit_backend=InhibitBackend(
                    merged.get(CONF_INHIBIT_BACKEND, "switch")
                ),
            )
        )

    timings_data = {**DEFAULT_TIMINGS, **(data.get(CONF_TIMINGS) or {})}
    timings = Timings(
        demand_debounce=_as_float(
            timings_data.get(CONF_DEMAND_DEBOUNCE), 30.0
        ),
        demand_hold=_as_float(timings_data.get(CONF_DEMAND_HOLD), 120.0),
        gate_command_timeout=_as_float(
            timings_data.get(CONF_GATE_COMMAND_TIMEOUT), 5.0
        ),
        command_timeout=_as_float(timings_data.get(CONF_COMMAND_TIMEOUT), 5.0),
        retry_count=int(timings_data.get(CONF_RETRY_COUNT, 3)),
        recovery_time=_as_float(timings_data.get(CONF_RECOVERY_TIME), 60.0),
        no_delivery_retry=_as_float(
            timings_data.get(CONF_NO_DELIVERY_RETRY), 600.0
        ),
        reconcile_interval=_as_float(
            timings_data.get(CONF_RECONCILE_INTERVAL), 30.0
        ),
    )

    return SystemConfig(
        id=slugify(system_name),
        name=system_name,
        boiler=boiler,
        circuits=tuple(circuits),
        rooms=tuple(rooms),
        timings=timings,
        automation_enabled=_as_bool(
            data.get(CONF_AUTOMATION_ENABLED), True
        ),
    )


def keep_alive_options(entry: ConfigEntry) -> dict:
    """Return the keep-alive options with defaults applied."""

    data = {**entry.data, **entry.options}
    options = {**DEFAULT_KEEP_ALIVE, **(data.get(CONF_KEEP_ALIVE) or {})}
    return {
        "enabled": _as_bool(options.get(CONF_KEEP_ALIVE_ENABLED), True),
        "interval": int(_as_float(options.get(CONF_KEEP_ALIVE_INTERVAL), 60)),
        "targets": options.get(CONF_KEEP_ALIVE_TARGETS, "circuits"),
    }


async def async_validate_system(hass: HomeAssistant, config: SystemConfig) -> list[str]:
    """Return a list of human-readable validation warnings."""

    warnings: list[str] = []
    if not config.managed_circuits:
        warnings.append("No managed circuit is configured.")
    if not config.rooms:
        warnings.append("No room is configured.")
    if config.boiler.mode is BoilerMode.MANAGED and not config.boiler.switch_entity_id:
        warnings.append("Managed boiler has no switch entity.")
    if config.boiler.mode is BoilerMode.EXTERNAL and not (
        config.boiler.feedback_entity_id or config.boiler.switch_entity_id
    ):
        warnings.append("External boiler has no feedback entity.")
    return warnings


def describe_entry(entry: ConfigEntry) -> dict:
    """Small helper used by diagnostics and the card payload."""

    return {
        "title": entry.title,
        "domain": DOMAIN,
        "data": dict(entry.data),
        "options": dict(entry.options),
    }
