"""Sensors for FUTO Backups repositories."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import EntityCategory, UnitOfInformation, UnitOfTime
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .const import BACKUP_STATUSES
from .coordinator import FutoBackupsConfigEntry, FutoBackupsCoordinator
from .entity import FutoBackupsEntity


def _ts(value: Any) -> datetime | None:
    return dt_util.parse_datetime(value) if isinstance(value, str) else None


@dataclass(frozen=True, kw_only=True)
class FutoSensorDescription(SensorEntityDescription):
    value_fn: Callable[[FutoBackupsEntity], Any]
    attrs_fn: Callable[[FutoBackupsEntity], dict[str, Any]] | None = None


SENSORS: tuple[FutoSensorDescription, ...] = (
    FutoSensorDescription(
        key="last_backup",
        device_class=SensorDeviceClass.TIMESTAMP,
        value_fn=lambda e: _ts(e.metrics.get("lastBackup")),
    ),
    FutoSensorDescription(
        key="last_backup_status",
        device_class=SensorDeviceClass.ENUM,
        options=BACKUP_STATUSES,
        value_fn=lambda e: e.metrics.get("lastBackupStatus"),
    ),
    FutoSensorDescription(
        key="last_started",
        device_class=SensorDeviceClass.TIMESTAMP,
        value_fn=lambda e: _ts(e.metrics.get("lastStarted")),
    ),
    FutoSensorDescription(
        key="last_backup_duration",
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.MILLISECONDS,
        suggested_unit_of_measurement=UnitOfTime.SECONDS,
        suggested_display_precision=0,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda e: e.metrics.get("lastBackupDuration"),
    ),
    FutoSensorDescription(
        key="backup_size",
        device_class=SensorDeviceClass.DATA_SIZE,
        native_unit_of_measurement=UnitOfInformation.BYTES,
        suggested_unit_of_measurement=UnitOfInformation.GIGABYTES,
        suggested_display_precision=2,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda e: e.metrics.get("sizeBytes"),
    ),
    FutoSensorDescription(
        key="stored_size",
        device_class=SensorDeviceClass.DATA_SIZE,
        native_unit_of_measurement=UnitOfInformation.BYTES,
        suggested_unit_of_measurement=UnitOfInformation.GIGABYTES,
        suggested_display_precision=2,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda e: e.meter.get("sizeBytes"),
        attrs_fn=lambda e: {"meter_last_updated": e.meter.get("lastUpdated")},
    ),
    FutoSensorDescription(
        key="object_count",
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda e: e.meter.get("objectCount"),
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
            FutoBackupsSensor(coordinator, rid, desc) for rid in new for desc in SENSORS
        )

    _add_new()
    entry.async_on_unload(coordinator.async_add_listener(_add_new))


class FutoBackupsSensor(FutoBackupsEntity, SensorEntity):
    entity_description: FutoSensorDescription

    def __init__(
        self, coordinator: FutoBackupsCoordinator, repo_id: str, description: FutoSensorDescription
    ) -> None:
        super().__init__(coordinator, repo_id, description.key)
        self.entity_description = description

    @property
    def native_value(self) -> Any:
        return self.entity_description.value_fn(self)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        if self.entity_description.attrs_fn is None:
            return None
        return self.entity_description.attrs_fn(self)
