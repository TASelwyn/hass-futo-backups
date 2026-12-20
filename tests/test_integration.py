"""Tests for the FUTO Backups integration (pytest-homeassistant-custom-component)."""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant import config_entries
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.futo_backups.const import DOMAIN

API = "https://backups.futo.cloud/api"
REPO = {
    "id": "00000000-0000-4000-8000-000000000001",
    "userId": "user-1",
    "worm": False,
    "name": "Immich",
    "siteCode": "site-a",
    "storageClusterCode": "site-a-cluster",
    "connectionId": "conn-1",
    "connectionType": "immich",
    "metrics": {
        "sizeBytes": 88489976765,
        "lastStarted": "2026-12-17T17:58:25.753+00:00",
        "lastBackup": "2026-12-17T17:58:38.554+00:00",
        "lastBackupStatus": "complete",
        "lastBackupDuration": 12813,
    },
    "meter": {"sizeBytes": 88508571648, "objectCount": 5054, "lastUpdated": "2026-12-17T18:00:04.912+00:00"},
    "schedule": None,
}


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    yield


@pytest.fixture(autouse=True)
def fast_sleep():
    with patch("custom_components.futo_backups.config_flow.asyncio.sleep", AsyncMock()):
        yield


def _device_start(aioclient_mock):
    aioclient_mock.post(
        f"{API}/auth/oidc/device/authorize",
        json={
            "deviceCode": "dc",
            "userCode": "ABCD-EFGH",
            "verificationUri": "https://accounts.futo.cloud/device",
            "verificationUriComplete": "https://accounts.futo.cloud/device?user_code=ABCD-EFGH",
            "expiresIn": 600,
            "interval": 5,
        },
    )


async def test_config_flow_success(hass: HomeAssistant, aioclient_mock) -> None:
    _device_start(aioclient_mock)
    aioclient_mock.post(
        f"{API}/auth/oidc/device/token",
        json={"status": "SUCCESS", "accessToken": "tok", "userId": "user-1"},
    )
    aioclient_mock.get(f"{API}/repository", json={"repositories": [REPO]})

    approved = asyncio.Event()

    async def _sleep(_seconds):
        await approved.wait()

    with patch("custom_components.futo_backups.config_flow.asyncio.sleep", _sleep):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        assert result["type"] is FlowResultType.MENU
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {"next_step_id": "login"})
        assert result["type"] is FlowResultType.SHOW_PROGRESS
        assert result["description_placeholders"]["code"] == "ABCD-EFGH"
        assert "user_code=ABCD-EFGH" in result["description_placeholders"]["url"]
        approved.set()
        await hass.async_block_till_done()

    result = await hass.config_entries.flow.async_configure(result["flow_id"])
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {"access_token": "tok", "user_id": "user-1", "auth_type": "device"}
    assert result["result"].unique_id == "user-1"
    # The poll must send the device code.
    token_calls = [c for c in aioclient_mock.mock_calls if str(c[1]).endswith("/device/token")]
    assert token_calls and token_calls[0][2] == {"deviceCode": "dc"}


async def test_config_flow_denied(hass: HomeAssistant, aioclient_mock) -> None:
    _device_start(aioclient_mock)
    aioclient_mock.post(
        f"{API}/auth/oidc/device/token", json={"status": "FAILURE", "reason": "ACCESS_DENIED"}
    )
    answered = asyncio.Event()

    async def _sleep(_seconds):
        await answered.wait()

    with patch("custom_components.futo_backups.config_flow.asyncio.sleep", _sleep):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {"next_step_id": "login"})
        assert result["type"] is FlowResultType.SHOW_PROGRESS
        answered.set()
        await hass.async_block_till_done()

    result = await hass.config_entries.flow.async_configure(result["flow_id"])
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "access_denied"


async def test_setup_and_states(hass: HomeAssistant, aioclient_mock) -> None:
    aioclient_mock.get(f"{API}/repository", json={"repositories": [REPO]})
    entry = MockConfigEntry(domain=DOMAIN, unique_id="user-1", data={"access_token": "tok", "user_id": "user-1"})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED

    # Cookie auth header is sent.
    assert aioclient_mock.mock_calls[0][3]["Cookie"] == "yucca-access-token=tok"

    states = {s.entity_id: s for s in hass.states.async_all() if "futo" in s.entity_id}
    for eid, st in sorted(states.items()):
        print(eid, st.state, st.attributes.get("unit_of_measurement"))

    assert states["sensor.futo_backups_immich_last_backup_status"].state == "complete"
    assert states["sensor.futo_backups_immich_last_backup"].state == "2026-12-17T17:58:38+00:00"
    assert states["sensor.futo_backups_immich_object_count"].state == "5054"
    assert float(states["sensor.futo_backups_immich_backup_size"].state) == pytest.approx(88.49, abs=0.01)
    assert float(states["sensor.futo_backups_immich_last_backup_duration"].state) == pytest.approx(12.813)
    assert states["binary_sensor.futo_backups_immich_backup_problem"].state == "off"
    assert states["binary_sensor.futo_backups_immich_backup_running"].state == "off"
    assert states["binary_sensor.futo_backups_immich_schedule_paused"].state == "unknown"


