"""Shared pytest fixtures for IT'S MY DOG Home Assistant integration tests."""

from collections.abc import Generator
import json
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.itsmydog.api import (
    ActivityDaysResponse,
    Device,
    DeviceStatus,
    DeviceSummary,
    Fence,
    FenceNotificationSetting,
    ItsMyDogApiClient,
    MagicLinkResponse,
    MovementGoal,
    Position,
    TokenCheckResponse,
    TripSummary,
    UserProfile,
)
from custom_components.itsmydog.const import CONF_USER_ID, DOMAIN
from homeassistant.const import CONF_ACCESS_TOKEN, CONF_EMAIL

FIXTURES_DIR = Path(__file__).parent / "fixtures"
TEST_SERIAL = "000000001"
TEST_USER_ID = 100001
TEST_EMAIL = "user@example.com"
TEST_ACCESS_TOKEN = "test-access-token"
TEST_POLLING_TOKEN = "test-polling-token"


def load_synthetic_fixture(name: str) -> dict[str, Any]:
    """Load a synthetic JSON fixture from tests/fixtures/."""
    with (FIXTURES_DIR / name).open(encoding="utf-8") as file:
        data: dict[str, Any] = json.load(file)
    return data


@pytest.fixture
def mock_config_entry() -> MockConfigEntry:
    """Return a synthetic MockConfigEntry for IT'S MY DOG."""
    return MockConfigEntry(
        domain=DOMAIN,
        title=TEST_EMAIL,
        unique_id=str(TEST_USER_ID),
        data={
            CONF_USER_ID: TEST_USER_ID,
            CONF_EMAIL: TEST_EMAIL,
            CONF_ACCESS_TOKEN: TEST_ACCESS_TOKEN,
        },
        options={},
    )


@pytest.fixture
def mock_api_client() -> Generator[AsyncMock]:
    """Return a mocked ItsMyDogApiClient patched across integration & config flow."""
    client = AsyncMock(spec=ItsMyDogApiClient)
    client.has_access_token = True
    client.rate_limit_remaining = 0.0
    client.set_access_token = MagicMock()

    client.async_request_magic_link.return_value = MagicLinkResponse(
        token_valid=False,
        polling_token=TEST_POLLING_TOKEN,
    )
    client.async_check_user_token.return_value = TokenCheckResponse(
        token_valid=True,
        access_token=TEST_ACCESS_TOKEN,
    )
    client.async_get_user.return_value = UserProfile.from_dict(
        load_synthetic_fixture("user.json")
    )
    client.async_get_devices.return_value = [
        DeviceSummary.from_dict(item)
        for item in load_synthetic_fixture("devices.json")["devices"]
    ]
    client.async_get_device.return_value = Device.from_dict(
        load_synthetic_fixture("device.json")
    )
    client.async_get_status.return_value = DeviceStatus.from_dict(
        load_synthetic_fixture("status.json")
    )
    client.async_get_positions.return_value = [
        Position.from_dict(item)
        for item in load_synthetic_fixture("positions.json")["positions"]
    ]
    client.async_get_fences.return_value = [
        Fence.from_dict(item)
        for item in load_synthetic_fixture("fences.json")["fences"]
    ]
    client.async_get_movement_goal.return_value = MovementGoal.from_dict(
        load_synthetic_fixture("movement_goal.json")
    )
    client.async_set_movement_goal.return_value = MovementGoal.from_dict(
        load_synthetic_fixture("movement_goal.json")
    )
    client.async_get_activity_days.return_value = ActivityDaysResponse.from_dict(
        load_synthetic_fixture("activity_days.json")
    )
    client.async_get_trips.return_value = [
        TripSummary.from_dict(item)
        for item in load_synthetic_fixture("trips.json")["trips"]
    ]
    client.async_update_fence_notification_setting.return_value = (
        FenceNotificationSetting(notifications=False, critical=True)
    )

    with (
        patch(
            "custom_components.itsmydog.ItsMyDogApiClient",
            return_value=client,
        ),
        patch(
            "custom_components.itsmydog.config_flow.ItsMyDogApiClient",
            return_value=client,
        ),
    ):
        yield client
