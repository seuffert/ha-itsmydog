"""Tests for all IT'S MY DOG Home Assistant entity platforms and translations."""

import json
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock

from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant.common import (
    MockConfigEntry,
    mock_restore_cache_with_extra_data,
)

from custom_components.itsmydog.api import (
    DeviceStatus,
    ItsMyDogConnectionError,
    ItsMyDogPaymentRequiredError,
    ItsMyDogRateLimitError,
    Position,
    TripSummary,
)
from custom_components.itsmydog.const import DOMAIN
from homeassistant.components.button import DOMAIN as BUTTON_DOMAIN, SERVICE_PRESS
from homeassistant.components.number import (
    ATTR_VALUE,
    DOMAIN as NUMBER_DOMAIN,
    SERVICE_SET_VALUE,
)
from homeassistant.components.select import (
    ATTR_OPTION,
    DOMAIN as SELECT_DOMAIN,
    SERVICE_SELECT_OPTION,
)
from homeassistant.components.switch import (
    DOMAIN as SWITCH_DOMAIN,
    SERVICE_TURN_OFF,
    SERVICE_TURN_ON,
)
from homeassistant.const import ATTR_ENTITY_ID, STATE_OFF, STATE_ON, STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant, State
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er

from .conftest import TEST_SERIAL, load_synthetic_fixture

COMPONENT_DIR = Path(__file__).parent.parent / "custom_components" / "itsmydog"


def _require_entity_id(
    entity_registry: er.EntityRegistry,
    platform: str,
    unique_id: str,
) -> str:
    """Return a registered entity_id or fail the test."""
    entity_id = entity_registry.async_get_entity_id(platform, DOMAIN, unique_id)
    assert entity_id is not None, (
        f"Missing {platform} entity with unique_id {unique_id}"
    )
    return entity_id


def _require_state(hass: HomeAssistant, entity_id: str) -> State:
    """Return an entity's state or fail the test."""
    state = hass.states.get(entity_id)
    assert state is not None, f"Missing state for {entity_id}"
    return state


def _flatten_keys(data: dict[str, Any], prefix: str = "") -> set[str]:
    """Flatten nested JSON dictionary keys into dotted paths."""
    keys: set[str] = set()
    for key, value in data.items():
        path = f"{prefix}.{key}" if prefix else key
        if isinstance(value, dict):
            keys.update(_flatten_keys(value, path))
        else:
            keys.add(path)
    return keys


async def _setup_integration(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    now: str = "2026-12-25T12:00:00+01:00",
) -> None:
    """Freeze time to synthetic fixture date and set up the config entry."""
    freezer.move_to(now)
    mock_config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()


