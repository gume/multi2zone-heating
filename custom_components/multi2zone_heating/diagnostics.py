"""Diagnostics support for Multi2Zone Heating."""

from __future__ import annotations

from dataclasses import asdict, is_dataclass
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .const import DOMAIN


def serialize(value: Any) -> Any:
    if is_dataclass(value):
        return serialize(asdict(value))
    if isinstance(value, dict):
        return {str(key): serialize(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [serialize(item) for item in value]
    if hasattr(value, "value"):
        return value.value
    return value


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: ConfigEntry
) -> dict[str, Any]:
    coordinator = hass.data.get(DOMAIN, {}).get(entry.entry_id)
    if coordinator is None:
        return {"entry": dict(entry.data), "options": dict(entry.options)}

    return {
        "entry": dict(entry.data),
        "options": dict(entry.options),
        "config": serialize(coordinator.config),
        "decision": serialize(coordinator.data) if coordinator.data else None,
        "state": serialize(coordinator.state),
        "room_enabled": dict(coordinator.room_enabled),
        "manual_inhibit": dict(coordinator.manual_inhibit),
        "health_faults": dict(coordinator._health_faults),
        "keep_alive": {
            "enabled": coordinator.options.keep_alive_enabled,
            "interval": coordinator.options.keep_alive_interval,
            "targets": coordinator.options.keep_alive_targets,
        },
    }
