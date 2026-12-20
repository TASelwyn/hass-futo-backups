"""Data update coordinator for FUTO Backups."""

from __future__ import annotations

import logging
from datetime import timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import FutoBackupsApi, FutoBackupsAuthError, FutoBackupsError
from .const import CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL, DOMAIN

_LOGGER = logging.getLogger(__name__)

type FutoBackupsConfigEntry = ConfigEntry[FutoBackupsCoordinator]


class FutoBackupsCoordinator(DataUpdateCoordinator[dict[str, dict[str, Any]]]):
    """Polls /api/repository. Data is keyed by repository id."""

    config_entry: FutoBackupsConfigEntry

    def __init__(self, hass: HomeAssistant, entry: FutoBackupsConfigEntry, api: FutoBackupsApi) -> None:
        interval = int(entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL))
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=timedelta(seconds=interval),
        )
        self.api = api

    async def _async_update_data(self) -> dict[str, dict[str, Any]]:
        try:
            repos = await self.api.get_repositories()
        except FutoBackupsAuthError as err:
            # 401: token revoked or expired. 403: API token lacks repositories:read.
            raise ConfigEntryAuthFailed(f"FUTO Backups token is no longer valid: {err}") from err
        except FutoBackupsError as err:
            raise UpdateFailed(str(err)) from err
        return {repo["id"]: repo for repo in repos if "id" in repo}
