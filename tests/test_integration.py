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
        assert result["type"] is FlowResultType.SHOW_PROGRESS
        assert result["description_placeholders"]["code"] == "ABCD-EFGH"
        assert "user_code=ABCD-EFGH" in result["description_placeholders"]["url"]
        approved.set()
        await hass.async_block_till_done()

    result = await hass.config_entries.flow.async_configure(result["flow_id"])
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {"access_token": "tok", "user_id": "user-1"}
    assert result["result"].unique_id == "user-1"
    # The poll must send the device code.
    token_calls = [c for c in aioclient_mock.mock_calls if str(c[1]).endswith("/device/token")]
    assert token_calls and token_calls[0][2] == {"deviceCode": "dc"}


async def test_config_flow_denied(hass: HomeAssistant, aioclient_mock) -> None:
    _device_start(aioclient_mock)
    aioclient_mock.post(
        f"{API}/auth/oidc/device/token", json={"status": "FAILURE", "reason": "ACCESS_DENIED"}
    )
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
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
