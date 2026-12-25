"""Offline unit tests for IT'S MY DOG API data models and helpers."""

import ast
from datetime import date
import json
from pathlib import Path
from typing import Any

import pytest

from custom_components.itsmydog.api import (
    ActivityDaysResponse,
    Device,
    DeviceMigration,
    DeviceStatus,
    DeviceSummary,
    Fence,
    FenceDirection,
    MovementGoal,
    Position,
    TransmissionMode,
    Trip,
    TripSummary,
    UserProfile,
    haversine_distance_m,
)

FIXTURES_DIR = Path(__file__).parent / "fixtures"
API_DIR = Path(__file__).parent.parent / "custom_components" / "itsmydog" / "api"


def _load_fixture(name: str) -> dict[str, Any]:
    """Load a synthetic JSON fixture from tests/fixtures/."""
    with (FIXTURES_DIR / name).open(encoding="utf-8") as file:
        data: dict[str, Any] = json.load(file)
    return data


def test_api_package_has_no_homeassistant_imports() -> None:
    """Verify the standalone api package has zero homeassistant imports."""
    for py_file in sorted(API_DIR.glob("*.py")):
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert not alias.name.startswith("homeassistant"), (
                        f"Forbidden Home Assistant import in {py_file.name}: {alias.name}"
                    )
            elif isinstance(node, ast.ImportFrom) and node.module:
                assert not node.module.startswith("homeassistant"), (
                    f"Forbidden Home Assistant import in {py_file.name}: {node.module}"
                )


def test_user_profile_ignores_unknown_extra_fields() -> None:
    """UserProfile parses live-style extra fields and ignores unknown ones."""
    user = UserProfile.from_dict(_load_fixture("user.json"))

    assert user.id == 100001
    assert user.email == "user@example.com"
    assert user.firstname == "Alex"
    assert user.system_of_measurement == "metric"
    assert user.notification_geofence_enabled is True


def test_device_summary_and_device_parsing() -> None:
    """DeviceSummary and Device parse capabilities, durations, and intervals."""
    summaries = [
        DeviceSummary.from_dict(item)
        for item in _load_fixture("devices.json")["devices"]
    ]
    assert len(summaries) == 1
    assert summaries[0].serialnumber == "000000001"
    assert summaries[0].name == "Buddy"

    device = Device.from_dict(_load_fixture("device.json"))
    assert device.serialnumber == "000000001"
    assert device.generation == "2.1"
    assert device.type == "dog"
    assert device.open_ended is False
    assert device.continuous_servicebookings_until is not None
    assert device.features.flash_light is True
    assert device.features.geofence is False
    assert device.features.pet_activity is True
    assert device.live_tracking_durations == (60, 120, 240, None)
    assert device.movement_sending_interval.base == 300
    assert device.movement_sending_interval.live_tracking == 15
    assert device.movement_sending_interval.energy_saving == 600
    assert device.migration is not None
    assert device.migration.status == "not_applicable"


def test_device_migration_with_tariffs() -> None:
    """DeviceMigration parses target tariffs when migration is available."""
    migration = DeviceMigration.from_dict(
        {
            "status": "available",
            "available_at": "2026-12-31T00:00:00+01:00",
            "target_tariffs": [{"name": "Monthly", "price_cents": 299}],
            "target_tracker_type": "dog",
            "extra_ignored": True,
        }
    )
    assert migration.status == "available"
    assert migration.available_at is not None
    assert migration.target_tariffs is not None
    assert migration.target_tariffs[0].price_cents == 299


def test_device_status_parsing() -> None:
    """DeviceStatus parses battery, flags, modes, and timestamps."""
    status = DeviceStatus.from_dict(_load_fixture("status.json"))

    assert status.battery == 78
    assert status.charging is False
    assert status.offline is False
    assert status.transmission_mode == TransmissionMode.BASE
    assert status.led_activatable is True
    assert status.flashlight_enabled is False
    assert status.live_tracking.enabled is False
    assert status.energy_saving.ends_at is None
    assert status.last_seen_at is not None


def test_positions_parsing_preserves_raw_received_at() -> None:
    """Position parses string coordinates and preserves raw received_at timestamp."""
    raw = _load_fixture("positions.json")["positions"]
    positions = [Position.from_dict(item) for item in raw]

    assert len(positions) == 2
    assert positions[0].latitude == pytest.approx(50.0002)
    assert positions[0].longitude == pytest.approx(8.0001)
    assert positions[0].h_pos_error == 5
    assert positions[0].received_at_raw == "2026-12-25T10:15:00.250+01:00"
    assert positions[0].received_at > positions[1].received_at


def test_fence_parsing_and_contains() -> None:
    """Fence parses string coordinates/radius and evaluates containment accurately."""
    fence = Fence.from_dict(_load_fixture("fences.json")["fences"][0])

    assert fence.id == 42
    assert fence.name == "Home"
    assert fence.radius == pytest.approx(100.0)
    assert fence.direction == FenceDirection.OUTGOING
    assert fence.notification_setting.notifications is True
    assert fence.notification_setting.critical is True

    # Center and nearby point (~23m away) are inside the 100m radius
    assert fence.contains(50.000000, 8.000000) is True
    assert fence.contains(50.000200, 8.000100) is True
    assert haversine_distance_m(50.0, 8.0, 50.0002, 8.0001) == pytest.approx(
        23.36, abs=0.5
    )

    # Point ~660m away is outside the 100m radius
    assert fence.contains(50.005000, 8.005000) is False


def test_activity_days_and_movement_goal_parsing() -> None:
    """ActivityDaysResponse handles null no-data days and date lookup."""
    goal = MovementGoal.from_dict(_load_fixture("movement_goal.json"))
    assert goal.minutes == 90
    assert goal.suggested_minutes == 75
    assert (goal.limits.min, goal.limits.max, goal.limits.step) == (15, 180, 5)

    activity = ActivityDaysResponse.from_dict(_load_fixture("activity_days.json"))
    assert activity.intensity_baseline_days == 6
    assert activity.intensity_scale.normal_min == pytest.approx(0.8)
    assert activity.intensity_scale.normal_max == pytest.approx(1.2)

    no_data_day = activity.for_day(date(2026, 12, 23))
    assert no_data_day is not None
    assert no_data_day.movement_minutes is None
    assert no_data_day.intensity_ratio is None
    assert no_data_day.goal_reached is False

    today = activity.for_day(date(2026, 12, 25))
    assert today is not None
    assert today.movement_minutes == 45
    assert today.movement_goal_minutes == 90
    assert today.intensity_ratio == pytest.approx(0.96)
    assert activity.for_day(date(2026, 1, 1)) is None


def test_trips_and_trip_detail_parsing() -> None:
    """TripSummary and Trip parse distances (m), durations (s), and datapoints."""
    summaries = [
        TripSummary.from_dict(item) for item in _load_fixture("trips.json")["trips"]
    ]
    assert len(summaries) == 2
    assert summaries[0].id == 900002
    assert summaries[0].distance == 1850
    assert summaries[0].duration_s == 2100
    assert summaries[0].average_speed == 3

    detail = Trip.from_dict(_load_fixture("trip_detail.json"))
    assert detail.id == 900002
    assert len(detail.datapoints) == 2
    assert detail.datapoints[0].latitude == pytest.approx(50.0)
    assert detail.datapoints[0].battery == 82
