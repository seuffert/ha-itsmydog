"""Sensor platform for the IT'S MY DOG integration."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any, override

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
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.typing import StateType
from homeassistant.util import dt as dt_util

from .api import ActivityDay, TransmissionMode
from .coordinator import (
    ItsMyDogConfigEntry,
    ItsMyDogDetailsCoordinator,
    ItsMyDogDetailsData,
    ItsMyDogDeviceCoordinators,
    ItsMyDogStatusCoordinator,
    ItsMyDogStatusData,
)
from .entity import ItsMyDogEntity

PARALLEL_UPDATES = 0


def _today_activity(data: ItsMyDogDetailsData) -> ActivityDay | None:
    """Return today's ActivityDay entry from the details snapshot, if available."""
    if data.activity is None:
        return None
    return data.activity.for_day(dt_util.now().date())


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
        value_fn=lambda data: data.status.transmission_mode,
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
