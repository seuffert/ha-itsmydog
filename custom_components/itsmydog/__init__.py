"""The IT'S MY DOG integration for Home Assistant."""

from datetime import datetime, timedelta
from functools import partial
import logging
import re
from typing import Any

from homeassistant.const import CONF_ACCESS_TOKEN, CONF_SCAN_INTERVAL
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady
from homeassistant.helpers import (
    config_validation as cv,
    device_registry as dr,
    entity_registry as er,
    issue_registry as ir,
)
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import async_track_time_interval

from .api import (
    DeviceSummary,
    ItsMyDogApiClient,
    ItsMyDogAuthError,
    ItsMyDogError,
    ItsMyDogPaymentRequiredError,
    ItsMyDogRateLimitError,
)
from .const import (
    CONF_DETAILS_SCAN_INTERVAL,
    CONF_LIVE_TRACKING_SCAN_INTERVAL,
    CONF_MAX_POSITION_AGE,
    DEFAULT_DETAILS_SCAN_INTERVAL_MINUTES,
    DEFAULT_LIVE_TRACKING_SCAN_INTERVAL_MINUTES,
    DEFAULT_MAX_POSITION_AGE_MINUTES,
    DEFAULT_SCAN_INTERVAL_MINUTES,
    DOMAIN,
    PLATFORMS,
)
from .coordinator import (
    ItsMyDogBaseCoordinator,
    ItsMyDogConfigEntry,
    ItsMyDogDetailsCoordinator,
    ItsMyDogDeviceCoordinators,
    ItsMyDogRuntimeData,
    ItsMyDogStatusCoordinator,
)

_LOGGER = logging.getLogger(__name__)

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


@callback
def _async_remove_deleted_fences(
    hass: HomeAssistant,
    entry: ItsMyDogConfigEntry,
    device_coordinators: ItsMyDogDeviceCoordinators,
) -> None:
    """Remove entities of Safe Zones that no longer exist in the account."""
    if "fences" in device_coordinators.details.data.failed_parts:
        return
    fence_ids = {fence.id for fence in device_coordinators.details.data.fences}
    pattern = re.compile(
        rf"{re.escape(device_coordinators.serialnumber)}_safe_zone_(\d+)(_notifications)?"
    )
    registry = er.async_get(hass)
    for entity in er.async_entries_for_config_entry(registry, entry.entry_id):
        match = pattern.fullmatch(entity.unique_id)
        if match is not None and int(match[1]) not in fence_ids:
            registry.async_remove(entity.entity_id)


@callback
def _async_remove_deleted_trackers(
    hass: HomeAssistant,
    entry: ItsMyDogConfigEntry,
    account_serialnumbers: frozenset[str],
) -> None:
    """Remove devices of trackers that are no longer in the account."""
    current = {(DOMAIN, serial) for serial in account_serialnumbers}
    registry = dr.async_get(hass)
    for device in dr.async_entries_for_config_entry(registry, entry.entry_id):
        if device.identifiers.isdisjoint(current):
            registry.async_remove_device(device.id)


def _inactive_plan_issue_id(entry: ItsMyDogConfigEntry, tracker_number: int) -> str:
    """Return the repair issue ID for a tracker without a service plan.

    Diagnostics downloads include issue IDs, so it leaves out the serial number.
    """
    return f"no_active_service_{entry.entry_id}_{tracker_number}"


@callback
def _async_create_inactive_plan_issue(
    hass: HomeAssistant, issue_id: str, name: str
) -> None:
    """Tell the user that a tracker has no active service plan."""
    ir.async_create_issue(
        hass,
        DOMAIN,
        issue_id,
        is_fixable=False,
        severity=ir.IssueSeverity.WARNING,
        translation_key="no_active_service",
        translation_placeholders={"name": name},
    )


@callback
def _async_watch_active_tracker(
    hass: HomeAssistant,
    entry: ItsMyDogConfigEntry,
    device_coordinators: ItsMyDogDeviceCoordinators,
    tracker_number: int,
) -> None:
    """Report when a running tracker's service plan expires, until it is renewed."""
    issue_id = _inactive_plan_issue_id(entry, tracker_number)
    coordinators = (device_coordinators.status, device_coordinators.details)

    @callback
    def _async_update_issue() -> None:
        if any(_has_no_active_service(coordinator) for coordinator in coordinators):
            _async_create_inactive_plan_issue(
                hass, issue_id, device_coordinators.details.data.device.name
            )
        # Other errors say nothing about the plan, so they keep an existing issue.
        elif all(coordinator.last_update_success for coordinator in coordinators):
            ir.async_delete_issue(hass, DOMAIN, issue_id)

    for coordinator in coordinators:
        entry.async_on_unload(coordinator.async_add_listener(_async_update_issue))
    entry.async_on_unload(lambda: ir.async_delete_issue(hass, DOMAIN, issue_id))


