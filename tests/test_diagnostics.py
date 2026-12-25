"""Tests for IT'S MY DOG diagnostics download and PII redaction."""

import json
from unittest.mock import AsyncMock

from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.components.diagnostics import (
    get_diagnostics_for_config_entry,
    get_diagnostics_for_device,
)
from pytest_homeassistant.typing import ClientSessionGenerator

from custom_components.itsmydog.const import DOMAIN
from homeassistant.components.diagnostics import REDACTED
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr

from .conftest import TEST_ACCESS_TOKEN, TEST_EMAIL, TEST_SERIAL, TEST_USER_ID


async def test_config_entry_and_device_diagnostics_redact_pii(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    mock_api_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
) -> None:
    """Diagnostics expose sync metadata/capabilities and redact all personal data."""
    mock_config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()

    entry_diag = await get_diagnostics_for_config_entry(
        hass, hass_client, mock_config_entry
    )
    assert entry_diag["entry"]["data"]["access_token"] == REDACTED
    assert entry_diag["entry"]["data"]["email"] == REDACTED
    assert entry_diag["entry"]["data"]["user_id"] == REDACTED
    assert entry_diag["devices_count"] == 1

    device_payload = entry_diag["devices"][0]
    assert device_payload["coordinators"]["status"]["last_update_success"] is True
    assert device_payload["coordinators"]["status"]["last_sync_at"] is not None
    assert device_payload["coordinators"]["details"]["last_update_success"] is True
    assert device_payload["device"]["serialnumber"] == REDACTED
    assert device_payload["device"]["icon"] == REDACTED
    assert device_payload["device"]["movement_sending_interval"] == {
        "base": 300,
        "live_tracking": 15,
        "energy_saving": 600,
    }
    assert device_payload["latest_position"]["latitude"] == REDACTED
    assert device_payload["latest_position"]["longitude"] == REDACTED
    assert device_payload["latest_position"]["h_pos_error"] == 5
    assert device_payload["fences_count"] == 1
    assert device_payload["recent_trips_count"] == 2

    device_registry = dr.async_get(hass)
    device = device_registry.async_get_device_by_identifier(
        (DOMAIN, TEST_SERIAL), mock_config_entry.entry_id
    )
    assert device is not None
    dev_diag = await get_diagnostics_for_device(
        hass, hass_client, mock_config_entry, device
    )
    assert dev_diag["device"]["status"]["battery"] == 78

    # Ensure zero PII leaks anywhere in serialized diagnostics output
    serialized = json.dumps({"entry": entry_diag, "device": dev_diag})
    for secret in (
        TEST_ACCESS_TOKEN,
        TEST_EMAIL,
        str(TEST_USER_ID),
        TEST_SERIAL,
        "Buddy",
        "Home",
        "50.0002",
        "8.0001",
        "50.000000",
        "https://example.invalid/icons/buddy.png",
    ):
        assert secret not in serialized, (
            f"Unredacted PII found in diagnostics: {secret}"
        )
