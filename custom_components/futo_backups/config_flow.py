"""Config flow for FUTO Backups: OIDC device-code login."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Mapping
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    SOURCE_REAUTH,
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import DeviceCode, FutoBackupsApi, FutoBackupsError
from .const import (
    CONF_ACCESS_TOKEN,
    CONF_SCAN_INTERVAL,
    CONF_USER_ID,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    MIN_SCAN_INTERVAL,
)

_LOGGER = logging.getLogger(__name__)


class DeviceFlowFailed(Exception):
    """Device login failed, expired or was denied."""


class FutoBackupsConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for FUTO Backups."""

    VERSION = 1

    def __init__(self) -> None:
        self._device: DeviceCode | None = None
        self._login_task: asyncio.Task[tuple[str, str]] | None = None
        self._result: tuple[str, str] | None = None
        self._error: str | None = None

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Start the device login."""
        return await self.async_step_login()

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        """Session was revoked or expired."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is None:
            return self.async_show_form(step_id="reauth_confirm")
        return await self.async_step_login()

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
        await self.async_set_unique_id(user_id)
        data = {CONF_ACCESS_TOKEN: token, CONF_USER_ID: user_id}

        if self.source == SOURCE_REAUTH:
            self._abort_if_unique_id_mismatch(reason="wrong_account")
            return self.async_update_reload_and_abort(self._get_reauth_entry(), data=data)

        self._abort_if_unique_id_configured()
        return self.async_create_entry(title="FUTO Backups", data=data)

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
