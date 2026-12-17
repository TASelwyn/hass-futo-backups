"""FUTO Backups integration for Home Assistant."""

from __future__ import annotations

import logging

from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import FutoBackupsApi, FutoBackupsError
from .const import CONF_ACCESS_TOKEN
from .coordinator import FutoBackupsConfigEntry, FutoBackupsCoordinator

_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[Platform] = [Platform.BINARY_SENSOR, Platform.SENSOR]


async def async_setup_entry(hass: HomeAssistant, entry: FutoBackupsConfigEntry) -> bool:
    """Set up FUTO Backups from a config entry."""
    api = FutoBackupsApi(async_get_clientsession(hass), entry.data[CONF_ACCESS_TOKEN])
    coordinator = FutoBackupsCoordinator(hass, entry, api)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_reload_on_options))
    return True


async def _async_reload_on_options(hass: HomeAssistant, entry: FutoBackupsConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: FutoBackupsConfigEntry) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_entry(hass: HomeAssistant, entry: FutoBackupsConfigEntry) -> None:
    """Log the FUTO session out when the integration is removed."""
    api = FutoBackupsApi(async_get_clientsession(hass), entry.data.get(CONF_ACCESS_TOKEN))
    try:
        await api.logout()
    except FutoBackupsError as err:
        # Removal must not fail because FUTO is unreachable.
        _LOGGER.warning("Could not log out of FUTO Backups: %s", err)
