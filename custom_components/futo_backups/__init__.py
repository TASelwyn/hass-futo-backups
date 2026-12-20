"""FUTO Backups integration for Home Assistant."""

from __future__ import annotations

import logging

from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import FutoBackupsApi, FutoBackupsError, is_api_token
from .const import (
    API_TOKENS_URL,
    AUTH_TYPE_API_TOKEN,
    AUTH_TYPE_DEVICE,
    CONF_ACCESS_TOKEN,
    CONF_AUTH_TYPE,
)
from .coordinator import FutoBackupsConfigEntry, FutoBackupsCoordinator

_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[Platform] = [Platform.BINARY_SENSOR, Platform.SENSOR]


async def async_migrate_entry(hass: HomeAssistant, entry: FutoBackupsConfigEntry) -> bool:
    """Migrate old config entries."""
    if entry.version > 1:
        # Downgrade from a future version that this code does not know.
        return False

    if entry.minor_version < 2:
        # 1.2: record how the entry signs in. 1.1 entries all used the device flow.
        auth_type = (
            AUTH_TYPE_API_TOKEN if is_api_token(entry.data.get(CONF_ACCESS_TOKEN)) else AUTH_TYPE_DEVICE
        )
        hass.config_entries.async_update_entry(
            entry, data={**entry.data, CONF_AUTH_TYPE: auth_type}, minor_version=2
        )
        _LOGGER.debug("Migrated FUTO Backups entry to 1.2 (auth_type=%s)", auth_type)

    return True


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
    """Log the FUTO session out when the integration is removed.

    An API token is not a session. FUTO has no endpoint that lets a token
    revoke itself, so the user revokes it on the FUTO API tokens page.
    """
    api = FutoBackupsApi(async_get_clientsession(hass), entry.data.get(CONF_ACCESS_TOKEN))
    if api.uses_api_token:
        _LOGGER.info("FUTO Backups removed. Revoke its API token at %s", API_TOKENS_URL)
        return
    try:
        await api.logout()
    except FutoBackupsError as err:
        # Removal must not fail because FUTO is unreachable.
        _LOGGER.warning("Could not log out of FUTO Backups: %s", err)