async def test_failed_backup_is_problem(hass: HomeAssistant, aioclient_mock) -> None:
    repo = {**REPO, "metrics": {**REPO["metrics"], "lastBackupStatus": "failed"}}
    aioclient_mock.get(f"{API}/repository", json={"repositories": [repo]})
    entry = MockConfigEntry(domain=DOMAIN, unique_id="user-1", data={"access_token": "tok", "user_id": "user-1"})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get("binary_sensor.futo_backups_immich_backup_problem").state == "on"


async def test_auth_failure_starts_reauth(hass: HomeAssistant, aioclient_mock) -> None:
    aioclient_mock.get(f"{API}/repository", status=401, json={"message": "Invalid access token"})
    entry = MockConfigEntry(domain=DOMAIN, unique_id="user-1", data={"access_token": "bad", "user_id": "user-1"})
    entry.add_to_hass(hass)
    assert not await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.SETUP_ERROR
    flows = hass.config_entries.flow.async_progress()
    assert any(f["context"]["source"] == config_entries.SOURCE_REAUTH for f in flows)


async def test_remove_entry_logs_out(hass: HomeAssistant, aioclient_mock) -> None:
    aioclient_mock.get(f"{API}/repository", json={"repositories": [REPO]})
    aioclient_mock.get(f"{API}/auth/logout", status=302, headers={"Location": "https://accounts.futo.cloud/logout"})
    entry = MockConfigEntry(domain=DOMAIN, unique_id="user-1", data={"access_token": "tok", "user_id": "user-1"})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()

    logout = [c for c in aioclient_mock.mock_calls if str(c[1]).endswith("/auth/logout")]
    assert len(logout) == 1
    assert logout[0][3]["Cookie"] == "yucca-access-token=tok"


async def test_remove_entry_survives_logout_error(hass: HomeAssistant, aioclient_mock) -> None:
    aioclient_mock.get(f"{API}/repository", json={"repositories": [REPO]})
    aioclient_mock.get(f"{API}/auth/logout", status=500)
    entry = MockConfigEntry(domain=DOMAIN, unique_id="user-1", data={"access_token": "tok", "user_id": "user-1"})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    assert hass.config_entries.async_get_entry(entry.entry_id) is None


# --- API tokens (FUTO Backups 1.45.0+) ---------------------------------------

TOKEN = "fbt_" + "ab" * 32
OTHER_TOKEN = "fbt_" + "cd" * 32


async def _start_api_token_flow(hass: HomeAssistant, source: str = config_entries.SOURCE_USER, **ctx):
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": source, **ctx})
    assert result["type"] is FlowResultType.MENU
    assert result["menu_options"] == ["api_token", "login"]
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"next_step_id": "api_token"})
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "api_token"
    return result


async def test_api_token_flow_success(hass: HomeAssistant, aioclient_mock) -> None:
    aioclient_mock.get(f"{API}/repository", json={"repositories": [REPO]})
    aioclient_mock.get(f"{API}/auth", json={"id": "user-1", "scopes": ["repositories:read", "account:read"]})
    result = await _start_api_token_flow(hass)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"api_token": f"  {TOKEN} "})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {"access_token": TOKEN, "user_id": "user-1", "auth_type": "api_token"}
    assert result["result"].unique_id == "user-1"
    # Bearer header, no cookie.
    for call in aioclient_mock.mock_calls:
        assert call[3]["Authorization"] == f"Bearer {TOKEN}"
        assert "Cookie" not in call[3]


async def test_api_token_without_account_scope_uses_repo_user(hass: HomeAssistant, aioclient_mock) -> None:
    aioclient_mock.get(f"{API}/repository", json={"repositories": [REPO]})
    aioclient_mock.get(f"{API}/auth", status=403, json={"message": "API token is missing the 'account:read' scope"})
    result = await _start_api_token_flow(hass)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"api_token": TOKEN})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["result"].unique_id == "user-1"


