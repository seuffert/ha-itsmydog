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
from custom_components.itsmydog.const import DOMAIN
from custom_components.itsmydog.coordinator import (
    ItsMyDogDetailsCoordinator,
    ItsMyDogDeviceCoordinators,
)
from custom_components.itsmydog.diagnostics import async_get_config_entry_diagnostics
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import (
    STATE_OFF,
    STATE_ON,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
    Platform,
)
from homeassistant.core import HomeAssistant, State
from homeassistant.helpers import entity_registry as er, issue_registry as ir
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
    issue_id = f"no_active_service_{SECOND_SERIAL}"
    assert list(mock_config_entry.runtime_data.devices) == [TEST_SERIAL]
    assert ir.async_get(hass).async_get_issue(DOMAIN, issue_id) is not None

    expired = False
    freezer.tick(timedelta(minutes=61))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert set(mock_config_entry.runtime_data.devices) == {TEST_SERIAL, SECOND_SERIAL}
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

    freezer.move_to("2026-12-25T11:16:00+01:00")
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    location = _state(hass, Platform.DEVICE_TRACKER, "location")
    assert location.state == STATE_UNAVAILABLE
    safe_zone = _state(hass, Platform.BINARY_SENSOR, "safe_zone_42")
    assert safe_zone.state == STATE_UNAVAILABLE


async def test_safe_zone_unknown_when_tracker_goes_silent(
    hass: HomeAssistant,
    mock_api_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Successful polls keep a resting tracker current, but not a silent one."""
    device = await _setup(hass, mock_config_entry)
    status = mock_api_client.async_get_status.return_value
    mock_api_client.async_get_positions.return_value = []

    freezer.move_to("2026-12-25T11:10:00+01:00")
    mock_api_client.async_get_status.return_value = replace(
        status, last_seen_at=status.last_seen_at + timedelta(minutes=50)
    )
    await device.status.async_refresh()
    freezer.move_to("2026-12-25T11:50:00+01:00")
    await device.status.async_refresh()
    await hass.async_block_till_done()
    assert _state(hass, Platform.BINARY_SENSOR, "safe_zone_42").state == STATE_ON

    freezer.move_to("2026-12-25T12:06:00+01:00")
    await device.status.async_refresh()
    await hass.async_block_till_done()
    assert _state(hass, Platform.BINARY_SENSOR, "safe_zone_42").state == STATE_UNKNOWN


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
