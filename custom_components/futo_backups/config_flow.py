"""Config flow for FUTO Backups: personal API token or OIDC device-code login."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Mapping
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    SOURCE_REAUTH,
    SOURCE_RECONFIGURE,
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .api import (
    DeviceCode,
    FutoBackupsApi,
    FutoBackupsAuthError,
    FutoBackupsError,
    FutoBackupsScopeError,
    is_api_token,
)
from .const import (
    API_TOKENS_URL,
    AUTH_TYPE_API_TOKEN,
    AUTH_TYPE_DEVICE,
    CONF_ACCESS_TOKEN,
    CONF_API_TOKEN,
    CONF_AUTH_TYPE,
    CONF_SCAN_INTERVAL,
    CONF_USER_ID,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    MIN_SCAN_INTERVAL,
    REQUIRED_SCOPE,
)

_LOGGER = logging.getLogger(__name__)

AUTH_MENU = [AUTH_TYPE_API_TOKEN, "login"]

API_TOKEN_SCHEMA = vol.Schema(
    {vol.Required(CONF_API_TOKEN): TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))}
)


class DeviceFlowFailed(Exception):
    """Device login failed, expired or was denied."""


class FutoBackupsConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for FUTO Backups."""

    VERSION = 1
    # 1.2 adds CONF_AUTH_TYPE to the entry data.
    MINOR_VERSION = 2

    def __init__(self) -> None:
        self._device: DeviceCode | None = None
        self._login_task: asyncio.Task[tuple[str, str]] | None = None
        self._result: tuple[str, str] | None = None
        self._error: str | None = None

    # --- Entry points -------------------------------------------------------

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Let the user choose an API token or a device sign-in."""
        return self.async_show_menu(step_id="user", menu_options=AUTH_MENU)

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        """The token was revoked, expired or lost its scope."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        return self.async_show_menu(step_id="reauth_confirm", menu_options=AUTH_MENU)

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Change the sign-in method or replace the token of a working entry."""
        return self.async_show_menu(step_id="reconfigure", menu_options=AUTH_MENU)

    # --- API token ----------------------------------------------------------

    async def async_step_api_token(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for a personal API token and check it."""
        errors: dict[str, str] = {}
        if user_input is not None:
            token = user_input[CONF_API_TOKEN].strip()
            if not is_api_token(token):
                errors["base"] = "invalid_token_format"
            else:
                user_id, error = await self._validate_api_token(token)
                if error:
                    errors["base"] = error
                else:
                    assert user_id is not None
                    return await self._async_finish(token, user_id, AUTH_TYPE_API_TOKEN)

        return self.async_show_form(
            step_id="api_token",
            data_schema=API_TOKEN_SCHEMA,
            errors=errors,
            description_placeholders={"url": API_TOKENS_URL, "scope": REQUIRED_SCOPE},
        )

    async def _validate_api_token(self, token: str) -> tuple[str | None, str | None]:
        """Return (user_id, None) or (None, error key)."""
        api = FutoBackupsApi(async_get_clientsession(self.hass), token)
        try:
            repos = await api.get_repositories()
        except FutoBackupsScopeError:
            return None, "missing_scope"
        except FutoBackupsAuthError:
            return None, "invalid_auth"
        except FutoBackupsError as err:
            _LOGGER.warning("Could not check the FUTO API token: %s", err)
            return None, "cannot_connect"

        # The account id is the entry's unique id. GET /auth gives it if the
        # token also has account:read; else take it from any repository.
        try:
            account = await api.get_account()
        except FutoBackupsScopeError:
            account = {}
        except FutoBackupsError as err:
            _LOGGER.warning("Could not read the FUTO account: %s", err)
            return None, "cannot_connect"

        user_id = account.get("id") or next((r["userId"] for r in repos if r.get("userId")), None)
        if not user_id:
            return None, "account_id_unknown"
        return str(user_id), None

    # --- Device sign-in -----------------------------------------------------

    async def async_step_login(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Show the user code and wait until the user approves it."""
        api = FutoBackupsApi(async_get_clientsession(self.hass))

        if self._device is None:
            try:
                self._device = await api.start_device_flow()
            except FutoBackupsError as err:
                _LOGGER.warning("Could not start FUTO device login: %s", err)
                return self.async_abort(reason="cannot_connect")

        if self._login_task is None:
            self._login_task = self.hass.async_create_task(self._wait_for_login(api, self._device))

        if not self._login_task.done():
            return self.async_show_progress(
                step_id="login",
                progress_action="wait_for_device",
                description_placeholders={
                    "url": self._device.verification_uri_complete,
                    "code": self._device.user_code,
                },
                progress_task=self._login_task,
            )

        try:
            self._result = self._login_task.result()
        except DeviceFlowFailed as err:
            self._error = str(err) or "login_failed"
            return self.async_show_progress_done(next_step_id="login_failed")
        except Exception:  # noqa: BLE001
            _LOGGER.exception("Unexpected error during FUTO device login")
            self._error = "unknown"
            return self.async_show_progress_done(next_step_id="login_failed")

        return self.async_show_progress_done(next_step_id="finish")

    async def _wait_for_login(self, api: FutoBackupsApi, device: DeviceCode) -> tuple[str, str]:
        interval = max(device.interval, 2)
        deadline = time.monotonic() + device.expires_in
        while time.monotonic() < deadline:
            await asyncio.sleep(interval)
            try:
                poll = await api.poll_device_flow(device.device_code)
            except FutoBackupsError as err:
                _LOGGER.debug("Device poll error (will retry): %s", err)
                continue
            if poll.status == "pending":
                continue
            if poll.status == "slow_down":
                interval += 5
                continue
            if poll.status == "success" and poll.access_token and poll.user_id:
                return poll.access_token, poll.user_id
            _LOGGER.warning("FUTO device login failed: %s", poll.reason)
            raise DeviceFlowFailed((poll.reason or "login_failed").lower())
        raise DeviceFlowFailed("expired")

    async def async_step_login_failed(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        reason = self._error if self._error in {"expired", "access_denied"} else "login_failed"
        return self.async_abort(reason=reason)

    async def async_step_finish(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        assert self._result is not None
        token, user_id = self._result
        return await self._async_finish(token, user_id, AUTH_TYPE_DEVICE)

    # --- Shared -------------------------------------------------------------

    async def _async_finish(self, token: str, user_id: str, auth_type: str) -> ConfigFlowResult:
        await self.async_set_unique_id(user_id)
        data = {CONF_ACCESS_TOKEN: token, CONF_USER_ID: user_id, CONF_AUTH_TYPE: auth_type}

        if self.source in (SOURCE_REAUTH, SOURCE_RECONFIGURE):
            entry = (
                self._get_reauth_entry()
                if self.source == SOURCE_REAUTH
                else self._get_reconfigure_entry()
            )
            self._abort_if_unique_id_mismatch(reason="wrong_account")
            old_token = entry.data.get(CONF_ACCESS_TOKEN)
            if old_token and old_token != token and not is_api_token(old_token):
                await self._async_logout_old_session(old_token)
            return self.async_update_reload_and_abort(entry, data=data)

        self._abort_if_unique_id_configured()
        return self.async_create_entry(title="FUTO Backups", data=data)

    async def _async_logout_old_session(self, old_token: str) -> None:
        """Best effort: end the replaced device session at FUTO."""
        try:
            await FutoBackupsApi(async_get_clientsession(self.hass), old_token).logout()
        except FutoBackupsError as err:
            _LOGGER.warning("Could not log out the old FUTO session: %s", err)

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return FutoBackupsOptionsFlow()


class FutoBackupsOptionsFlow(OptionsFlow):
    """Polling interval option."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(data=user_input)

        current = self.config_entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_SCAN_INTERVAL, default=current): vol.All(
                        vol.Coerce(int), vol.Range(min=MIN_SCAN_INTERVAL, max=86400)
                    )
                }
            ),
        )
