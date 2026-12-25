"""Typed data models for the IoT Venture Pet Tracker API v3."""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime
from enum import StrEnum
import math
from typing import Any, Self

EARTH_RADIUS_M = 6_371_000.0


class TransmissionMode(StrEnum):
    """Known tracker transmission modes."""

    BASE = "base"
    ENERGY_SAVING = "energy_saving"
    LIVE_TRACKING = "live_tracking"
    NO_SERVICE = "no_service"
    SPECIAL = "special"


class FenceDirection(StrEnum):
    """Known geofence alert directions."""

    OUTGOING = "outgoing"
    INGOING = "ingoing"
    BOTH = "both"


def haversine_distance_m(
    lat1: float,
    lng1: float,
    lat2: float,
    lng2: float,
) -> float:
    """Calculate the great-circle distance in meters between two WGS84 points."""
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    delta_phi = math.radians(lat2 - lat1)
    delta_lambda = math.radians(lng2 - lng1)

    a = (
        math.sin(delta_phi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(delta_lambda / 2.0) ** 2
    )
    return 2.0 * EARTH_RADIUS_M * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))


def _parse_datetime(value: Any) -> datetime:
    """Parse a required ISO-8601 datetime string."""
    if not isinstance(value, str):
        raise TypeError(f"Expected ISO datetime string, got {type(value).__name__}")
    return datetime.fromisoformat(value)


def _parse_optional_datetime(value: Any) -> datetime | None:
    """Parse an optional ISO-8601 datetime string."""
    if value is None:
        return None
    return _parse_datetime(value)


def _parse_date(value: Any) -> date:
    """Parse a required ISO-8601 date string (YYYY-MM-DD)."""
    if not isinstance(value, str):
        raise TypeError(f"Expected ISO date string, got {type(value).__name__}")
    return date.fromisoformat(value)


def _parse_float(value: Any) -> float:
    """Parse a required numeric or decimal string value to float."""
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise TypeError(f"Expected numeric value, got {type(value).__name__}")
    return float(value)


def _parse_optional_float(value: Any) -> float | None:
    """Parse an optional numeric or decimal string value to float."""
    if value is None:
        return None
    return _parse_float(value)