@pytest.mark.parametrize(
    ("token", "repo_kwargs", "auth_kwargs", "error"),
    [
        ("not-a-token", None, None, "invalid_token_format"),
        (TOKEN, {"status": 401, "json": {"message": "Invalid API token"}}, None, "invalid_auth"),
        (TOKEN, {"status": 403, "json": {"message": "missing scope"}}, None, "missing_scope"),
        (TOKEN, {"status": 500, "text": "boom"}, None, "cannot_connect"),
        (TOKEN, {"json": {"repositories": []}}, {"status": 403, "json": {}}, "account_id_unknown"),
    ],
)
async def test_api_token_flow_errors(
    hass: HomeAssistant, aioclient_mock, token, repo_kwargs, auth_kwargs, error
) -> None:
    if repo_kwargs:
        aioclient_mock.get(f"{API}/repository", **repo_kwargs)
    if auth_kwargs:
        aioclient_mock.get(f"{API}/auth", **auth_kwargs)
    result = await _start_api_token_flow(hass)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"api_token": token})
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": error}

    # The form recovers after a good token.
    aioclient_mock.clear_requests()
    aioclient_mock.get(f"{API}/repository", json={"repositories": [REPO]})
    aioclient_mock.get(f"{API}/auth", json={"id": "user-1"})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"api_token": TOKEN})
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_migrate_v1_1_entry(hass: HomeAssistant, aioclient_mock) -> None:
    aioclient_mock.get(f"{API}/repository", json={"repositories": [REPO]})
    entry = MockConfigEntry(
        domain=DOMAIN, version=1, minor_version=1, unique_id="user-1",
        data={"access_token": "tok", "user_id": "user-1"},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    assert entry.minor_version == 2
    assert entry.data["auth_type"] == "device"


async def test_setup_with_api_token(hass: HomeAssistant, aioclient_mock) -> None:
    aioclient_mock.get(f"{API}/repository", json={"repositories": [REPO]})
    entry = MockConfigEntry(
        domain=DOMAIN, version=1, minor_version=2, unique_id="user-1",
        data={"access_token": TOKEN, "user_id": "user-1", "auth_type": "api_token"},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    assert aioclient_mock.mock_calls[0][3]["Authorization"] == f"Bearer {TOKEN}"
    assert hass.states.get("sensor.futo_backups_immich_last_backup_status").state == "complete"

    # Removing the entry must not call logout for an API token.
    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    assert not [c for c in aioclient_mock.mock_calls if str(c[1]).endswith("/auth/logout")]


async def test_api_token_missing_scope_starts_reauth(hass: HomeAssistant, aioclient_mock) -> None:
    aioclient_mock.get(f"{API}/repository", status=403, json={"message": "missing scope"})
    entry = MockConfigEntry(
        domain=DOMAIN, version=1, minor_version=2, unique_id="user-1",
        data={"access_token": TOKEN, "user_id": "user-1", "auth_type": "api_token"},
    )
    entry.add_to_hass(hass)
    assert not await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    flows = hass.config_entries.flow.async_progress()
    assert any(f["context"]["source"] == config_entries.SOURCE_REAUTH for f in flows)


async def test_reconfigure_device_to_api_token_logs_out_session(hass: HomeAssistant, aioclient_mock) -> None:
    aioclient_mock.get(f"{API}/repository", json={"repositories": [REPO]})
    aioclient_mock.get(f"{API}/auth/logout", status=302, headers={"Location": "https://accounts.futo.cloud/logout"})
    aioclient_mock.get(f"{API}/auth", json={"id": "user-1"})
    entry = MockConfigEntry(
        domain=DOMAIN, version=1, minor_version=2, unique_id="user-1",
        data={"access_token": "tok", "user_id": "user-1", "auth_type": "device"},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    result = await entry.start_reconfigure_flow(hass)
    assert result["type"] is FlowResultType.MENU
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"next_step_id": "api_token"})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"api_token": TOKEN})
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert entry.data == {"access_token": TOKEN, "user_id": "user-1", "auth_type": "api_token"}

    logout = [c for c in aioclient_mock.mock_calls if str(c[1]).endswith("/auth/logout")]
    assert len(logout) == 1
    assert logout[0][3]["Cookie"] == "yucca-access-token=tok"


async def test_reconfigure_wrong_account(hass: HomeAssistant, aioclient_mock) -> None:
    aioclient_mock.get(f"{API}/repository", json={"repositories": [REPO]})
    aioclient_mock.get(f"{API}/auth", json={"id": "user-2"})
    entry = MockConfigEntry(
        domain=DOMAIN, version=1, minor_version=2, unique_id="user-1",
        data={"access_token": "tok", "user_id": "user-1", "auth_type": "device"},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    result = await entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"next_step_id": "api_token"})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"api_token": OTHER_TOKEN})
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "wrong_account"
    assert entry.data["access_token"] == "tok"
