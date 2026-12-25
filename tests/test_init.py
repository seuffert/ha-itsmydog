"""Tests for IT'S MY DOG integration setup, unload, and device registration."""

from unittest.mock import AsyncMock

from pytest_homeassistant.common import MockConfigEntry

from custom_components.itsmydog.api import ItsMyDogAuthError, ItsMyDogConnectionError
from custom_components.itsmydog.const import DOMAIN, MANUFACTURER
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr

from .conftest import TEST_SERIAL


async def test_load_and_unload_entry(
    hass: HomeAssistant,
    mock_api_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    device_registry: dr.DeviceRegistry,
) -> None:
    """Integration loads, registers the tracker device, and unloads cleanly."""
    mock_config_entry.add_to_hass(hass)

    assert await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()
    assert mock_config_entry.state is ConfigEntryState.LOADED

    device = device_registry.async_get_device_by_identifier(
        (DOMAIN, TEST_SERIAL), mock_config_entry.entry_id
    )
    assert device is not None
    assert device.name == "Buddy"
    assert device.manufacturer == MANUFACTURER
    assert device.serial_number == TEST_SERIAL
    assert device.hw_version == "2.1"

    assert await hass.config_entries.async_unload(mock_config_entry.entry_id)
    await hass.async_block_till_done()
    entry = hass.config_entries.async_get_entry(mock_config_entry.entry_id)
    assert entry is not None
    assert entry.state is ConfigEntryState.NOT_LOADED


async def test_setup_auth_error_starts_reauth(
    hass: HomeAssistant,
    mock_api_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
) -> None:
    """HTTP 401 during setup fails with SETUP_ERROR and triggers reauth."""
    mock_api_client.async_get_devices.side_effect = ItsMyDogAuthError("expired")
    mock_config_entry.add_to_hass(hass)

    assert not await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()
    assert mock_config_entry.state is ConfigEntryState.SETUP_ERROR

    reauth_flows = [
        flow
        for flow in hass.config_entries.flow.async_progress()
        if flow["handler"] == DOMAIN and flow["context"]["source"] == "reauth"
    ]
    assert len(reauth_flows) == 1


async def test_setup_connection_error_retries(
    hass: HomeAssistant,
    mock_api_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
) -> None:
    """Connection errors during setup put the entry into SETUP_RETRY."""
    mock_api_client.async_get_devices.side_effect = ItsMyDogConnectionError("timeout")
    mock_config_entry.add_to_hass(hass)

    assert not await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()
    assert mock_config_entry.state is ConfigEntryState.SETUP_RETRY
