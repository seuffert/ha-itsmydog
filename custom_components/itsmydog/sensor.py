"""Sensor platform for the IT'S MY DOG integration."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Self, override

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    PERCENTAGE,
    EntityCategory,
    UnitOfLength,
    UnitOfSpeed,
    UnitOfTime,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.restore_state import ExtraStoredData, RestoreEntity
from homeassistant.helpers.typing import StateType
from homeassistant.util import dt as dt_util

from .api import ActivityDay, TransmissionMode
from .coordinator import (
    ItsMyDogBaseCoordinator,
    ItsMyDogConfigEntry,
    ItsMyDogDetailsCoordinator,
    ItsMyDogDetailsData,
    ItsMyDogDeviceCoordinators,
    ItsMyDogStatusCoordinator,
    ItsMyDogStatusData,
)
from .entity import ItsMyDogEntity

PARALLEL_UPDATES = 0

MAX_COUNTED_TRIP_IDS = 200


def _today_activity(data: ItsMyDogDetailsData) -> ActivityDay | None:
    """Return today's ActivityDay entry from the details snapshot, if available."""
    if data.activity is None:
        return None
    return data.activity.for_day(dt_util.now().date())


def _transmission_mode(data: ItsMyDogStatusData) -> str | None:
    """Return the transmission mode, or None for modes added to the API later."""
    mode = data.status.transmission_mode
    return mode if mode in TransmissionMode else None


def _activity_intensity_attrs(data: ItsMyDogDetailsData) -> dict[str, Any] | None:
    """Return baseline and scale attributes for the activity intensity sensor."""
    if data.activity is None:
        return None
    scale = data.activity.intensity_scale
    return {
        "baseline_days": data.activity.intensity_baseline_days,
        "min_baseline_days": scale.min_baseline_days,
        "normal_min": scale.normal_min,
        "normal_max": scale.normal_max,
    }


def _last_walk_attrs(data: ItsMyDogDetailsData) -> dict[str, Any] | None:
    """Return metadata attributes for the most recent walk/trip."""
    if not data.trips:
        return None
    trip = data.trips[0]
    return {
        "trip_id": trip.id,
        "started_at": trip.started_at.isoformat(),
        "ended_at": trip.ended_at.isoformat() if trip.ended_at is not None else None,
    }


def _subscription_attrs(data: ItsMyDogDetailsData) -> dict[str, Any]:
    """Return subscription, hardware generation, and migration attributes."""
    device = data.device
    return {
        "open_ended": device.open_ended,
        "tracker_type": device.type,
        "generation": device.generation,
        "migration_status": (
            device.migration.status if device.migration is not None else None
        ),
    }


@dataclass(frozen=True, kw_only=True)
class ItsMyDogStatusSensorEntityDescription(SensorEntityDescription):
    """Describes a sensor backed by the fast status coordinator."""

    value_fn: Callable[[ItsMyDogStatusData], StateType | datetime]


@dataclass(frozen=True, kw_only=True)
class ItsMyDogDetailsSensorEntityDescription(SensorEntityDescription):
    """Describes a sensor backed by the slow details coordinator."""

    value_fn: Callable[[ItsMyDogDetailsData], StateType | datetime]
    attrs_fn: Callable[[ItsMyDogDetailsData], dict[str, Any] | None] | None = None
    exists_fn: Callable[[ItsMyDogDetailsData], bool] = lambda _: True


STATUS_SENSORS: tuple[ItsMyDogStatusSensorEntityDescription, ...] = (
    ItsMyDogStatusSensorEntityDescription(
        key="battery",
        translation_key="battery",
        device_class=SensorDeviceClass.BATTERY,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=PERCENTAGE,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: data.status.battery,
    ),
    ItsMyDogStatusSensorEntityDescription(
        key="last_seen",
        translation_key="last_seen",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: data.status.last_seen_at,
    ),
    ItsMyDogStatusSensorEntityDescription(
        key="transmission_mode",
        translation_key="transmission_mode",
        device_class=SensorDeviceClass.ENUM,
        options=[mode.value for mode in TransmissionMode],
        value_fn=_transmission_mode,
    ),
    ItsMyDogStatusSensorEntityDescription(
        key="live_tracking_ends_at",
        translation_key="live_tracking_ends_at",
        device_class=SensorDeviceClass.TIMESTAMP,
        value_fn=lambda data: data.status.live_tracking.ends_at,
    ),
    ItsMyDogStatusSensorEntityDescription(
        key="energy_saving_ends_at",
        translation_key="energy_saving_ends_at",
        device_class=SensorDeviceClass.TIMESTAMP,
        value_fn=lambda data: data.status.energy_saving.ends_at,
    ),
)

