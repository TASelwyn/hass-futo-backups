"""Constants for the FUTO Backups integration."""

from __future__ import annotations

from datetime import timedelta
from typing import Final

DOMAIN: Final = "futo_backups"

API_BASE: Final = "https://backups.futo.cloud/api"
ACCESS_TOKEN_COOKIE: Final = "yucca-access-token"
# Personal API tokens (FUTO Backups 1.45.0+) start with this prefix and go in
# an "Authorization: Bearer" header. Session tokens go in the cookie above.
API_TOKEN_PREFIX: Final = "fbt_"
API_TOKENS_URL: Final = "https://backups.futo.cloud/dashboard/api-tokens"
# Scope the integration needs. "account:read" is optional (gives the account id).
REQUIRED_SCOPE: Final = "repositories:read"

CONF_ACCESS_TOKEN: Final = "access_token"
CONF_API_TOKEN: Final = "api_token"
CONF_AUTH_TYPE: Final = "auth_type"
CONF_USER_ID: Final = "user_id"

AUTH_TYPE_DEVICE: Final = "device"
AUTH_TYPE_API_TOKEN: Final = "api_token"
CONF_SCAN_INTERVAL: Final = "scan_interval"

DEFAULT_SCAN_INTERVAL: Final = 300  # seconds
MIN_SCAN_INTERVAL: Final = 60
DEFAULT_UPDATE_INTERVAL: Final = timedelta(seconds=DEFAULT_SCAN_INTERVAL)

# Values of metrics.lastBackupStatus (FUTO BackupStatus enum, minus "skipped").
BACKUP_STATUSES: Final = ["complete", "warn", "failed", "cancelled", "incomplete"]
PROBLEM_STATUSES: Final = {"failed", "cancelled", "incomplete"}