def _parse_int(value: Any) -> int:
    """Parse a required integer value."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"Expected int, got {type(value).__name__}")
    return value


def _parse_optional_int(value: Any) -> int | None:
    """Parse an optional integer value."""
    if value is None:
        return None
    return _parse_int(value)


def _parse_bool(value: Any) -> bool:
    """Parse a required boolean value."""
    if not isinstance(value, bool):
        raise TypeError(f"Expected bool, got {type(value).__name__}")
    return value


def _parse_optional_bool(value: Any) -> bool | None:
    """Parse an optional boolean value."""
    if value is None:
        return None
    return _parse_bool(value)


def _parse_str(value: Any) -> str:
    """Parse a required string value."""
    if not isinstance(value, str):
        raise TypeError(f"Expected str, got {type(value).__name__}")
    return value


def _parse_optional_str(value: Any) -> str | None:
    """Parse an optional string value."""
    if value is None:
        return None
    return _parse_str(value)


def _require_mapping(value: Any, name: str) -> Mapping[str, Any]:
    """Ensure a nested payload field is a JSON object."""
    if not isinstance(value, Mapping):
        raise TypeError(f"Expected mapping for {name!r}, got {type(value).__name__}")
    return value


@dataclass(frozen=True, slots=True)
class MagicLinkResponse:
    """Response from requesting a passwordless Magic Link."""

    token_valid: bool
    polling_token: str
    access_token: str | None = None

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        """Parse a MagicLinkResponse from a JSON object."""
        user_token = _require_mapping(data.get("user_token"), "user_token")
        return cls(
            token_valid=_parse_bool(user_token["token_valid"]),
            polling_token=_parse_str(user_token["polling_token"]),
            access_token=_parse_optional_str(user_token.get("access_token")),
        )


@dataclass(frozen=True, slots=True)
class TokenCheckResponse:
    """Response from polling whether the emailed Magic Link was confirmed."""

    token_valid: bool
    access_token: str | None = None

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        """Parse a TokenCheckResponse from a JSON object."""
        user_token = _require_mapping(data.get("user_token"), "user_token")
        return cls(
            token_valid=_parse_bool(user_token["token_valid"]),
            access_token=_parse_optional_str(user_token.get("access_token")),
        )


@dataclass(frozen=True, slots=True)
class UserProfile:
    """Authenticated user profile from GET /user."""

    id: int
    email: str
    unconfirmed_email: str | None = None
    firstname: str | None = None
    lastname: str | None = None
    langcode: str | None = None
    system_of_measurement: str | None = None
    notification_enabled: bool | None = None
    notification_critical_alerts_enabled: bool | None = None
    notification_geofence_enabled: bool | None = None
    power_change_notification: bool | None = None

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        """Parse a UserProfile, ignoring undocumented extra fields."""
        return cls(
            id=_parse_int(data["id"]),
            email=_parse_str(data["email"]),
            unconfirmed_email=_parse_optional_str(data.get("unconfirmed_email")),
            firstname=_parse_optional_str(data.get("firstname")),
            lastname=_parse_optional_str(data.get("lastname")),
            langcode=_parse_optional_str(data.get("langcode")),
            system_of_measurement=_parse_optional_str(
                data.get("system_of_measurement")
            ),
            notification_enabled=_parse_optional_bool(data.get("notification_enabled")),
            notification_critical_alerts_enabled=_parse_optional_bool(
                data.get("notification_critical_alerts_enabled")
            ),
            notification_geofence_enabled=_parse_optional_bool(
                data.get("notification_geofence_enabled")
            ),
            power_change_notification=_parse_optional_bool(
                data.get("power_change_notification")
            ),
        )


@dataclass(frozen=True, slots=True)
class DeviceSummary:
    """Summary entry from GET /devices."""

    serialnumber: str
    name: str
    icon: str | None = None

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        """Parse a DeviceSummary from a JSON object."""
        return cls(
            serialnumber=_parse_str(data["serialnumber"]),
            name=_parse_str(data["name"]),
            icon=_parse_optional_str(data.get("icon")),
        )


@dataclass(frozen=True, slots=True)
class DeviceFeatures:
    """Feature capability flags reported on a device."""

    flash_light: bool
    energy_saving_mode: bool
    geofence: bool
    flexible_live_tracking: bool
    pet_activity: bool

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        """Parse DeviceFeatures from a JSON object."""
        return cls(
            flash_light=_parse_bool(data.get("flash_light", False)),
            energy_saving_mode=_parse_bool(data.get("energy_saving_mode", False)),
            geofence=_parse_bool(data.get("geofence", False)),
            flexible_live_tracking=_parse_bool(
                data.get("flexible_live_tracking", False)
            ),
            pet_activity=_parse_bool(data.get("pet_activity", False)),
        )


@dataclass(frozen=True, slots=True)
class MovementSendingInterval:
    """Tracker GPS update intervals in seconds while moving."""

    base: int | None = None
    live_tracking: int | None = None
    energy_saving: int | None = None

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        """Parse MovementSendingInterval from a JSON object."""
        return cls(
            base=_parse_optional_int(data.get("base")),
            live_tracking=_parse_optional_int(data.get("live_tracking")),
            energy_saving=_parse_optional_int(data.get("energy_saving")),
        )


@dataclass(frozen=True, slots=True)
class MigrationTariff:
    """Tariff option offered during a Fressnapf migration."""

    name: str
    price_cents: int

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        """Parse a MigrationTariff from a JSON object."""
        return cls(
            name=_parse_str(data["name"]),
            price_cents=_parse_int(data["price_cents"]),
        )


@dataclass(frozen=True, slots=True)
class DeviceMigration:
    """Migration metadata for trackers coming from Fressnapf."""

    status: str
    available_at: datetime | None = None
    target_tariffs: tuple[MigrationTariff, ...] | None = None
    target_tracker_type: str | None = None

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        """Parse DeviceMigration from a JSON object."""
        raw_tariffs = data.get("target_tariffs")
        tariffs: tuple[MigrationTariff, ...] | None = None
        if raw_tariffs is not None:
            if not isinstance(raw_tariffs, list):
                raise TypeError("Expected list for 'target_tariffs'")
            tariffs = tuple(
                MigrationTariff.from_dict(_require_mapping(item, "target_tariff"))
                for item in raw_tariffs
            )
        return cls(
            status=_parse_str(data["status"]),
            available_at=_parse_optional_datetime(data.get("available_at")),
            target_tariffs=tariffs,
            target_tracker_type=_parse_optional_str(data.get("target_tracker_type")),
        )


@dataclass(frozen=True, slots=True)
class Device:
    """Detailed device information from GET /devices/{serialnumber}."""

    serialnumber: str
    name: str
    icon: str | None
    generation: str | None
    type: str | None
    continuous_servicebookings_until: datetime | None
    open_ended: bool
    features: DeviceFeatures
    live_tracking_durations: tuple[int | None, ...]
    movement_sending_interval: MovementSendingInterval
    migration: DeviceMigration | None = None

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        """Parse a Device from a JSON object."""
        raw_durations = data.get("live_tracking_durations", [])
        if not isinstance(raw_durations, list):
            raise TypeError("Expected list for 'live_tracking_durations'")
        durations = tuple(_parse_optional_int(item) for item in raw_durations)

        raw_migration = data.get("migration")
        migration = (
            DeviceMigration.from_dict(_require_mapping(raw_migration, "migration"))
            if raw_migration is not None
            else None
        )

        return cls(
            serialnumber=_parse_str(data["serialnumber"]),
            name=_parse_str(data["name"]),
            icon=_parse_optional_str(data.get("icon")),
            generation=_parse_optional_str(data.get("generation")),
            type=_parse_optional_str(data.get("type")),
            continuous_servicebookings_until=_parse_optional_datetime(
                data.get("continuous_servicebookings_until")
            ),
            open_ended=_parse_bool(data.get("open_ended", False)),
            features=DeviceFeatures.from_dict(
                _require_mapping(data.get("features", {}), "features")
            ),
            live_tracking_durations=durations,
            movement_sending_interval=MovementSendingInterval.from_dict(
                _require_mapping(
                    data.get("movement_sending_interval", {}),
                    "movement_sending_interval",
                )
            ),
            migration=migration,
        )


@dataclass(frozen=True, slots=True)
class ModeState:
    """Enabled state and optional end timestamp for live tracking or energy saving."""

    enabled: bool
    ends_at: datetime | None = None

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        """Parse a ModeState from a JSON object."""
        return cls(
            enabled=_parse_bool(data["enabled"]),
            ends_at=_parse_optional_datetime(data.get("ends_at")),
        )


@dataclass(frozen=True, slots=True)
class DeviceStatus:
    """Live device status from GET /devices/{serialnumber}/status."""

    battery: int | None
    charging: bool
    last_seen_at: datetime | None
    offline: bool
    energy_saving: ModeState
    live_tracking: ModeState
    transmission_mode: str
    led_activatable: bool
    flashlight_enabled: bool

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        """Parse a DeviceStatus from a JSON object."""
        return cls(
            battery=_parse_optional_int(data.get("battery")),
            charging=_parse_bool(data["charging"]),
            last_seen_at=_parse_optional_datetime(data.get("last_seen_at")),
            offline=_parse_bool(data["offline"]),
            energy_saving=ModeState.from_dict(
                _require_mapping(data.get("energy_saving"), "energy_saving")
            ),
            live_tracking=ModeState.from_dict(
                _require_mapping(data.get("live_tracking"), "live_tracking")
            ),
            transmission_mode=_parse_str(data["transmission_mode"]),
            led_activatable=_parse_bool(data["led_activatable"]),
            flashlight_enabled=_parse_bool(data["flashlight_enabled"]),
        )


@dataclass(frozen=True, slots=True)
class Position:
    """GPS position fix from GET /devices/{serialnumber}/positions."""

    latitude: float
    longitude: float
    h_pos_error: int | None
    sampled_at: datetime | None
    received_at: datetime
    received_at_raw: str

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        """Parse a Position from a JSON object."""
        received_at_raw = _parse_str(data["received_at"])
        return cls(
            latitude=_parse_float(data["lat"]),
            longitude=_parse_float(data["lng"]),
            h_pos_error=_parse_optional_int(data.get("h_pos_error")),
            sampled_at=_parse_optional_datetime(data.get("sampled_at")),
            received_at=_parse_datetime(received_at_raw),
            received_at_raw=received_at_raw,
        )


@dataclass(frozen=True, slots=True)
class FenceNotificationSetting:
    """Current user's notification preferences for a Safe Zone fence."""

    notifications: bool
    critical: bool

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        """Parse a FenceNotificationSetting from a JSON object."""
        return cls(
            notifications=_parse_bool(data["notifications"]),
            critical=_parse_bool(data["critical"]),
        )


