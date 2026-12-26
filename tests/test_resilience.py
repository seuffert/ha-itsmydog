"""Tests for recovery from rate limits, outages, expired plans, and stale data."""

from dataclasses import replace
from datetime import timedelta
from unittest.mock import AsyncMock, patch

from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant.common import MockConfigEntry, async_fire_time_changed

from custom_components.itsmydog.api import (
    DeviceSummary,
    Fence,
    ItsMyDogConnectionError,
    ItsMyDogPaymentRequiredError,
    ItsMyDogRateLimitError,
)
from custom_components.itsmydog.const import CONF_LIVE_TRACKING_SCAN_INTERVAL, DOMAIN
from custom_components.itsmydog.coordinator import (
    ItsMyDogDetailsCoordinator,
    ItsMyDogDeviceCoordinators,
)
from custom_components.itsmydog.diagnostics import async_get_config_entry_diagnostics
from homeassistant.components.button import DOMAIN as BUTTON_DOMAIN, SERVICE_PRESS
from homeassistant.components.switch import DOMAIN as SWITCH_DOMAIN, SERVICE_TURN_ON
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import (
    ATTR_ENTITY_ID,
    CONF_SCAN_INTERVAL,
    STATE_OFF,
    STATE_ON,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
    Platform,
)
from homeassistant.core import HomeAssistant, State
from homeassistant.helpers import (
    device_registry as dr,
    entity_registry as er,
    issue_registry as ir,
)
from homeassistant.helpers.update_coordinator import UpdateFailed

from .conftest import TEST_SERIAL

SECOND_SERIAL = "000000002"


@pytest.fixture(autouse=True)
def fixture_time(freezer: FrozenDateTimeFactory) -> None:
    """Start five minutes after the last synthetic tracker contact."""
    freezer.move_to("2026-12-25T10:20:00+01:00")


async def _setup(
    hass: HomeAssistant, entry: MockConfigEntry
) -> ItsMyDogDeviceCoordinators:
    """Set up the entry and return the first tracker's coordinators."""
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    device: ItsMyDogDeviceCoordinators = entry.runtime_data.devices[TEST_SERIAL]
    return device


def _entity_id(hass: HomeAssistant, platform: Platform, suffix: str) -> str | None:
    """Return the entity ID registered for a unique ID suffix."""
    return er.async_get(hass).async_get_entity_id(
        platform, DOMAIN, f"{TEST_SERIAL}_{suffix}"
    )


def _state(hass: HomeAssistant, platform: Platform, suffix: str) -> State:
    """Return the state of an entity or fail the test."""
    entity_id = _entity_id(hass, platform, suffix)
    assert entity_id is not None
    state = hass.states.get(entity_id)
    assert state is not None
    return state