DETAILS_SENSORS: tuple[ItsMyDogDetailsSensorEntityDescription, ...] = (
    ItsMyDogDetailsSensorEntityDescription(
        key="subscription_end",
        translation_key="subscription_end",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: data.device.continuous_servicebookings_until,
        attrs_fn=_subscription_attrs,
    ),
    ItsMyDogDetailsSensorEntityDescription(
        key="movement_today",
        translation_key="movement_today",
        device_class=SensorDeviceClass.DURATION,
        state_class=SensorStateClass.TOTAL_INCREASING,
        native_unit_of_measurement=UnitOfTime.MINUTES,
        exists_fn=lambda data: data.device.features.pet_activity,
        value_fn=lambda data: (
            today.movement_minutes
            if (today := _today_activity(data)) is not None
            else None
        ),
    ),
    ItsMyDogDetailsSensorEntityDescription(
        key="activity_intensity",
        translation_key="activity_intensity",
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
        exists_fn=lambda data: data.device.features.pet_activity,
        value_fn=lambda data: (
            today.intensity_ratio
            if (today := _today_activity(data)) is not None
            else None
        ),
        attrs_fn=_activity_intensity_attrs,
    ),
    ItsMyDogDetailsSensorEntityDescription(
        key="suggested_movement_goal",
        translation_key="suggested_movement_goal",
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.MINUTES,
        entity_category=EntityCategory.DIAGNOSTIC,
        exists_fn=lambda data: data.device.features.pet_activity,
        value_fn=lambda data: (
            data.movement_goal.suggested_minutes
            if data.movement_goal is not None
            else None
        ),
    ),
    ItsMyDogDetailsSensorEntityDescription(
        key="last_walk_distance",
        translation_key="last_walk_distance",
        device_class=SensorDeviceClass.DISTANCE,
        native_unit_of_measurement=UnitOfLength.METERS,
        value_fn=lambda data: data.trips[0].distance if data.trips else None,
        attrs_fn=_last_walk_attrs,
    ),
    ItsMyDogDetailsSensorEntityDescription(
        key="last_walk_duration",
        translation_key="last_walk_duration",
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.SECONDS,
        value_fn=lambda data: data.trips[0].duration_s if data.trips else None,
    ),
    ItsMyDogDetailsSensorEntityDescription(
        key="last_walk_average_speed",
        translation_key="last_walk_average_speed",
        device_class=SensorDeviceClass.SPEED,
        native_unit_of_measurement=UnitOfSpeed.KILOMETERS_PER_HOUR,
        value_fn=lambda data: data.trips[0].average_speed if data.trips else None,
    ),
)


@dataclass(frozen=True, slots=True)
class TotalWalkDistanceExtraData(ExtraStoredData):
    """Persisted state for cumulative walk distance deduplication across restarts."""

    total_distance_m: int
    counted_trip_ids: tuple[int, ...]
    walks_counted: int

    @override
    def as_dict(self) -> dict[str, Any]:
        """Serialize extra state for Home Assistant's restore_state store."""
        return {
            "total_distance_m": self.total_distance_m,
            "counted_trip_ids": list(self.counted_trip_ids),
            "walks_counted": self.walks_counted,
        }

    @classmethod
    def from_dict(cls, restored: dict[str, Any]) -> Self | None:
        """Restore persisted walk accumulator state safely."""
        raw_total = restored.get("total_distance_m")
        raw_ids = restored.get("counted_trip_ids")
        raw_count = restored.get("walks_counted")
        if (
            isinstance(raw_total, bool)
            or not isinstance(raw_total, int)
            or raw_total < 0
            or not isinstance(raw_ids, list)
        ):
            return None
        trip_ids = tuple(
            item
            for item in raw_ids
            if not isinstance(item, bool) and isinstance(item, int)
        )[-MAX_COUNTED_TRIP_IDS:]
        walks_counted = (
            raw_count
            if not isinstance(raw_count, bool)
            and isinstance(raw_count, int)
            and raw_count >= 0
            else len(trip_ids)
        )
        return cls(
            total_distance_m=raw_total,
            counted_trip_ids=trip_ids,
            walks_counted=walks_counted,
        )


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ItsMyDogConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up IT'S MY DOG sensor entities from a config entry."""
    entities: list[SensorEntity] = []
    for device_coordinators in entry.runtime_data.devices.values():
        entities.extend(
            ItsMyDogStatusSensor(device_coordinators, description)
            for description in STATUS_SENSORS
        )
        details_data = device_coordinators.details.data
        entities.extend(
            ItsMyDogDetailsSensor(device_coordinators, description)
            for description in DETAILS_SENSORS
            if description.exists_fn(details_data)
        )
        entities.extend(
            (
                ItsMyDogTotalWalkDistanceSensor(device_coordinators),
                ItsMyDogSendingIntervalSensor(device_coordinators),
                ItsMyDogLastSyncSensor(
                    device_coordinators.status,
                    device_coordinators,
                    "last_status_sync",
                ),
                ItsMyDogLastSyncSensor(
                    device_coordinators.details,
                    device_coordinators,
                    "last_details_sync",
                ),
            )
        )
    async_add_entities(entities)