@dataclass(frozen=True, slots=True)
class Fence:
    """Circular Safe Zone definition from GET /devices/{serialnumber}/fences."""

    id: int
    name: str | None
    latitude: float
    longitude: float
    radius: float
    direction: str
    notification_setting: FenceNotificationSetting

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        """Parse a Fence from a JSON object."""
        return cls(
            id=_parse_int(data["id"]),
            name=_parse_optional_str(data.get("name")),
            latitude=_parse_float(data["lat"]),
            longitude=_parse_float(data["lng"]),
            radius=_parse_float(data["radius"]),
            direction=_parse_str(data["direction"]),
            notification_setting=FenceNotificationSetting.from_dict(
                _require_mapping(
                    data.get("notification_setting"), "notification_setting"
                )
            ),
        )

    def distance_to_m(self, latitude: float, longitude: float) -> float:
        """Return distance in meters from the fence center to the given coordinates."""
        return haversine_distance_m(self.latitude, self.longitude, latitude, longitude)

    def contains(self, latitude: float, longitude: float) -> bool:
        """Return True if the given coordinates fall within this fence's radius."""
        return self.distance_to_m(latitude, longitude) <= self.radius

    def contains_position(self, position: Position, *, previous: bool | None) -> bool:
        """Return whether a fix is inside, keeping ``previous`` if accuracy is too low.

        A fix whose error circle crosses the fence boundary is ambiguous, so it
        does not change a known state.
        """
        distance = self.distance_to_m(position.latitude, position.longitude)
        accuracy = position.h_pos_error or 0
        if previous is not None and abs(distance - self.radius) < accuracy:
            return previous
        return distance <= self.radius


