"""Small async client for the FUTO Backups cloud API.

Auth model (read from github.com/futo-org/backups, packages/yucca-api):
- The API reads a session token from the `yucca-access-token` cookie.
- A long-lived "device" session is created with the OIDC device flow:
  POST /auth/oidc/device/authorize -> user code + verification URL,
  POST /auth/oidc/device/token     -> poll until status=success + accessToken.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Any

import aiohttp

from .const import ACCESS_TOKEN_COOKIE, API_BASE

REQUEST_TIMEOUT = aiohttp.ClientTimeout(total=30)


class FutoBackupsError(Exception):
    """Generic API error."""


class FutoBackupsAuthError(FutoBackupsError):
    """The token is missing, invalid or revoked."""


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

    async def _request(self, method: str, path: str, *, auth: bool = True, **kwargs: Any) -> Any:
        headers = kwargs.pop("headers", {})
        headers.setdefault("Accept", "application/json")
        if auth:
            if not self._token:
                raise FutoBackupsAuthError("No access token")
            headers["Cookie"] = f"{ACCESS_TOKEN_COOKIE}={self._token}"
        try:
            async with self._session.request(
                method, f"{API_BASE}{path}", headers=headers, timeout=REQUEST_TIMEOUT, **kwargs
            ) as resp:
                if resp.status in (401, 403):
                    raise FutoBackupsAuthError(f"HTTP {resp.status}")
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
        """
        if not self._token:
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

    async def get_repositories(self) -> list[dict[str, Any]]:
        data = await self._request("GET", "/repository")
        return list(data.get("repositories", []))