class ItsMyDogStatusSensor(
    ItsMyDogEntity[ItsMyDogStatusCoordinator],
    SensorEntity,
):
    """Sensor entity backed by the fast status coordinator."""

    entity_description: ItsMyDogStatusSensorEntityDescription

    def __init__(
        self,
        device_coordinators: ItsMyDogDeviceCoordinators,
        description: ItsMyDogStatusSensorEntityDescription,
    ) -> None:
        """Initialize the status sensor."""
        super().__init__(
            device_coordinators.status,
            device_coordinators,
            description.key,
        )
        self.entity_description = description

    @property
    @override
    def native_value(self) -> StateType | datetime:
        """Return the sensor value from the latest status snapshot."""
        return self.entity_description.value_fn(self.coordinator.data)


class ItsMyDogDetailsSensor(
    ItsMyDogEntity[ItsMyDogDetailsCoordinator],
    SensorEntity,
):
    """Sensor entity backed by the slow details coordinator."""

    entity_description: ItsMyDogDetailsSensorEntityDescription

    def __init__(
        self,
        device_coordinators: ItsMyDogDeviceCoordinators,
        description: ItsMyDogDetailsSensorEntityDescription,
    ) -> None:
        """Initialize the details sensor."""
        super().__init__(
            device_coordinators.details,
            device_coordinators,
            description.key,
        )
        self.entity_description = description

    @property
    @override
    def native_value(self) -> StateType | datetime:
        """Return the sensor value from the latest details snapshot."""
        return self.entity_description.value_fn(self.coordinator.data)

    @property
    @override
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return optional extra state attributes for the sensor."""
        if self.entity_description.attrs_fn is None:
            return None
        return self.entity_description.attrs_fn(self.coordinator.data)


class ItsMyDogTotalWalkDistanceSensor(
    ItsMyDogEntity[ItsMyDogDetailsCoordinator],
    RestoreEntity,
    SensorEntity,
):
    """Cumulative walk distance sensor supporting Home Assistant long-term statistics."""

    _attr_translation_key = "total_walk_distance"
    _attr_device_class = SensorDeviceClass.DISTANCE
    _attr_state_class = SensorStateClass.TOTAL_INCREASING
    _attr_native_unit_of_measurement = UnitOfLength.METERS
    _attr_suggested_unit_of_measurement = UnitOfLength.KILOMETERS
    _attr_suggested_display_precision = 2

    def __init__(self, device_coordinators: ItsMyDogDeviceCoordinators) -> None:
        """Initialize the cumulative walk distance sensor."""
        super().__init__(
            device_coordinators.details,
            device_coordinators,
            "total_walk_distance",
        )
        self._total_distance_m = 0
        self._counted_trip_ids: list[int] = []
        self._walks_counted = 0

    @override
    async def async_added_to_hass(self) -> None:
        """Restore persisted accumulator before counting newly completed walks."""
        await super().async_added_to_hass()
        extra_data = await self.async_get_last_extra_data()
        restored = (
            TotalWalkDistanceExtraData.from_dict(extra_data.as_dict())
            if extra_data is not None
            else None
        )
        if restored is not None:
            self._total_distance_m = restored.total_distance_m
            self._counted_trip_ids = list(restored.counted_trip_ids)
            self._walks_counted = restored.walks_counted

        self._reconcile_trips()

    def _reconcile_trips(self) -> None:
        """Add each newly completed trip's distance exactly once."""
        known_ids = set(self._counted_trip_ids)
        # Iterate oldest-to-newest so capped history keeps the most recent trip IDs.
        for trip in reversed(self.coordinator.data.trips):
            if trip.ended_at is None or trip.id in known_ids:
                continue
            if trip.distance > 0:
                self._total_distance_m += trip.distance
            self._counted_trip_ids.append(trip.id)
            known_ids.add(trip.id)
            self._walks_counted += 1

        if len(self._counted_trip_ids) > MAX_COUNTED_TRIP_IDS:
            self._counted_trip_ids = self._counted_trip_ids[-MAX_COUNTED_TRIP_IDS:]

    @override
    @callback
    def _handle_coordinator_update(self) -> None:
        """Incorporate newly completed walks whenever details refresh."""
        self._reconcile_trips()
        super()._handle_coordinator_update()

    @property
    @override
    def native_value(self) -> int:
        """Return cumulative completed walk distance in meters."""
        return self._total_distance_m

    @property
    @override
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return cumulative walk count metadata."""
        return {"walks_counted": self._walks_counted}

    @property
    @override
    def extra_restore_state_data(self) -> ExtraStoredData:
        """Persist cumulative distance and counted trip IDs across restarts."""
        return TotalWalkDistanceExtraData(
            total_distance_m=self._total_distance_m,
            counted_trip_ids=tuple(self._counted_trip_ids),
            walks_counted=self._walks_counted,
        )


class ItsMyDogSendingIntervalSensor(
    ItsMyDogEntity[ItsMyDogStatusCoordinator],
    SensorEntity,
):
    """Diagnostic sensor showing active GPS movement sending interval in seconds."""

    _attr_translation_key = "sending_interval"
    _attr_device_class = SensorDeviceClass.DURATION
    _attr_native_unit_of_measurement = UnitOfTime.SECONDS
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, device_coordinators: ItsMyDogDeviceCoordinators) -> None:
        """Initialize the GPS sending interval diagnostic sensor."""
        super().__init__(
            device_coordinators.status,
            device_coordinators,
            "sending_interval",
        )

    @override
    async def async_added_to_hass(self) -> None:
        """Listen to details coordinator updates in case product intervals change."""
        await super().async_added_to_hass()
        self.async_on_remove(
            self._device_coordinators.details.async_add_listener(
                self._handle_details_update
            )
        )

    @callback
    def _handle_details_update(self) -> None:
        """Update state when details refresh."""
        self.async_write_ha_state()

    @property
    @override
    def native_value(self) -> int | None:
        """Return the active sending interval matching the current transmission mode."""
        intervals = (
            self._device_coordinators.details.data.device.movement_sending_interval
        )
        mode = self.coordinator.data.status.transmission_mode
        if mode == TransmissionMode.LIVE_TRACKING:
            return intervals.live_tracking
        if mode == TransmissionMode.ENERGY_SAVING:
            return intervals.energy_saving
        if mode == TransmissionMode.BASE:
            return intervals.base
        return None

    @property
    @override
    def extra_state_attributes(self) -> dict[str, Any]:
        """Expose all mode-specific movement sending intervals."""
        intervals = (
            self._device_coordinators.details.data.device.movement_sending_interval
        )
        return {
            "base_interval_s": intervals.base,
            "live_tracking_interval_s": intervals.live_tracking,
            "energy_saving_interval_s": intervals.energy_saving,
        }


class ItsMyDogLastSyncSensor[CoordinatorT: ItsMyDogBaseCoordinator[Any]](
    ItsMyDogEntity[CoordinatorT],
    SensorEntity,
):
    """Diagnostic timestamp sensor recording the last successful Home Assistant sync."""

    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(
        self,
        coordinator: CoordinatorT,
        device_coordinators: ItsMyDogDeviceCoordinators,
        key: str,
    ) -> None:
        """Initialize the diagnostic sync timestamp sensor."""
        super().__init__(coordinator, device_coordinators, key)
        self._attr_translation_key = key

    @property
    @override
    def available(self) -> bool:
        """Stay available so sync problems remain visible while polls fail."""
        return True

    @property
    @override
    def native_value(self) -> datetime | None:
        """Return the UTC timestamp of the last successful coordinator poll."""
        return self.coordinator.last_sync_at

    @property
    @override
    def extra_state_attributes(self) -> dict[str, Any]:
        """Expose active polling interval and rate-limit backoff status."""
        interval = self.coordinator.update_interval
        attributes: dict[str, Any] = {
            "update_interval_s": (
                round(interval.total_seconds()) if interval is not None else None
            ),
            "base_interval_s": round(
                self.coordinator.base_update_interval.total_seconds()
            ),
            "rate_limit_backoff_count": self.coordinator.rate_limit_backoff_count,
        }
        if isinstance(self.coordinator.data, ItsMyDogDetailsData):
            attributes["failed_parts"] = sorted(self.coordinator.data.failed_parts)
        return attributes