@dataclass(frozen=True, slots=True)
class MovementGoalLimits:
    """Allowed bounds and step size for daily movement goal (in minutes)."""

    min: int
    max: int
    step: int

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        """Parse MovementGoalLimits from a JSON object."""
        return cls(
            min=_parse_int(data["min"]),
            max=_parse_int(data["max"]),
            step=_parse_int(data["step"]),
        )


@dataclass(frozen=True, slots=True)
class MovementGoal:
    """Daily movement goal configuration from GET/PUT .../movement_goal."""

    minutes: int
    suggested_minutes: int | None
    limits: MovementGoalLimits

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        """Parse a MovementGoal from a JSON object."""
        return cls(
            minutes=_parse_int(data["minutes"]),
            suggested_minutes=_parse_optional_int(data.get("suggested_minutes")),
            limits=MovementGoalLimits.from_dict(
                _require_mapping(data.get("limits"), "limits")
            ),
        )


@dataclass(frozen=True, slots=True)
class IntensityScale:
    """Scale metadata for activity intensity ratios."""

    min: float
    max: float
    normal_min: float
    normal_max: float
    min_baseline_days: int

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        """Parse an IntensityScale from a JSON object."""
        return cls(
            min=_parse_float(data["min"]),
            max=_parse_float(data["max"]),
            normal_min=_parse_float(data["normal_min"]),
            normal_max=_parse_float(data["normal_max"]),
            min_baseline_days=_parse_int(data["min_baseline_days"]),
        )