async def test_device_tracker_and_sensors(
    hass: HomeAssistant,
    mock_api_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    entity_registry: er.EntityRegistry,
) -> None:
    """Device tracker and all sensors expose verified fixture values."""
    await _setup_integration(hass, mock_config_entry, freezer)

    # Device tracker
    tracker_id = entity_registry.async_get_entity_id(
        "device_tracker", DOMAIN, f"{TEST_SERIAL}_location"
    )
    assert tracker_id is not None
    tracker_state = hass.states.get(tracker_id)
    assert tracker_state is not None
    assert tracker_state.attributes["latitude"] == pytest.approx(50.0002)
    assert tracker_state.attributes["longitude"] == pytest.approx(8.0001)
    assert tracker_state.attributes["gps_accuracy"] == 5
    assert "battery_level" not in tracker_state.attributes
    assert tracker_state.attributes["sampled_at"] == "2026-12-25T10:14:55+01:00"
    assert tracker_state.attributes["received_at"] == "2026-12-25T10:15:00.250000+01:00"
    assert (
        tracker_state.attributes["entity_picture"]
        == "https://example.invalid/icons/buddy.png"
    )

    # Sensors
    expected_sensors = {
        "battery": "78",
        "transmission_mode": "base",
        "movement_today": "45",
        "activity_intensity": "0.96",
        "suggested_movement_goal": "75",
        "last_walk_distance": "1850",
        "last_walk_duration": "2100",
        "last_walk_average_speed": "3",
        "sending_interval": "300",
    }
    for suffix, expected in expected_sensors.items():
        entity_id = entity_registry.async_get_entity_id(
            "sensor", DOMAIN, f"{TEST_SERIAL}_{suffix}"
        )
        assert entity_id is not None, f"Missing sensor {suffix}"
        state = hass.states.get(entity_id)
        assert state is not None
        assert state.state == expected

    # Extra attributes on intensity, subscription, sending interval, sync timestamps, and last walk
    intensity_id = _require_entity_id(
        entity_registry, "sensor", f"{TEST_SERIAL}_activity_intensity"
    )
    intensity_state = _require_state(hass, intensity_id)
    assert intensity_state.attributes["baseline_days"] == 6
    assert intensity_state.attributes["normal_min"] == pytest.approx(0.8)

    walk_id = _require_entity_id(
        entity_registry, "sensor", f"{TEST_SERIAL}_last_walk_distance"
    )
    walk_state = _require_state(hass, walk_id)
    assert walk_state.attributes["trip_id"] == 900002

    sub_id = _require_entity_id(
        entity_registry, "sensor", f"{TEST_SERIAL}_subscription_end"
    )
    sub_state = _require_state(hass, sub_id)
    assert sub_state.attributes["open_ended"] is False
    assert sub_state.attributes["tracker_type"] == "dog"
    assert sub_state.attributes["generation"] == "2.1"
    assert sub_state.attributes["migration_status"] == "not_applicable"

    interval_id = _require_entity_id(
        entity_registry, "sensor", f"{TEST_SERIAL}_sending_interval"
    )
    interval_state = _require_state(hass, interval_id)
    assert interval_state.attributes["base_interval_s"] == 300
    assert interval_state.attributes["live_tracking_interval_s"] == 15
    assert interval_state.attributes["energy_saving_interval_s"] == 600

    # Switching transmission_mode updates active GPS sending interval dynamically
    raw_status = load_synthetic_fixture("status.json")
    raw_status["transmission_mode"] = "live_tracking"
    mock_api_client.async_get_status.return_value = DeviceStatus.from_dict(raw_status)
    await mock_config_entry.runtime_data.devices[TEST_SERIAL].status.async_refresh()
    await hass.async_block_till_done()
    assert _require_state(hass, interval_id).state == "15"

    # Diagnostic sync timestamp sensors
    for sync_key, expected_base_s in (
        ("last_status_sync", 900),
        ("last_details_sync", 3600),
    ):
        sync_id = _require_entity_id(
            entity_registry, "sensor", f"{TEST_SERIAL}_{sync_key}"
        )
        sync_state = _require_state(hass, sync_id)
        assert sync_state.state.startswith("2026-12-25T11:00:00")
        assert sync_state.attributes["base_interval_s"] == expected_base_s
        assert sync_state.attributes["rate_limit_backoff_count"] == 0


async def test_binary_sensors_and_safe_zone_exit_transition(
    hass: HomeAssistant,
    mock_api_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    entity_registry: er.EntityRegistry,
) -> None:
    """Safe zone binary sensor reports ON inside fence and OFF when dog leaves."""
    await _setup_integration(
        hass, mock_config_entry, freezer, now="2026-12-25T10:20:00+01:00"
    )

    charging_id = _require_entity_id(
        entity_registry, "binary_sensor", f"{TEST_SERIAL}_charging"
    )
    online_id = _require_entity_id(
        entity_registry, "binary_sensor", f"{TEST_SERIAL}_online"
    )
    goal_id = _require_entity_id(
        entity_registry, "binary_sensor", f"{TEST_SERIAL}_movement_goal_reached"
    )
    fence_id = _require_entity_id(
        entity_registry, "binary_sensor", f"{TEST_SERIAL}_safe_zone_42"
    )

    assert _require_state(hass, charging_id).state == STATE_OFF
    assert _require_state(hass, online_id).state == STATE_ON
    assert _require_state(hass, goal_id).state == STATE_OFF

    # Initial position (50.0002, 8.0001) is ~23m from Home center (radius 100m) -> ON
    fence_state = hass.states.get(fence_id)
    assert fence_state is not None
    assert fence_state.state == STATE_ON
    assert fence_state.attributes["fence_name"] == "Home"
    assert fence_state.attributes["radius_m"] == pytest.approx(100.0)
    assert fence_state.attributes["distance_m"] < 30.0

    # Dog moves ~660m away -> Safe Zone transitions to OFF (triggers zone-exit automation!)
    mock_api_client.async_get_positions.return_value = [
        Position.from_dict(
            {
                "lat": "50.005000",
                "lng": "8.005000",
                "h_pos_error": 4,
                "sampled_at": "2026-12-25T10:25:00.000+01:00",
                "received_at": "2026-12-25T10:25:05.000+01:00",
            }
        )
    ]
    await mock_config_entry.runtime_data.devices[TEST_SERIAL].status.async_refresh()
    await hass.async_block_till_done()

    fence_state_after = hass.states.get(fence_id)
    assert fence_state_after is not None
    assert fence_state_after.state == STATE_OFF
    assert fence_state_after.attributes["distance_m"] > 500.0


