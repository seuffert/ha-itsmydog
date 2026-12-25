"""The IT'S MY DOG integration for Home Assistant."""

from datetime import timedelta
import logging

from homeassistant.const import CONF_ACCESS_TOKEN, CONF_SCAN_INTERVAL
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import ItsMyDogApiClient, ItsMyDogAuthError, ItsMyDogError
from .const import (
    CONF_DETAILS_SCAN_INTERVAL,
    DEFAULT_DETAILS_SCAN_INTERVAL_MINUTES,
    DEFAULT_SCAN_INTERVAL_MINUTES,
    DOMAIN,
    PLATFORMS,
)
from .coordinator import (
    ItsMyDogConfigEntry,
    ItsMyDogDetailsCoordinator,
    ItsMyDogDeviceCoordinators,
    ItsMyDogRuntimeData,
    ItsMyDogStatusCoordinator,
)

_LOGGER = logging.getLogger(__name__)

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ItsMyDogConfigEntry,
) -> bool:
    """Set up IT'S MY DOG from a config entry."""
    session = async_get_clientsession(hass)
    client = ItsMyDogApiClient(
        session=session,
        access_token=entry.data[CONF_ACCESS_TOKEN],
    )

    try:
        summaries = await client.async_get_devices()
    except ItsMyDogAuthError as err:
        raise ConfigEntryAuthFailed(
            translation_domain=DOMAIN,
            translation_key="invalid_auth",
        ) from err
    except ItsMyDogError as err:
        raise ConfigEntryNotReady(
            translation_domain=DOMAIN,
            translation_key="cannot_connect",
        ) from err

    fast_interval = timedelta(
        minutes=entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL_MINUTES)
    )
    slow_interval = timedelta(
        minutes=entry.options.get(
            CONF_DETAILS_SCAN_INTERVAL, DEFAULT_DETAILS_SCAN_INTERVAL_MINUTES
        )
    )

    devices: dict[str, ItsMyDogDeviceCoordinators] = {}
    for summary in summaries:
        serial = summary.serialnumber
        details_coordinator = ItsMyDogDetailsCoordinator(
            hass,
            entry,
            client,
            serial,
            update_interval=slow_interval,
        )
        status_coordinator = ItsMyDogStatusCoordinator(
            hass,
            entry,
            client,
            serial,
            update_interval=fast_interval,
        )
        # Load details first so device metadata and capabilities are ready for platforms.
        await details_coordinator.async_config_entry_first_refresh()
        await status_coordinator.async_config_entry_first_refresh()

        device_coordinators = ItsMyDogDeviceCoordinators(
            serialnumber=serial,
            status=status_coordinator,
            details=details_coordinator,
        )
        device_coordinators.initialize_default_duration()
        devices[serial] = device_coordinators

    entry.runtime_data = ItsMyDogRuntimeData(
        client=client,
        devices=devices,
    )

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(
    hass: HomeAssistant,
    entry: ItsMyDogConfigEntry,
) -> bool:
    """Unload an IT'S MY DOG config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
