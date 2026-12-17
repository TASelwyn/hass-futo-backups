"""Constants for the FUTO Backups integration."""

from __future__ import annotations

from datetime import timedelta
from typing import Final

DOMAIN: Final = "futo_backups"

API_BASE: Final = "https://backups.futo.cloud/api"
ACCESS_TOKEN_COOKIE: Final = "yucca-access-token"

CONF_ACCESS_TOKEN: Final = "access_token"
CONF_USER_ID: Final = "user_id"
CONF_SCAN_INTERVAL: Final = "scan_interval"

DEFAULT_SCAN_INTERVAL: Final = 300  # seconds
MIN_SCAN_INTERVAL: Final = 60
DEFAULT_UPDATE_INTERVAL: Final = timedelta(seconds=DEFAULT_SCAN_INTERVAL)

# Values of metrics.lastBackupStatus (FUTO BackupStatus enum, minus "skipped").
BACKUP_STATUSES: Final = ["complete", "warn", "failed", "cancelled", "incomplete"]
PROBLEM_STATUSES: Final = {"failed", "cancelled", "incomplete"}
