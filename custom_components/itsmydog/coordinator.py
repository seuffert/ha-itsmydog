"""DataUpdateCoordinators and runtime data for the IT'S MY DOG integration."""

from dataclasses import dataclass
from datetime import datetime, timedelta
import logging
from typing import override

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import (
    ActivityDaysResponse,
    Device,
    DeviceStatus,
    Fence,
    ItsMyDogApiClient,
    ItsMyDogAuthError,
    ItsMyDogError,
    ItsMyDogNotFoundError,
    ItsMyDogPaymentRequiredError,
    ItsMyDogRateLimitError,
    MovementGoal,
    Position,
    TripSummary,
)
from .const import (
    DOMAIN,
    LIVE_TRACKING_DURATION_INDEFINITE,
    MAX_RATE_LIMIT_BACKOFF_SECONDS,
    TRIPS_LOOKBACK_DAYS,
)

_LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class ItsMyDogStatusData:
    """Fast-poll snapshot of tracker status and latest GPS position."""

    status: DeviceStatus
    latest_position: Position | None


@dataclass(frozen=True, slots=True)
class ItsMyDogDetailsData:
    """Slow-poll snapshot of tracker metadata, fences, activity, and trips."""

    device: Device
    fences: tuple[Fence, ...]
    movement_goal: MovementGoal | None
    activity: ActivityDaysResponse | None
    trips: tuple[TripSummary, ...]


def format_duration_option(minutes: int | None) -> str:
    """Format a live tracking duration value into a select option string."""
    if minutes is None:
        return LIVE_TRACKING_DURATION_INDEFINITE
    return str(minutes)


def parse_duration_option(option: str) -> int | None:
    """Parse a select option string back into API minutes (or None for indefinite)."""
    if option == LIVE_TRACKING_DURATION_INDEFINITE:
        return None
    return int(option)


