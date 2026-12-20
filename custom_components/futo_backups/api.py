"""Small async client for the FUTO Backups cloud API.

Auth model (read from github.com/futo-org/backups, packages/yucca-api):
- Personal API tokens (`fbt_...`, FUTO Backups 1.45.0+) go in an
  `Authorization: Bearer` header. They have scopes; a route the token has no
  scope for answers 403. They are not sessions, so logout does not apply.
- Otherwise the API reads a session token from the `yucca-access-token` cookie.
  A long-lived "device" session is created with the OIDC device flow:
  POST /auth/oidc/device/authorize -> user code + verification URL,
  POST /auth/oidc/device/token     -> poll until status=success + accessToken.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Any

import aiohttp

from .const import ACCESS_TOKEN_COOKIE, API_BASE, API_TOKEN_PREFIX

REQUEST_TIMEOUT = aiohttp.ClientTimeout(total=30)


class FutoBackupsError(Exception):
    """Generic API error."""


class FutoBackupsAuthError(FutoBackupsError):
    """The token is missing, invalid, expired or revoked."""


class FutoBackupsScopeError(FutoBackupsAuthError):
    """HTTP 403: the token is valid but may not use this endpoint."""


def is_api_token(token: str | None) -> bool:
    """Return True for a personal API token (as opposed to a session token)."""
    return bool(token) and token.startswith(API_TOKEN_PREFIX)


@dataclass(slots=True)
class DeviceCode:
    """Start of an OIDC device flow."""

    device_code: str
    user_code: str
    verification_uri: str
    verification_uri_complete: str
    expires_in: int
    interval: int


@dataclass(slots=True)
class DevicePoll:
    """One poll result of an OIDC device flow."""

    status: str  # pending | slow_down | success | failure
    access_token: str | None = None
    user_id: str | None = None
    reason: str | None = None


class FutoBackupsApi:
    """FUTO Backups cloud API client."""

    def __init__(self, session: aiohttp.ClientSession, access_token: str | None = None) -> None:
        self._session = session
        self._token = access_token

    @property
    def uses_api_token(self) -> bool:
        return is_api_token(self._token)

    def _auth_headers(self) -> dict[str, str]:
        if not self._token:
            raise FutoBackupsAuthError("No access token")
        if self.uses_api_token:
            return {"Authorization": f"Bearer {self._token}"}
        return {"Cookie": f"{ACCESS_TOKEN_COOKIE}={self._token}"}

    async def _request(self, method: str, path: str, *, auth: bool = True, **kwargs: Any) -> Any:
        headers = kwargs.pop("headers", {})
        headers.setdefault("Accept", "application/json")
        if auth:
            headers.update(self._auth_headers())
        try:
            async with self._session.request(
                method, f"{API_BASE}{path}", headers=headers, timeout=REQUEST_TIMEOUT, **kwargs
            ) as resp:
                if resp.status == 401:
                    raise FutoBackupsAuthError(f"HTTP 401: {await _message(resp)}")
                if resp.status == 403:
                    raise FutoBackupsScopeError(f"HTTP 403: {await _message(resp)}")
                if resp.status >= 400:
                    text = await resp.text()
                    raise FutoBackupsError(f"HTTP {resp.status}: {text[:200]}")
                if resp.status == 204:
                    return None
                return await resp.json(content_type=None)
        except (aiohttp.ClientError, asyncio.TimeoutError) as err:
            raise FutoBackupsError(f"Connection error: {err}") from err

    async def start_device_flow(self) -> DeviceCode:
        data = await self._request("POST", "/auth/oidc/device/authorize", auth=False)
        return DeviceCode(
            device_code=data["deviceCode"],
            user_code=data["userCode"],
            verification_uri=data["verificationUri"],
            verification_uri_complete=data.get("verificationUriComplete") or data["verificationUri"],
            expires_in=int(data.get("expiresIn", 600)),
            interval=int(data.get("interval", 5)),
        )

    async def poll_device_flow(self, device_code: str) -> DevicePoll:
        data = await self._request(
            "POST", "/auth/oidc/device/token", auth=False, json={"deviceCode": device_code}
        )
        return DevicePoll(
            status=str(data.get("status", "failure")).lower(),
            access_token=data.get("accessToken"),
            user_id=data.get("userId"),
            reason=data.get("reason"),
        )

    async def logout(self) -> None:
        """Delete this session at FUTO (GET /auth/logout).

        The server deletes the session row, clears the cookie and answers with a
        redirect to the OIDC end-session page. That redirect is for browsers, so
        do not follow it. 401 means the session is already gone.

        API tokens are not sessions (FUTO answers 403). Revoke them on the
        FUTO API tokens page instead.
        """
        if not self._token or self.uses_api_token:
            return
        try:
            async with self._session.get(
                f"{API_BASE}/auth/logout",
                headers={"Cookie": f"{ACCESS_TOKEN_COOKIE}={self._token}"},
                allow_redirects=False,
                timeout=REQUEST_TIMEOUT,
            ) as resp:
                if resp.status in (401, 403):
                    return
                if resp.status >= 400:
                    raise FutoBackupsError(f"Logout failed: HTTP {resp.status}")
        except (aiohttp.ClientError, asyncio.TimeoutError) as err:
            raise FutoBackupsError(f"Connection error: {err}") from err

    async def get_account(self) -> dict[str, Any]:
        """GET /auth. An API token needs the account:read scope."""
        return dict(await self._request("GET", "/auth"))

    async def get_repositories(self) -> list[dict[str, Any]]:
        """GET /repository. An API token needs the repositories:read scope."""
        data = await self._request("GET", "/repository")
        return list(data.get("repositories", []))


async def _message(resp: aiohttp.ClientResponse) -> str:
    """Return the `message` of a FUTO error body, or a short raw body."""
    try:
        data = await resp.json(content_type=None)
    except (ValueError, aiohttp.ClientError):
        return (await resp.text())[:200]
    if isinstance(data, dict) and data.get("message"):
        return str(data["message"])[:200]
    return str(data)[:200]