async def test_switches_select_number_and_button_actions(
    hass: HomeAssistant,
    mock_api_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    entity_registry: er.EntityRegistry,
) -> None:
    """Switches, duration select, movement goal number, and refresh button call API."""
    await _setup_integration(hass, mock_config_entry, freezer)

    duration_id = _require_entity_id(
        entity_registry, "select", f"{TEST_SERIAL}_live_tracking_duration"
    )
    live_id = _require_entity_id(
        entity_registry, "switch", f"{TEST_SERIAL}_live_tracking"
    )
    energy_id = _require_entity_id(
        entity_registry, "switch", f"{TEST_SERIAL}_energy_saving"
    )
    flash_id = _require_entity_id(
        entity_registry, "switch", f"{TEST_SERIAL}_flashlight"
    )
    fence_switch_id = _require_entity_id(
        entity_registry, "switch", f"{TEST_SERIAL}_safe_zone_42_notifications"
    )
    goal_num_id = _require_entity_id(
        entity_registry, "number", f"{TEST_SERIAL}_movement_goal"
    )
    refresh_btn_id = _require_entity_id(
        entity_registry, "button", f"{TEST_SERIAL}_refresh"
    )

    # Select indefinite live tracking duration, then turn on live tracking
    await hass.services.async_call(
        SELECT_DOMAIN,
        SERVICE_SELECT_OPTION,
        {ATTR_ENTITY_ID: duration_id, ATTR_OPTION: "indefinite"},
        blocking=True,
    )
    await hass.services.async_call(
        SWITCH_DOMAIN,
        SERVICE_TURN_ON,
        {ATTR_ENTITY_ID: live_id},
        blocking=True,
    )
    mock_api_client.async_set_live_tracking.assert_awaited_with(
        TEST_SERIAL, enabled=True, minutes=None
    )

    # Select 120 minutes, turn on again, then turn off
    await hass.services.async_call(
        SELECT_DOMAIN,
        SERVICE_SELECT_OPTION,
        {ATTR_ENTITY_ID: duration_id, ATTR_OPTION: "120"},
        blocking=True,
    )
    await hass.services.async_call(
        SWITCH_DOMAIN,
        SERVICE_TURN_ON,
        {ATTR_ENTITY_ID: live_id},
        blocking=True,
    )
    mock_api_client.async_set_live_tracking.assert_awaited_with(
        TEST_SERIAL, enabled=True, minutes=120
    )

    await hass.services.async_call(
        SWITCH_DOMAIN,
        SERVICE_TURN_OFF,
        {ATTR_ENTITY_ID: live_id},
        blocking=True,
    )
    mock_api_client.async_set_live_tracking.assert_awaited_with(
        TEST_SERIAL, enabled=False
    )

    # Energy saving switch
    await hass.services.async_call(
        SWITCH_DOMAIN,
        SERVICE_TURN_ON,
        {ATTR_ENTITY_ID: energy_id},
        blocking=True,
    )
    mock_api_client.async_set_energy_saving.assert_awaited_with(
        TEST_SERIAL, enabled=True
    )

    # Flashlight switch stays available while led_activatable=True or light is on,
    # and becomes unavailable only when led_activatable=False and light is off.
    assert _require_state(hass, flash_id).state == STATE_OFF
    await hass.services.async_call(
        SWITCH_DOMAIN,
        SERVICE_TURN_ON,
        {ATTR_ENTITY_ID: flash_id},
        blocking=True,
    )
    mock_api_client.async_set_flashlight.assert_awaited_with(TEST_SERIAL, enabled=True)

    raw_status = load_synthetic_fixture("status.json")
    raw_status["led_activatable"] = False
    raw_status["flashlight_enabled"] = True
    mock_api_client.async_get_status.return_value = DeviceStatus.from_dict(raw_status)
    await mock_config_entry.runtime_data.devices[TEST_SERIAL].status.async_refresh()
    await hass.async_block_till_done()
    assert _require_state(hass, flash_id).state == STATE_ON

    await hass.services.async_call(
        SWITCH_DOMAIN,
        SERVICE_TURN_OFF,
        {ATTR_ENTITY_ID: flash_id},
        blocking=True,
    )
    mock_api_client.async_set_flashlight.assert_awaited_with(TEST_SERIAL, enabled=False)

    raw_status["flashlight_enabled"] = False
    mock_api_client.async_get_status.return_value = DeviceStatus.from_dict(raw_status)
    await mock_config_entry.runtime_data.devices[TEST_SERIAL].status.async_refresh()
    await hass.async_block_till_done()
    assert _require_state(hass, flash_id).state == STATE_UNAVAILABLE

    # Per-fence notification mute switch
    await hass.services.async_call(
        SWITCH_DOMAIN,
        SERVICE_TURN_OFF,
        {ATTR_ENTITY_ID: fence_switch_id},
        blocking=True,
    )
    mock_api_client.async_update_fence_notification_setting.assert_awaited_with(
        TEST_SERIAL, 42, notifications=False
    )

    # Daily movement goal number
    assert _require_state(hass, goal_num_id).state == "90.0"
    await hass.services.async_call(
        NUMBER_DOMAIN,
        SERVICE_SET_VALUE,
        {ATTR_ENTITY_ID: goal_num_id, ATTR_VALUE: 120},
        blocking=True,
    )
    mock_api_client.async_set_movement_goal.assert_awaited_with(
        TEST_SERIAL, 120, time_zone=hass.config.time_zone
    )

    # Refresh button triggers both coordinators
    status_calls_before = mock_api_client.async_get_status.await_count
    device_calls_before = mock_api_client.async_get_device.await_count
    await hass.services.async_call(
        BUTTON_DOMAIN,
        SERVICE_PRESS,
        {ATTR_ENTITY_ID: refresh_btn_id},
        blocking=True,
    )
    assert mock_api_client.async_get_status.await_count > status_calls_before
    assert mock_api_client.async_get_device.await_count > device_calls_before