class ItsMyDogBaseCoordinator[DataT](DataUpdateCoordinator[DataT]):
    """Shared coordinator with automatic exponential backoff on HTTP 429."""

    config_entry: ItsMyDogConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        config_entry: ItsMyDogConfigEntry,
        client: ItsMyDogApiClient,
        serialnumber: str,
        *,
        name_suffix: str,
        update_interval: timedelta,
    ) -> None:
        """Initialize the coordinator with a base update interval."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=config_entry,
            name=f"{DOMAIN}_{serialnumber}_{name_suffix}",
            update_interval=update_interval,
        )
        self.client = client
        self.serialnumber = serialnumber
        self._base_update_interval = update_interval
        self._rate_limit_backoff_count = 0
        self._last_sync_at: datetime | None = None

    @property
    def base_update_interval(self) -> timedelta:
        """Return the configured base polling interval without backoff."""
        return self._base_update_interval

    @property
    def rate_limit_backoff_count(self) -> int:
        """Return the current consecutive rate-limit backoff step count."""
        return self._rate_limit_backoff_count

    @property
    def last_sync_at(self) -> datetime | None:
        """Return the UTC timestamp of the last successful API sync."""
        return self._last_sync_at

    async def _async_fetch_data(self) -> DataT:
        """Fetch coordinator-specific data from the API."""
        raise NotImplementedError

    @override
    async def _async_update_data(self) -> DataT:
        """Fetch data with unified auth, payment, connection, and 429 backoff handling."""
        try:
            data = await self._async_fetch_data()
        except ItsMyDogAuthError as err:
            raise ConfigEntryAuthFailed(
                translation_domain=DOMAIN,
                translation_key="invalid_auth",
            ) from err
        except ItsMyDogPaymentRequiredError as err:
            raise UpdateFailed(
                translation_domain=DOMAIN,
                translation_key="payment_required",
            ) from err
        except ItsMyDogRateLimitError as err:
            self._rate_limit_backoff_count += 1
            exponential = self._base_update_interval.total_seconds() * (
                2**self._rate_limit_backoff_count
            )
            delay_seconds = min(float(MAX_RATE_LIMIT_BACKOFF_SECONDS), exponential)
            if err.retry_after is not None:
                delay_seconds = min(
                    float(MAX_RATE_LIMIT_BACKOFF_SECONDS),
                    max(delay_seconds, err.retry_after),
                )
            self.update_interval = timedelta(seconds=delay_seconds)
            _LOGGER.warning(
                "Rate limited by IT'S MY DOG API for %s (attempt %d); "
                "backing off polling interval to %.0fs",
                self.name,
                self._rate_limit_backoff_count,
                delay_seconds,
            )
            raise UpdateFailed(
                translation_domain=DOMAIN,
                translation_key="rate_limited",
            ) from err
        except ItsMyDogError as err:
            raise UpdateFailed(
                translation_domain=DOMAIN,
                translation_key="cannot_connect",
            ) from err

        if self._rate_limit_backoff_count > 0:
            _LOGGER.info(
                "IT'S MY DOG API recovered for %s; restoring polling interval to %.0fs",
                self.name,
                self._base_update_interval.total_seconds(),
            )
            self._rate_limit_backoff_count = 0
            self.update_interval = self._base_update_interval

        self._last_sync_at = dt_util.utcnow()
        return data


class ItsMyDogStatusCoordinator(ItsMyDogBaseCoordinator[ItsMyDogStatusData]):
    """Fast-poll coordinator fetching tracker status and incremental positions."""

    def __init__(
        self,
        hass: HomeAssistant,
        config_entry: ItsMyDogConfigEntry,
        client: ItsMyDogApiClient,
        serialnumber: str,
        update_interval: timedelta,
    ) -> None:
        """Initialize the fast status & position coordinator."""
        super().__init__(
            hass,
            config_entry,
            client,
            serialnumber,
            name_suffix="status",
            update_interval=update_interval,
        )
        self._last_received_at: str | None = None
        self._latest_position: Position | None = None

    @override
    async def _async_fetch_data(self) -> ItsMyDogStatusData:
        """Fetch status and incremental GPS positions (2 lightweight API calls)."""
        status = await self.client.async_get_status(self.serialnumber)
        positions = await self.client.async_get_positions(
            self.serialnumber,
            since=self._last_received_at,
        )
        if positions:
            self._latest_position = positions[0]
            self._last_received_at = positions[0].received_at_raw

        return ItsMyDogStatusData(
            status=status,
            latest_position=self._latest_position,
        )


class ItsMyDogDetailsCoordinator(ItsMyDogBaseCoordinator[ItsMyDogDetailsData]):
    """Slow-poll coordinator fetching device details, fences, activity, and trips."""

    def __init__(
        self,
        hass: HomeAssistant,
        config_entry: ItsMyDogConfigEntry,
        client: ItsMyDogApiClient,
        serialnumber: str,
        update_interval: timedelta,
    ) -> None:
        """Initialize the slow details coordinator."""
        super().__init__(
            hass,
            config_entry,
            client,
            serialnumber,
            name_suffix="details",
            update_interval=update_interval,
        )

    @override
    async def _async_fetch_data(self) -> ItsMyDogDetailsData:
        """Fetch device metadata, Safe Zones, movement goal, today's activity, and trips."""
        device = await self.client.async_get_device(self.serialnumber)

        # Never gate /fences on device.features.geofence (can report False on migrated trackers).
        try:
            fences = tuple(await self.client.async_get_fences(self.serialnumber))
        except ItsMyDogNotFoundError:
            fences = ()

        time_zone = self.hass.config.time_zone or "UTC"
        movement_goal: MovementGoal | None = None
        activity: ActivityDaysResponse | None = None
        if device.features.pet_activity:
            movement_goal = await self.client.async_get_movement_goal(
                self.serialnumber,
                time_zone=time_zone,
            )
            today = dt_util.now().date()
            activity = await self.client.async_get_activity_days(
                self.serialnumber,
                from_date=today,
                to_date=today,
                time_zone=time_zone,
            )

        trips_since = dt_util.now() - timedelta(days=TRIPS_LOOKBACK_DAYS)
        trips = tuple(
            await self.client.async_get_trips(
                self.serialnumber,
                since=trips_since,
            )
        )

        return ItsMyDogDetailsData(
            device=device,
            fences=fences,
            movement_goal=movement_goal,
            activity=activity,
            trips=trips,
        )


@dataclass(slots=True)
class ItsMyDogDeviceCoordinators:
    """Coordinator pair and shared per-tracker runtime state."""

    serialnumber: str
    status: ItsMyDogStatusCoordinator
    details: ItsMyDogDetailsCoordinator
    live_tracking_duration_option: str = LIVE_TRACKING_DURATION_INDEFINITE

    def get_live_tracking_duration_options(self) -> list[str]:
        """Return deduplicated select option strings offered by this tracker."""
        durations = self.details.data.device.live_tracking_durations
        options: list[str] = []
        for item in durations:
            formatted = format_duration_option(item)
            if formatted not in options:
                options.append(formatted)
        return options

    def initialize_default_duration(self) -> None:
        """Select the first advertised duration option if available."""
        options = self.get_live_tracking_duration_options()
        if options and self.live_tracking_duration_option not in options:
            self.live_tracking_duration_option = options[0]


@dataclass(slots=True)
class ItsMyDogRuntimeData:
    """Runtime objects stored on the Home Assistant ConfigEntry."""

    client: ItsMyDogApiClient
    devices: dict[str, ItsMyDogDeviceCoordinators]


type ItsMyDogConfigEntry = ConfigEntry[ItsMyDogRuntimeData]
