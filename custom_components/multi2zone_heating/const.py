"""Constants for the Multi2Zone Heating integration."""

from __future__ import annotations

DOMAIN = "multi2zone_heating"
NAME = "Multi2Zone Heating"
VERSION = "0.3.0"

CONF_SYSTEM_NAME = "system_name"
CONF_BOILER = "boiler"
CONF_CIRCUITS = "circuits"
CONF_ROOMS = "rooms"
CONF_TIMINGS = "timings"
CONF_KEEP_ALIVE = "keep_alive"

CONF_NAME = "name"
CONF_ID = "id"
CONF_MODE = "mode"
CONF_SWITCH_ENTITY = "switch_entity_id"
CONF_STATE_ENTITY = "state_entity_id"
CONF_FEEDBACK_ENTITY = "feedback_entity_id"
CONF_FAULT_ENTITY = "fault_entity_id"
CONF_READY_ENTITY = "ready_entity_id"
CONF_REQUEST_SOURCE = "request_source"
CONF_REQUEST_ENTITY = "request_entity_id"
CONF_REQUEST_KIND = "request_kind"
CONF_REQUEST_ATTRIBUTE = "request_attribute"
CONF_REQUEST_THRESHOLD = "request_threshold"
CONF_REQUEST_INVERT = "request_invert"
CONF_CIRCUIT = "circuit_id"
CONF_DELIVERY_TIMEOUT = "delivery_timeout"
CONF_ENABLED_BY_DEFAULT = "enabled_by_default"
CONF_INHIBIT_BACKEND = "inhibit_backend"
CONF_GATES = "gates"
CONF_OVERRUN_MODE = "overrun_mode"
CONF_OVERRUN_SECONDS = "overrun_seconds"
CONF_EXTERNAL_OVERRUN_TIMEOUT = "external_overrun_timeout"
CONF_PREHEAT_SECONDS = "preheat_seconds"
CONF_MIN_ON = "min_on_seconds"
CONF_MIN_OFF = "min_off_seconds"
CONF_OFF_DELAY = "off_delay_seconds"
CONF_RESPONSE_TIMEOUT = "response_timeout_seconds"
CONF_DEMAND_DEBOUNCE = "demand_debounce"
CONF_DEMAND_HOLD = "demand_hold"
CONF_GATE_COMMAND_TIMEOUT = "gate_command_timeout"
CONF_COMMAND_TIMEOUT = "command_timeout"
CONF_RETRY_COUNT = "retry_count"
CONF_RECOVERY_TIME = "recovery_time"
CONF_NO_DELIVERY_RETRY = "no_delivery_retry"
CONF_RECONCILE_INTERVAL = "reconcile_interval"
CONF_KEEP_ALIVE_ENABLED = "keep_alive_enabled"
CONF_KEEP_ALIVE_INTERVAL = "keep_alive_interval"
CONF_KEEP_ALIVE_TARGETS = "keep_alive_targets"
CONF_AUTOMATION_ENABLED = "automation_enabled"

DEFAULT_TIMINGS = {
    CONF_DEMAND_DEBOUNCE: 30.0,
    CONF_DEMAND_HOLD: 120.0,
    CONF_GATE_COMMAND_TIMEOUT: 5.0,
    CONF_COMMAND_TIMEOUT: 5.0,
    CONF_RETRY_COUNT: 3,
    CONF_RECOVERY_TIME: 60.0,
    CONF_NO_DELIVERY_RETRY: 600.0,
    CONF_RECONCILE_INTERVAL: 30.0,
}

DEFAULT_BOILER = {
    CONF_MODE: "managed",
    CONF_MIN_ON: 300.0,
    CONF_MIN_OFF: 180.0,
    CONF_OFF_DELAY: 60.0,
    CONF_RESPONSE_TIMEOUT: 120.0,
}

DEFAULT_CIRCUIT = {
    CONF_MODE: "managed",
    CONF_OVERRUN_MODE: "managed",
    CONF_OVERRUN_SECONDS: 120.0,
    CONF_EXTERNAL_OVERRUN_TIMEOUT: 600.0,
    CONF_PREHEAT_SECONDS: 10.0,
}

DEFAULT_ROOM = {
    CONF_REQUEST_KIND: "climate",
    CONF_REQUEST_THRESHOLD: 0.0,
    CONF_REQUEST_INVERT: False,
    CONF_DELIVERY_TIMEOUT: 300.0,
    CONF_ENABLED_BY_DEFAULT: True,
    CONF_INHIBIT_BACKEND: "switch",
}

DEFAULT_KEEP_ALIVE = {
    CONF_KEEP_ALIVE_ENABLED: True,
    CONF_KEEP_ALIVE_INTERVAL: 60,
    CONF_KEEP_ALIVE_TARGETS: "circuits",
}

KEEP_ALIVE_TARGETS = ["circuits", "circuits_and_boiler", "all_managed"]

EVENT_PARITY = f"{DOMAIN}_parity"
EVENT_CONFLICT = f"{DOMAIN}_conflict"
EVENT_UPDATED = f"{DOMAIN}_updated"

PLATFORMS = ["binary_sensor", "number", "sensor", "switch"]

SERVICE_RECONCILE = "reconcile"
SERVICE_RESET_HEALTH = "reset_health"
SERVICE_SET_MANUAL_INHIBIT = "set_manual_inhibit"
