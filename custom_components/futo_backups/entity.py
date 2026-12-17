"""Base entity: one HA device per FUTO Backups repository."""

from __future__ import annotations

from typing import Any

from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import FutoBackupsCoordinator


class FutoBackupsEntity(CoordinatorEntity[FutoBackupsCoordinator]):
    """Entity bound to one repository."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: FutoBackupsCoordinator, repo_id: str, key: str) -> None:
        super().__init__(coordinator)
        self.repo_id = repo_id
        self._attr_unique_id = f"{repo_id}_{key}"
        self._attr_translation_key = key
        repo = coordinator.data[repo_id]
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, repo_id)},
            name=f"FUTO Backups {repo.get('name') or repo_id[:8]}",
            manufacturer="FUTO",
            model=f"Repository ({repo.get('connectionType') or 'unknown'})",
            entry_type=DeviceEntryType.SERVICE,
            configuration_url="https://backups.futo.cloud/",
        )

    @property
    def repo(self) -> dict[str, Any]:
        return self.coordinator.data.get(self.repo_id, {})

    @property
    def metrics(self) -> dict[str, Any]:
        return self.repo.get("metrics") or {}

    @property
    def meter(self) -> dict[str, Any]:
        return self.repo.get("meter") or {}

    @property
    def available(self) -> bool:
        return super().available and self.repo_id in self.coordinator.data
