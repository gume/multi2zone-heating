"""Multi2Zone Heating - aggregate room demand to circuits and one boiler.

The module intentionally keeps Home Assistant imports inside functions.  That
lets the pure control model (``models`` and ``engine``) be imported and tested
without a Home Assistant installation.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from .const import DOMAIN, PLATFORMS, VERSION

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant


async def async_setup(hass: "HomeAssistant", config: dict) -> bool:
    """Set up the integration from YAML (only services are global)."""

    from .services import async_register_services
    from .websocket_api import async_register_websocket_api

    await async_register_services(hass)
    async_register_websocket_api(hass)
    return True


async def async_setup_entry(hass: "HomeAssistant", entry: "ConfigEntry") -> bool:
    """Set up a Multi2Zone system from a config entry."""

    from homeassistant.helpers import device_registry as dr

    from .coordinator import Multi2ZoneCoordinator
    from .services import async_register_services
    from .websocket_api import async_register_websocket_api

    await async_register_services(hass)
    async_register_websocket_api(hass)

    coordinator = Multi2ZoneCoordinator(hass, entry)
    await coordinator.async_load_switches()
    await coordinator.async_config_entry_first_refresh()
    await coordinator.async_start()

    # Create the system device before the platforms so child devices can use
    # its registry id as ``via_device_id``.
    dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, entry.entry_id)},
        name=coordinator.config.name,
        manufacturer="Multi2Zone",
        model="Heating coordinator",
        sw_version=VERSION,
    )

    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    return True


async def async_unload_entry(hass: "HomeAssistant", entry: "ConfigEntry") -> bool:
    """Unload a config entry."""

    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        coordinator = hass.data.get(DOMAIN, {}).pop(entry.entry_id, None)
        if coordinator is not None:
            await coordinator.async_shutdown()
    return unloaded


async def _async_update_listener(hass: "HomeAssistant", entry: "ConfigEntry") -> None:
    """Reload the entry when options change."""

    await hass.config_entries.async_reload(entry.entry_id)


async def async_migrate_entry(hass: "HomeAssistant", entry: "ConfigEntry") -> bool:
    """Migrate older config entries.

    Before the first stable release the schema may change freely.  This hook is
    the single place where migrations will be added once the schema is frozen.
    """

    return True
