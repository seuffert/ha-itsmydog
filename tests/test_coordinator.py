"""Tests for IT'S MY DOG coordinators, incremental polling, and 429 backoff."""

from datetime import timedelta
from unittest.mock import AsyncMock

import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.itsmydog.api import (
    DeviceStatus,
    ItsMyDogAuthError,
    ItsMyDogPaymentRequiredError,
    ItsMyDogRateLimitError,
    Position,
)
from custom_components.itsmydog.const import MAX_RATE_LIMIT_BACKOFF_SECONDS
from custom_components.itsmydog.coordinator import (
    ItsMyDogDetailsCoordinator,
    ItsMyDogStatusCoordinator,
)
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import UpdateFailed

from .conftest import TEST_SERIAL, load_synthetic_fixture


async def test_status_coordinator_exponential_backoff_and_recovery(
    hass: HomeAssistant,
    mock_api_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
) -> None:
    """HTTP 429 doubles update_interval exponentially (capped at 2h) and resets on 200."""
    base_interval = timedelta(minutes=15)
    coordinator = ItsMyDogStatusCoordinator(
        hass,
        mock_config_entry,
        mock_api_client,
        TEST_SERIAL,
        update_interval=base_interval,
    )

    # First rate limit: 15m * 2^1 = 30m
    mock_api_client.async_get_status.side_effect = ItsMyDogRateLimitError(
        retry_after=60.0
    )
    with pytest.raises(UpdateFailed):
        await coordinator._async_update_data()
    assert coordinator.rate_limit_backoff_count == 1
    assert coordinator.update_interval == timedelta(minutes=30)

    # Second rate limit: 15m * 2^2 = 60m
    with pytest.raises(UpdateFailed):
        await coordinator._async_update_data()
    assert coordinator.rate_limit_backoff_count == 2
    assert coordinator.update_interval == timedelta(minutes=60)

    # Third rate limit: 15m * 2^3 = 120m (hits 2h cap)
    with pytest.raises(UpdateFailed):
        await coordinator._async_update_data()
    assert coordinator.rate_limit_backoff_count == 3
    assert coordinator.update_interval == timedelta(
        seconds=MAX_RATE_LIMIT_BACKOFF_SECONDS
    )

    # Fourth rate limit stays capped at 2h
    with pytest.raises(UpdateFailed):
        await coordinator._async_update_data()
    assert coordinator.update_interval == timedelta(
        seconds=MAX_RATE_LIMIT_BACKOFF_SECONDS
    )

    # First successful response resets backoff back to base_interval
    mock_api_client.async_get_status.side_effect = None
    mock_api_client.async_get_status.return_value = DeviceStatus.from_dict(
        load_synthetic_fixture("status.json")
    )
    data = await coordinator._async_update_data()
    assert data.status.battery == 78
    assert coordinator.rate_limit_backoff_count == 0
    assert coordinator.update_interval == base_interval


async def test_coordinator_auth_and_payment_errors(
    hass: HomeAssistant,
    mock_api_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
) -> None:
    """HTTP 401 raises ConfigEntryAuthFailed while HTTP 402 raises UpdateFailed only."""
    coordinator = ItsMyDogStatusCoordinator(
        hass,
        mock_config_entry,
        mock_api_client,
        TEST_SERIAL,
        update_interval=timedelta(minutes=15),
    )

    mock_api_client.async_get_status.side_effect = ItsMyDogAuthError("unauthorized")
    with pytest.raises(ConfigEntryAuthFailed):
        await coordinator._async_update_data()

    mock_api_client.async_get_status.side_effect = ItsMyDogPaymentRequiredError(
        "expired subscription"
    )
    with pytest.raises(UpdateFailed) as exc_info:
        await coordinator._async_update_data()
    assert not isinstance(exc_info.value, ConfigEntryAuthFailed)


async def test_status_coordinator_uses_incremental_positions(
    hass: HomeAssistant,
    mock_api_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
) -> None:
    """Subsequent polls pass ?from=<last_received_at> and retain previous fix if empty."""
    positions = [
        Position.from_dict(item)
        for item in load_synthetic_fixture("positions.json")["positions"]
    ]
    mock_api_client.async_get_positions.side_effect = [positions, []]

    coordinator = ItsMyDogStatusCoordinator(
        hass,
        mock_config_entry,
        mock_api_client,
        TEST_SERIAL,
        update_interval=timedelta(minutes=15),
    )

    first = await coordinator._async_update_data()
    assert first.latest_position is not None
    assert first.latest_position.received_at_raw == "2026-12-25T10:15:00.250+01:00"
    mock_api_client.async_get_positions.assert_called_with(TEST_SERIAL, since=None)

    second = await coordinator._async_update_data()
    assert second.latest_position == first.latest_position
    mock_api_client.async_get_positions.assert_called_with(
        TEST_SERIAL,
        since="2026-12-25T10:15:00.250+01:00",
    )


async def test_details_coordinator_fetches_fences_despite_geofence_feature_false(
    hass: HomeAssistant,
    mock_api_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
) -> None:
    """Details coordinator always queries /fences even when features.geofence is False."""
    coordinator = ItsMyDogDetailsCoordinator(
        hass,
        mock_config_entry,
        mock_api_client,
        TEST_SERIAL,
        update_interval=timedelta(minutes=60),
    )

    data = await coordinator._async_update_data()
    assert data.device.features.geofence is False
    assert len(data.fences) == 1
    assert data.fences[0].name == "Home"
    mock_api_client.async_get_fences.assert_awaited_once_with(TEST_SERIAL)