async def test_action_errors_raise_home_assistant_error(
    hass: HomeAssistant,
    mock_api_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    entity_registry: er.EntityRegistry,
) -> None:
    """Rate-limit and payment errors during actions raise translated HomeAssistantError."""
    await _setup_integration(hass, mock_config_entry, freezer)

    energy_id = entity_registry.async_get_entity_id(
        "switch", DOMAIN, f"{TEST_SERIAL}_energy_saving"
    )
    goal_num_id = entity_registry.async_get_entity_id(
        "number", DOMAIN, f"{TEST_SERIAL}_movement_goal"
    )
    assert energy_id and goal_num_id

    mock_api_client.async_set_energy_saving.side_effect = ItsMyDogRateLimitError(
        retry_after=60.0
    )
    with pytest.raises(HomeAssistantError):
        await hass.services.async_call(
            SWITCH_DOMAIN,
            SERVICE_TURN_ON,
            {ATTR_ENTITY_ID: energy_id},
            blocking=True,
        )

    mock_api_client.async_set_movement_goal.side_effect = ItsMyDogPaymentRequiredError(
        "expired"
    )
    with pytest.raises(HomeAssistantError):
        await hass.services.async_call(
            NUMBER_DOMAIN,
            SERVICE_SET_VALUE,
            {ATTR_ENTITY_ID: goal_num_id, ATTR_VALUE: 100},
            blocking=True,
        )

    mock_api_client.async_set_energy_saving.side_effect = ItsMyDogConnectionError(
        "unreachable"
    )
    with pytest.raises(HomeAssistantError):
        await hass.services.async_call(
            SWITCH_DOMAIN,
            SERVICE_TURN_ON,
            {ATTR_ENTITY_ID: energy_id},
            blocking=True,
        )