@callback
def _async_watch_inactive_tracker(
    hass: HomeAssistant,
    entry: ItsMyDogConfigEntry,
    client: ItsMyDogApiClient,
    summary: DeviceSummary,
    *,
    interval: timedelta,
    tracker_number: int,
) -> None:
    """Report a tracker without a service plan and reload once it is active again."""
    issue_id = _inactive_plan_issue_id(entry, tracker_number)
    _async_create_inactive_plan_issue(hass, issue_id, summary.name)

    async def _async_check(_now: datetime) -> None:
        try:
            await client.async_get_status(summary.serialnumber)
        except ItsMyDogAuthError:
            entry.async_start_reauth(hass)
            return
        except ItsMyDogError as err:
            _LOGGER.debug("Tracker is still inactive: %s", type(err).__name__)
            return
        hass.config_entries.async_schedule_reload(entry.entry_id)

    entry.async_on_unload(async_track_time_interval(hass, _async_check, interval))
    entry.async_on_unload(lambda: ir.async_delete_issue(hass, DOMAIN, issue_id))


def _has_no_active_service(coordinator: ItsMyDogBaseCoordinator[Any]) -> bool:
    """Return True if the coordinator's last poll failed with HTTP 402."""
    error = coordinator.last_exception
    return (
        not coordinator.last_update_success
        and error is not None
        and isinstance(error.__cause__, ItsMyDogPaymentRequiredError)
    )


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
    except ItsMyDogRateLimitError as err:
        raise ConfigEntryNotReady(
            translation_domain=DOMAIN,
            translation_key="rate_limited",
            retry_after=err.retry_after,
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
    live_tracking_interval = timedelta(
        minutes=entry.options.get(
            CONF_LIVE_TRACKING_SCAN_INTERVAL,
            DEFAULT_LIVE_TRACKING_SCAN_INTERVAL_MINUTES,
        )
    )
    max_position_age = timedelta(
        minutes=entry.options.get(
            CONF_MAX_POSITION_AGE, DEFAULT_MAX_POSITION_AGE_MINUTES
        )
    )

    account_serialnumbers = frozenset(summary.serialnumber for summary in summaries)
    _async_remove_deleted_trackers(hass, entry, account_serialnumbers)

    devices: dict[str, ItsMyDogDeviceCoordinators] = {}
    for tracker_number, summary in enumerate(summaries, start=1):
        serial = summary.serialnumber
        details_coordinator = ItsMyDogDetailsCoordinator(
            hass,
            entry,
            client,
            serial,
            update_interval=slow_interval,
            tracker_number=tracker_number,
        )
        status_coordinator = ItsMyDogStatusCoordinator(
            hass,
            entry,
            client,
            serial,
            update_interval=fast_interval,
            live_tracking_interval=live_tracking_interval,
            max_position_age=max_position_age,
            tracker_number=tracker_number,
        )
        # Load details first so device metadata and capabilities are ready for platforms.
        try:
            await details_coordinator.async_config_entry_first_refresh()
            await status_coordinator.async_config_entry_first_refresh()
        except ConfigEntryNotReady:
            if not (
                _has_no_active_service(details_coordinator)
                or _has_no_active_service(status_coordinator)
            ):
                raise
            # One expired plan must not block the other trackers.
            _LOGGER.warning("Skipping a tracker without an active service plan")
            _async_watch_inactive_tracker(
                hass,
                entry,
                client,
                summary,
                interval=slow_interval,
                tracker_number=tracker_number,
            )
            continue

        device_coordinators = ItsMyDogDeviceCoordinators(
            serialnumber=serial,
            status=status_coordinator,
            details=details_coordinator,
        )
        device_coordinators.initialize_default_duration()
        devices[serial] = device_coordinators

        remove_deleted_fences = partial(
            _async_remove_deleted_fences, hass, entry, device_coordinators
        )
        remove_deleted_fences()
        entry.async_on_unload(
            details_coordinator.async_add_listener(remove_deleted_fences)
        )
        _async_watch_active_tracker(hass, entry, device_coordinators, tracker_number)

    entry.runtime_data = ItsMyDogRuntimeData(
        client=client,
        devices=devices,
        account_serialnumbers=account_serialnumbers,
    )

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(
    hass: HomeAssistant,
    entry: ItsMyDogConfigEntry,
) -> bool:
    """Unload an IT'S MY DOG config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
