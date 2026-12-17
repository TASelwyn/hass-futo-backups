"""Binary sensors for FUTO Backups repositories."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .const import PROBLEM_STATUSES
from .coordinator import FutoBackupsConfigEntry, FutoBackupsCoordinator
from .entity import FutoBackupsEntity


def _running(e: FutoBackupsEntity) -> bool:
    started = dt_util.parse_datetime(e.metrics.get("lastStarted") or "")
    finished = dt_util.parse_datetime(e.metrics.get("lastBackup") or "")
    if started is None:
        return False
    return finished is None or started > finished


def _problem(e: FutoBackupsEntity) -> bool:
    schedule = e.repo.get("schedule") or {}
    if schedule.get("overdueSince"):
        return True
    if _running(e):
        return False
    return e.metrics.get("lastBackupStatus") in PROBLEM_STATUSES


@dataclass(frozen=True, kw_only=True)
class FutoBinaryDescription(BinarySensorEntityDescription):
    value_fn: Callable[[FutoBackupsEntity], bool | None]
    attrs_fn: Callable[[FutoBackupsEntity], dict[str, Any]] | None = None


BINARY_SENSORS: tuple[FutoBinaryDescription, ...] = (
    FutoBinaryDescription(
        key="problem",
        device_class=BinarySensorDeviceClass.PROBLEM,
        value_fn=_problem,
        attrs_fn=lambda e: {
            "last_backup_status": e.metrics.get("lastBackupStatus"),
            "overdue_since": (e.repo.get("schedule") or {}).get("overdueSince"),
        },
    ),
    FutoBinaryDescription(
        key="running",
        device_class=BinarySensorDeviceClass.RUNNING,
        value_fn=_running,
    ),
    FutoBinaryDescription(
        key="schedule_paused",
        entity_category=EntityCategory.DIAGNOSTIC,
        # Null until the client reports its schedule (Immich currently does not).
        value_fn=lambda e: (e.repo.get("schedule") or {}).get("paused")
        if e.repo.get("schedule") is not None
        else None,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: FutoBackupsConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    known: set[str] = set()

    @callback
    def _add_new() -> None:
        new = [rid for rid in coordinator.data if rid not in known]
        if not new:
            return
        known.update(new)
        async_add_entities(
            FutoBackupsBinarySensor(coordinator, rid, desc) for rid in new for desc in BINARY_SENSORS
        )

    _add_new()
    entry.async_on_unload(coordinator.async_add_listener(_add_new))


class FutoBackupsBinarySensor(FutoBackupsEntity, BinarySensorEntity):
    entity_description: FutoBinaryDescription

    def __init__(
        self, coordinator: FutoBackupsCoordinator, repo_id: str, description: FutoBinaryDescription
    ) -> None:
        super().__init__(coordinator, repo_id, description.key)
        self.entity_description = description

    @property
    def is_on(self) -> bool | None:
        return self.entity_description.value_fn(self)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        if self.entity_description.attrs_fn is None:
            return None
        return self.entity_description.attrs_fn(self)