async def test_total_walk_distance_accumulation_and_deduplication(
    hass: HomeAssistant,
    mock_api_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    entity_registry: er.EntityRegistry,
) -> None:
    """Total walk distance sums completed walks once, ignores in-progress, and grows."""
    await _setup_integration(hass, mock_config_entry, freezer)

    total_id = _require_entity_id(
        entity_registry, "sensor", f"{TEST_SERIAL}_total_walk_distance"
    )
    # Fixture has 2 completed walks: 1850m + 3200m = 5050m = 5.05 km
    state = _require_state(hass, total_id)
    assert float(state.state) == pytest.approx(5.05)
    assert state.attributes["walks_counted"] == 2

    # In-progress walk (ended_at=None) must NOT be added yet
    existing_trips = list(mock_api_client.async_get_trips.return_value)
    in_progress = TripSummary.from_dict(
        {
            "id": 900003,
            "distance": 400,
            "average_speed": 3,
            "duration_s": 500,
            "started_at": "2026-12-25T11:30:00.000+01:00",
            "ended_at": None,
        }
    )
    mock_api_client.async_get_trips.return_value = [in_progress, *existing_trips]
    await mock_config_entry.runtime_data.devices[TEST_SERIAL].details.async_refresh()
    await hass.async_block_till_done()
    assert float(_require_state(hass, total_id).state) == pytest.approx(5.05)
    assert _require_state(hass, total_id).attributes["walks_counted"] == 2

    # Once walk 900003 finishes at 1450m, it is added once (5050 + 1450 = 6500m = 6.5 km)
    completed = TripSummary.from_dict(
        {
            "id": 900003,
            "distance": 1450,
            "average_speed": 3,
            "duration_s": 1600,
            "started_at": "2026-12-25T11:30:00.000+01:00",
            "ended_at": "2026-12-25T11:56:40.000+01:00",
        }
    )
    mock_api_client.async_get_trips.return_value = [completed, *existing_trips]
    await mock_config_entry.runtime_data.devices[TEST_SERIAL].details.async_refresh()
    await hass.async_block_till_done()
    assert float(_require_state(hass, total_id).state) == pytest.approx(6.5)
    assert _require_state(hass, total_id).attributes["walks_counted"] == 3

    # Another poll with the same trips does not double-count
    await mock_config_entry.runtime_data.devices[TEST_SERIAL].details.async_refresh()
    await hass.async_block_till_done()
    assert float(_require_state(hass, total_id).state) == pytest.approx(6.5)
    assert _require_state(hass, total_id).attributes["walks_counted"] == 3


async def test_total_walk_distance_restores_across_restart(
    hass: HomeAssistant,
    mock_api_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    entity_registry: er.EntityRegistry,
) -> None:
    """Restored walk accumulator keeps prior total and skips already-counted trips."""
    # Pre-seed restore cache with 10,000m already accumulated including trip 900001
    mock_restore_cache_with_extra_data(
        hass,
        [
            (
                State("sensor.buddy_total_walk_distance", "10.00"),
                {
                    "total_distance_m": 10000,
                    "counted_trip_ids": [900001],
                    "walks_counted": 5,
                },
            )
        ],
    )
    await _setup_integration(hass, mock_config_entry, freezer)

    total_id = _require_entity_id(
        entity_registry, "sensor", f"{TEST_SERIAL}_total_walk_distance"
    )
    # Only uncounted trip 900002 (1850m) is added -> 11850m = 11.85 km, walks_counted = 6
    state = _require_state(hass, total_id)
    assert float(state.state) == pytest.approx(11.85)
    assert state.attributes["walks_counted"] == 6


def test_translations_and_manifest_consistency() -> None:
    """Manifest metadata and en/de translation key trees are complete and aligned."""
    manifest = json.loads((COMPONENT_DIR / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["domain"] == DOMAIN
    assert manifest["config_flow"] is True
    assert manifest["categories"] == ["pets"]
    assert manifest["connectivity"] == ["cloud"]
    assert manifest["requirements"] == []
    assert (COMPONENT_DIR / "brand" / "icon.png").is_file()
    assert (COMPONENT_DIR / "brand" / "icon@2x.png").is_file()

    en_keys = _flatten_keys(
        json.loads(
            (COMPONENT_DIR / "translations" / "en.json").read_text(encoding="utf-8")
        )
    )
    de_keys = _flatten_keys(
        json.loads(
            (COMPONENT_DIR / "translations" / "de.json").read_text(encoding="utf-8")
        )
    )
    assert en_keys == de_keys