async def test_expired_plan_does_not_block_other_trackers(
    hass: HomeAssistant,
    mock_api_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """A tracker at HTTP 402 is reported, then added once its plan is active."""
    mock_api_client.async_get_devices.return_value = [
        DeviceSummary(TEST_SERIAL, "Buddy"),
        DeviceSummary(SECOND_SERIAL, "Rex"),
    ]
    fences = mock_api_client.async_get_fences.return_value
    status = mock_api_client.async_get_status.return_value
    expired = True

    async def _fences(serial: str) -> list[Fence]:
        if expired and serial == SECOND_SERIAL:
            raise ItsMyDogPaymentRequiredError
        return list(fences)

    async def _status(serial: str) -> object:
        if expired and serial == SECOND_SERIAL:
            raise ItsMyDogPaymentRequiredError
        return status

    mock_api_client.async_get_fences.side_effect = _fences
    mock_api_client.async_get_status.side_effect = _status

    await _setup(hass, mock_config_entry)
    issue_id = f"no_active_service_{mock_config_entry.entry_id}_2"
    assert list(mock_config_entry.runtime_data.devices) == [TEST_SERIAL]
    assert ir.async_get(hass).async_get_issue(DOMAIN, issue_id) is not None

    expired = False
    freezer.tick(timedelta(minutes=61))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert set(mock_config_entry.runtime_data.devices) == {TEST_SERIAL, SECOND_SERIAL}
    assert ir.async_get(hass).async_get_issue(DOMAIN, issue_id) is None


async def test_plan_expiring_while_running_is_reported_until_renewed(
    hass: HomeAssistant,
    mock_api_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
) -> None:
    """HTTP 402 during polling raises the repair issue; only a renewal clears it."""
    device = await _setup(hass, mock_config_entry)
    issue_id = f"no_active_service_{mock_config_entry.entry_id}_1"

    async def _issue_after_poll(error: type[Exception] | None) -> bool:
        mock_api_client.async_get_status.side_effect = error
        mock_api_client.async_get_fences.side_effect = error
        await device.status.async_refresh()
        await device.details.async_refresh()
        await hass.async_block_till_done()
        return ir.async_get(hass).async_get_issue(DOMAIN, issue_id) is not None

    assert not await _issue_after_poll(ItsMyDogConnectionError)
    assert await _issue_after_poll(ItsMyDogPaymentRequiredError)
    assert await _issue_after_poll(ItsMyDogRateLimitError)
    assert not await _issue_after_poll(None)

    assert await _issue_after_poll(ItsMyDogPaymentRequiredError)
    assert await hass.config_entries.async_unload(mock_config_entry.entry_id)
    assert ir.async_get(hass).async_get_issue(DOMAIN, issue_id) is None


@pytest.mark.parametrize("method", ["async_get_devices", "async_get_trips"])
async def test_setup_retry_waits_for_rate_limit(
    hass: HomeAssistant,
    mock_api_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    method: str,
) -> None:
    """Setup is not retried before the rate-limit cooldown has passed."""
    getattr(mock_api_client, method).side_effect = ItsMyDogRateLimitError(
        retry_after=60.0
    )
    mock_config_entry.add_to_hass(hass)
    with patch("homeassistant.config_entries.async_call_later") as call_later:
        await hass.config_entries.async_setup(mock_config_entry.entry_id)
        await hass.async_block_till_done()

    assert mock_config_entry.state is ConfigEntryState.SETUP_RETRY
    assert call_later.call_args.args[1] >= 60


async def test_backoff_never_polls_faster_and_ignores_skipped_requests(
    hass: HomeAssistant,
    mock_api_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
) -> None:
    """The cap respects long intervals, and local cooldowns are not new failures."""
    interval = timedelta(minutes=360)
    coordinator = ItsMyDogDetailsCoordinator(
        hass, mock_config_entry, mock_api_client, TEST_SERIAL, update_interval=interval
    )
    mock_api_client.async_get_device.side_effect = ItsMyDogRateLimitError(
        retry_after=60.0
    )
    with pytest.raises(UpdateFailed):
        await coordinator._async_update_data()
    assert coordinator.update_interval == interval
    assert coordinator.rate_limit_backoff_count == 1

    mock_api_client.async_get_device.side_effect = ItsMyDogRateLimitError(
        retry_after=30.0, local_cooldown=True
    )
    with pytest.raises(UpdateFailed):
        await coordinator._async_update_data()
    assert coordinator.rate_limit_backoff_count == 1


async def test_failed_polls_keep_recent_location_until_it_expires(
    hass: HomeAssistant,
    mock_api_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """An outage does not trigger zone automations until the position is too old."""
    device = await _setup(hass, mock_config_entry)
    mock_api_client.async_get_status.side_effect = ItsMyDogConnectionError
    await device.status.async_refresh()
    await hass.async_block_till_done()

    assert _state(hass, Platform.SENSOR, "battery").state == STATE_UNAVAILABLE
    assert _state(hass, Platform.BUTTON, "refresh").state != STATE_UNAVAILABLE
    assert _state(hass, Platform.SENSOR, "last_status_sync").state != STATE_UNAVAILABLE
    location = _state(hass, Platform.DEVICE_TRACKER, "location")
    assert location.state != STATE_UNAVAILABLE
    assert _state(hass, Platform.BINARY_SENSOR, "safe_zone_42").state == STATE_ON

    freezer.move_to("2026-12-25T11:21:00+01:00")
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    location = _state(hass, Platform.DEVICE_TRACKER, "location")
    assert location.state == STATE_UNAVAILABLE
    safe_zone = _state(hass, Platform.BINARY_SENSOR, "safe_zone_42")
    assert safe_zone.state == STATE_UNAVAILABLE


async def test_safe_zone_survives_rest_and_expires_only_when_offline(
    hass: HomeAssistant,
    mock_api_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Hours of rest keep the state; the age limit starts once the tracker is offline."""
    device = await _setup(hass, mock_config_entry)
    online = mock_api_client.async_get_status.return_value
    mock_api_client.async_get_positions.return_value = []

    async def _safe_zone_at(time: str) -> str:
        freezer.move_to(f"2026-12-25T{time}:00+01:00")
        await device.status.async_refresh()
        await hass.async_block_till_done()
        return _state(hass, Platform.BINARY_SENSOR, "safe_zone_42").state

    # Connected, but last seen six hours ago.
    assert await _safe_zone_at("16:15") == STATE_ON

    mock_api_client.async_get_status.return_value = replace(online, offline=True)
    assert await _safe_zone_at("16:30") == STATE_ON
    assert await _safe_zone_at("17:14") == STATE_ON
    assert await _safe_zone_at("17:16") == STATE_UNKNOWN

    mock_api_client.async_get_status.return_value = online
    assert await _safe_zone_at("17:30") == STATE_ON


async def test_safe_zone_unknown_when_starting_with_offline_tracker(
    hass: HomeAssistant,
    mock_api_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """After a restart, an old position of an offline tracker is not trusted."""
    mock_api_client.async_get_status.return_value = replace(
        mock_api_client.async_get_status.return_value, offline=True
    )
    freezer.move_to("2026-12-25T16:15:00+01:00")
    await _setup(hass, mock_config_entry)
    assert _state(hass, Platform.BINARY_SENSOR, "safe_zone_42").state == STATE_UNKNOWN


@pytest.mark.parametrize(
    ("durations", "expected"),
    [
        ((None, 120, 60), 60),
        ((None, 120, 240), 120),
        ((10,), 10),
        ((None,), None),
        ((), None),
    ],
)
async def test_default_live_tracking_duration(
    hass: HomeAssistant,
    mock_api_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    durations: tuple[int | None, ...],
    expected: int | None,
) -> None:
    """Live tracking defaults to 60 minutes, or another limited duration if offered."""
    mock_api_client.async_get_device.return_value = replace(
        mock_api_client.async_get_device.return_value,
        live_tracking_durations=durations,
    )
    await _setup(hass, mock_config_entry)
    await hass.services.async_call(
        SWITCH_DOMAIN,
        SERVICE_TURN_ON,
        {ATTR_ENTITY_ID: _entity_id(hass, Platform.SWITCH, "live_tracking")},
        blocking=True,
    )
    mock_api_client.async_set_live_tracking.assert_awaited_once_with(
        TEST_SERIAL, enabled=True, minutes=expected
    )


async def test_safe_zone_ignores_ambiguous_fix_at_boundary(
    hass: HomeAssistant,
    mock_api_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
) -> None:
    """A fix just outside only counts once it is accurate enough."""
    device = await _setup(hass, mock_config_entry)
    # About 111 m north of the center of the 100 m Safe Zone.
    outside = replace(
        mock_api_client.async_get_positions.return_value[0],
        latitude=50.001,
        longitude=8.0,
        h_pos_error=30,
    )
    mock_api_client.async_get_positions.return_value = [outside]
    await device.status.async_refresh()
    await hass.async_block_till_done()
    assert _state(hass, Platform.BINARY_SENSOR, "safe_zone_42").state == STATE_ON

    mock_api_client.async_get_positions.return_value = [replace(outside, h_pos_error=5)]
    await device.status.async_refresh()
    await hass.async_block_till_done()
    assert _state(hass, Platform.BINARY_SENSOR, "safe_zone_42").state == STATE_OFF


async def test_fence_rename_delete_and_recreate(
    hass: HomeAssistant,
    mock_api_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
) -> None:
    """Safe Zone entities follow changes made in the app."""
    device = await _setup(hass, mock_config_entry)
    fences = mock_api_client.async_get_fences.return_value
    entities = (
        (Platform.BINARY_SENSOR, "safe_zone_42"),
        (Platform.SWITCH, "safe_zone_42_notifications"),
    )

    mock_api_client.async_get_fences.return_value = [replace(fences[0], name="Garden")]
    await device.details.async_refresh()
    await hass.async_block_till_done()
    for platform, suffix in entities:
        assert "Garden" in _state(hass, platform, suffix).name

    mock_api_client.async_get_fences.return_value = []
    await device.details.async_refresh()
    await hass.async_block_till_done()
    for platform, suffix in entities:
        assert _entity_id(hass, platform, suffix) is None

    mock_api_client.async_get_fences.return_value = fences
    await device.details.async_refresh()
    await hass.async_block_till_done()
    for platform, suffix in entities:
        assert _state(hass, platform, suffix).state == STATE_ON


async def test_unknown_transmission_mode(
    hass: HomeAssistant,
    mock_api_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
) -> None:
    """A mode added to the API later shows as unknown instead of the old value."""
    device = await _setup(hass, mock_config_entry)
    mock_api_client.async_get_status.return_value = replace(
        mock_api_client.async_get_status.return_value, transmission_mode="new_mode"
    )
    await device.status.async_refresh()
    await hass.async_block_till_done()
    assert _state(hass, Platform.SENSOR, "transmission_mode").state == STATE_UNKNOWN


async def test_diagnostics_after_failed_setup(
    hass: HomeAssistant,
    mock_api_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
) -> None:
    """Diagnostics explain a failed setup instead of crashing."""
    mock_api_client.async_get_devices.side_effect = ItsMyDogConnectionError
    mock_config_entry.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()

    result = await async_get_config_entry_diagnostics(hass, mock_config_entry)
    assert result["entry"]["state"] == "setup_retry"
    assert result["entry"]["error_reason"] == "cannot_connect"


PARTS = {
    "fences": "async_get_fences",
    "movement_goal": "async_get_movement_goal",
    "activity": "async_get_activity_days",
    "trips": "async_get_trips",
}


@pytest.mark.parametrize("part", PARTS)
async def test_failed_part_keeps_other_details_current(
    hass: HomeAssistant,
    mock_api_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    caplog: pytest.LogCaptureFixture,
    part: str,
) -> None:
    """One failing endpoint keeps its old data while the rest still updates."""
    details = (await _setup(hass, mock_config_entry)).details
    before = details.data
    mock_api_client.async_get_device.return_value = replace(before.device, name="Rex")
    endpoint = getattr(mock_api_client, PARTS[part])
    endpoint.side_effect = ItsMyDogConnectionError("HTTP 500")

    await details.async_refresh()
    await details.async_refresh()
    await hass.async_block_till_done()
    assert details.last_update_success
    assert details.data == replace(
        before,
        device=replace(before.device, name="Rex"),
        failed_parts=frozenset({part}),
    )
    sync = _state(hass, Platform.SENSOR, "last_details_sync")
    assert sync.attributes["failed_parts"] == [part]
    assert caplog.text.count(f"Could not update {part}") == 1

    endpoint.side_effect = None
    await details.async_refresh()
    assert not details.data.failed_parts


async def test_rate_limit_on_one_part_still_backs_off(
    hass: HomeAssistant,
    mock_api_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
) -> None:
    """HTTP 429 is never treated as a partial failure."""
    details = (await _setup(hass, mock_config_entry)).details
    mock_api_client.async_get_trips.side_effect = ItsMyDogRateLimitError
    await details.async_refresh()
    assert not details.last_update_success
    assert details.rate_limit_backoff_count == 1


async def test_parts_failing_during_setup_recover(
    hass: HomeAssistant,
    mock_api_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
) -> None:
    """Failed parts at startup neither block setup nor delete Safe Zone entities."""
    await _setup(hass, mock_config_entry)
    fence_entity = _entity_id(hass, Platform.BINARY_SENSOR, "safe_zone_42")
    for method in PARTS.values():
        getattr(mock_api_client, method).side_effect = ItsMyDogConnectionError
    await hass.config_entries.async_reload(mock_config_entry.entry_id)
    await hass.async_block_till_done()

    assert mock_config_entry.state is ConfigEntryState.LOADED
    assert _entity_id(hass, Platform.BINARY_SENSOR, "safe_zone_42") == fence_entity
    goal = _state(hass, Platform.NUMBER, "movement_goal")
    assert goal.state == STATE_UNAVAILABLE

    for method in PARTS.values():
        getattr(mock_api_client, method).side_effect = None
    await mock_config_entry.runtime_data.devices[TEST_SERIAL].details.async_refresh()
    await hass.async_block_till_done()
    assert _state(hass, Platform.BINARY_SENSOR, "safe_zone_42").state == STATE_ON
    goal = _state(hass, Platform.NUMBER, "movement_goal")
    assert goal.state != STATE_UNAVAILABLE


async def test_refresh_button_detects_added_and_removed_trackers(
    hass: HomeAssistant,
    mock_api_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
) -> None:
    """Tracker changes are applied by the button, but not by regular polling."""
    device = await _setup(hass, mock_config_entry)
    buddy = DeviceSummary(TEST_SERIAL, "Buddy")
    registry = dr.async_get(hass)

    async def _press() -> None:
        await hass.services.async_call(
            BUTTON_DOMAIN,
            SERVICE_PRESS,
            {ATTR_ENTITY_ID: _entity_id(hass, Platform.BUTTON, "refresh")},
            blocking=True,
        )
        await hass.async_block_till_done()

    def _serials() -> set[str | None]:
        return {
            entry.serial_number
            for entry in dr.async_entries_for_config_entry(
                registry, mock_config_entry.entry_id
            )
        }

    mock_api_client.async_get_devices.return_value = [
        buddy,
        DeviceSummary(SECOND_SERIAL, "Rex"),
    ]
    await device.status.async_refresh()
    await device.details.async_refresh()
    await hass.async_block_till_done()
    assert _serials() == {TEST_SERIAL}

    await _press()
    assert _serials() == {TEST_SERIAL, SECOND_SERIAL}

    mock_api_client.async_get_devices.return_value = [buddy]
    await _press()
    assert _serials() == {TEST_SERIAL}


async def test_serial_number_not_logged(
    hass: HomeAssistant,
    mock_api_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Poll failures are logged without the tracker serial number."""
    device = await _setup(hass, mock_config_entry)
    mock_api_client.async_get_status.side_effect = ItsMyDogRateLimitError
    mock_api_client.async_get_device.side_effect = ItsMyDogConnectionError
    await device.status.async_refresh()
    await device.details.async_refresh()
    await hass.async_block_till_done()
    assert "itsmydog tracker 1 status" in caplog.text
    assert "itsmydog tracker 1 details" in caplog.text
    assert TEST_SERIAL not in caplog.text


async def test_live_tracking_polls_faster_until_it_ends(
    hass: HomeAssistant,
    mock_api_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Turning live tracking on speeds up status polling only while it is active."""
    device = await _setup(hass, mock_config_entry)
    get_status = mock_api_client.async_get_status
    inactive = get_status.return_value
    active = replace(
        inactive, live_tracking=replace(inactive.live_tracking, enabled=True)
    )
    assert device.status.update_interval == timedelta(minutes=15)

    get_status.return_value = active
    await hass.services.async_call(
        SWITCH_DOMAIN,
        SERVICE_TURN_ON,
        {ATTR_ENTITY_ID: _entity_id(hass, Platform.SWITCH, "live_tracking")},
        blocking=True,
    )
    await hass.async_block_till_done()
    assert device.status.update_interval == timedelta(minutes=2)
    assert device.details.update_interval == timedelta(minutes=60)

    get_status.reset_mock()
    get_status.return_value = inactive
    freezer.tick(timedelta(minutes=2, seconds=5))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    get_status.assert_awaited_once()
    assert device.status.update_interval == timedelta(minutes=15)


async def test_rate_limit_during_live_tracking_backs_off_from_normal_interval(
    hass: HomeAssistant,
    mock_api_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
) -> None:
    """HTTP 429 leaves fast polling at once and returns to it after recovery."""
    status = mock_api_client.async_get_status.return_value
    mock_api_client.async_get_status.return_value = replace(
        status, live_tracking=replace(status.live_tracking, enabled=True)
    )
    device = await _setup(hass, mock_config_entry)
    assert device.status.update_interval == timedelta(minutes=2)

    mock_api_client.async_get_status.side_effect = ItsMyDogRateLimitError
    await device.status.async_refresh()
    assert device.status.update_interval == timedelta(minutes=30)

    mock_api_client.async_get_status.side_effect = None
    await device.status.async_refresh()
    assert device.status.update_interval == timedelta(minutes=2)


async def test_live_tracking_never_slows_polling_down(
    hass: HomeAssistant,
    mock_api_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
) -> None:
    """A shorter normal interval wins over the live tracking interval."""
    status = mock_api_client.async_get_status.return_value
    mock_api_client.async_get_status.return_value = replace(
        status, live_tracking=replace(status.live_tracking, enabled=True)
    )
    mock_config_entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(
        mock_config_entry,
        options={CONF_SCAN_INTERVAL: 1, CONF_LIVE_TRACKING_SCAN_INTERVAL: 5},
    )
    assert await hass.config_entries.async_setup(mock_config_entry.entry_id)
    device = mock_config_entry.runtime_data.devices[TEST_SERIAL]
    assert device.status.update_interval == timedelta(minutes=1)