@dataclass(frozen=True, slots=True)
class ActivityDay:
    """Single day's movement summary from GET .../activity_days."""

    day: date
    movement_minutes: int | None
    movement_goal_minutes: int
    goal_reached: bool
    intensity_ratio: float | None

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        """Parse an ActivityDay from a JSON object."""
        return cls(
            day=_parse_date(data["day"]),
            movement_minutes=_parse_optional_int(data.get("movement_minutes")),
            movement_goal_minutes=_parse_int(data["movement_goal_minutes"]),
            goal_reached=_parse_bool(data["goal_reached"]),
            intensity_ratio=_parse_optional_float(data.get("intensity_ratio")),
        )


@dataclass(frozen=True, slots=True)
class ActivityDaysResponse:
    """Daily activity collection and intensity baseline metadata."""

    activity_days: tuple[ActivityDay, ...]
    intensity_baseline_days: int
    intensity_scale: IntensityScale

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        """Parse an ActivityDaysResponse from a JSON object."""
        raw_days = data.get("activity_days")
        if not isinstance(raw_days, list):
            raise TypeError("Expected list for 'activity_days'")
        return cls(
            activity_days=tuple(
                ActivityDay.from_dict(_require_mapping(item, "activity_day"))
                for item in raw_days
            ),
            intensity_baseline_days=_parse_int(data["intensity_baseline_days"]),
            intensity_scale=IntensityScale.from_dict(
                _require_mapping(data.get("intensity_scale"), "intensity_scale")
            ),
        )

    def for_day(self, target_day: date) -> ActivityDay | None:
        """Return the ActivityDay matching target_day, if present."""
        for entry in self.activity_days:
            if entry.day == target_day:
                return entry
        return None


@dataclass(frozen=True, slots=True)
class TripSummary:
    """Walk/trip summary from GET /devices/{serialnumber}/trips."""

    id: int
    distance: int
    average_speed: int
    duration_s: int
    started_at: datetime
    ended_at: datetime | None

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        """Parse a TripSummary from a JSON object."""
        return cls(
            id=_parse_int(data["id"]),
            distance=_parse_int(data["distance"]),
            average_speed=_parse_int(data["average_speed"]),
            duration_s=_parse_int(data["duration_s"]),
            started_at=_parse_datetime(data["started_at"]),
            ended_at=_parse_optional_datetime(data.get("ended_at")),
        )


@dataclass(frozen=True, slots=True)
class TripDatapoint:
    """Individual GPS/battery datapoint recorded during a trip."""

    latitude: float | None
    longitude: float | None
    received_at: datetime
    sampled_at: datetime | None
    battery: int | None

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        """Parse a TripDatapoint from a JSON object."""
        return cls(
            latitude=_parse_optional_float(data.get("lat")),
            longitude=_parse_optional_float(data.get("lng")),
            received_at=_parse_datetime(data["received_at"]),
            sampled_at=_parse_optional_datetime(data.get("sampled_at")),
            battery=_parse_optional_int(data.get("battery")),
        )


@dataclass(frozen=True, slots=True)
class Trip:
    """Detailed walk/trip with GPS datapoints from GET .../trips/{id}."""

    id: int
    distance: int
    average_speed: int
    duration_s: int
    started_at: datetime
    ended_at: datetime | None
    datapoints: tuple[TripDatapoint, ...]

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        """Parse a Trip from a JSON object."""
        raw_points = data.get("datapoints", [])
        if not isinstance(raw_points, list):
            raise TypeError("Expected list for 'datapoints'")
        return cls(
            id=_parse_int(data["id"]),
            distance=_parse_int(data["distance"]),
            average_speed=_parse_int(data["average_speed"]),
            duration_s=_parse_int(data["duration_s"]),
            started_at=_parse_datetime(data["started_at"]),
            ended_at=_parse_optional_datetime(data.get("ended_at")),
            datapoints=tuple(
                TripDatapoint.from_dict(_require_mapping(item, "datapoint"))
                for item in raw_points
            ),
        )
