"""Services for Multi2Zone Heating."""

from __future__ import annotations

import voluptuous as vol
from homeassistant.core import HomeAssistant, ServiceCall

from .const import (
    DOMAIN,
    SERVICE_RECONCILE,
    SERVICE_RESET_HEALTH,
    SERVICE_SET_MANUAL_INHIBIT,
)

ATTR_ENTRY_ID = "entry_id"
ATTR_ROOM_ID = "room_id"
ATTR_INHIBIT = "inhibit"

SERVICE_RECONCILE_SCHEMA = vol.Schema({vol.Optional(ATTR_ENTRY_ID): str})
SERVICE_RESET_HEALTH_SCHEMA = vol.Schema(
    {vol.Optional(ATTR_ENTRY_ID): str, vol.Optional(ATTR_ROOM_ID): str}
)
SERVICE_SET_MANUAL_INHIBIT_SCHEMA = vol.Schema(
    {
        vol.Optional(ATTR_ENTRY_ID): str,
        vol.Required(ATTR_ROOM_ID): str,
        vol.Required(ATTR_INHIBIT): bool,
    }
)


def _coordinators(hass: HomeAssistant, entry_id: str | None):
    data = hass.data.get(DOMAIN, {})
    if entry_id:
        coordinator = data.get(entry_id)
        return [coordinator] if coordinator else []
    return list(data.values())


async def async_register_services(hass: HomeAssistant) -> None:
    if hass.services.has_service(DOMAIN, SERVICE_RECONCILE):
        return

    async def async_reconcile(call: ServiceCall) -> None:
        for coordinator in _coordinators(hass, call.data.get(ATTR_ENTRY_ID)):
            await coordinator.async_refresh()

    async def async_reset_health(call: ServiceCall) -> None:
        room_id = call.data.get(ATTR_ROOM_ID)
        for coordinator in _coordinators(hass, call.data.get(ATTR_ENTRY_ID)):
            coordinator.reset_health(room_id)
            await coordinator.async_refresh()

    async def async_set_manual_inhibit(call: ServiceCall) -> None:
        room_id = call.data[ATTR_ROOM_ID]
        inhibit = call.data[ATTR_INHIBIT]
        for coordinator in _coordinators(hass, call.data.get(ATTR_ENTRY_ID)):
            coordinator.set_manual_inhibit(room_id, inhibit)

    hass.services.async_register(
        DOMAIN,
        SERVICE_RECONCILE,
        async_reconcile,
        schema=SERVICE_RECONCILE_SCHEMA,
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_RESET_HEALTH,
        async_reset_health,
        schema=SERVICE_RESET_HEALTH_SCHEMA,
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_SET_MANUAL_INHIBIT,
        async_set_manual_inhibit,
        schema=SERVICE_SET_MANUAL_INHIBIT_SCHEMA,
    )
