"""DataUpdateCoordinators and runtime data for the IT'S MY DOG integration."""

from collections.abc import Awaitable
from dataclasses import dataclass
from datetime import datetime, timedelta
import logging
from typing import override

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.event import async_track_point_in_utc_time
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
    DEFAULT_LIVE_TRACKING_DURATION_MINUTES,
    DEFAULT_LIVE_TRACKING_SCAN_INTERVAL_MINUTES,
    DEFAULT_MAX_POSITION_AGE_MINUTES,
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
    # Parts whose latest request failed; they hold older data, or none at all.
    failed_parts: frozenset[str] = frozenset()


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
        tracker_number: int,
    ) -> None:
        """Initialize the coordinator with a base update interval."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=config_entry,
            # Home Assistant logs this name, so it must not contain the serial number.
            name=f"{DOMAIN} tracker {tracker_number} {name_suffix}",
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

    def _update_interval_for(self, data: DataT) -> timedelta:
        """Return the polling interval to use after a successful update."""
        return self._base_update_interval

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
            if not err.local_cooldown:
                self._rate_limit_backoff_count += 1
            base_seconds = self._base_update_interval.total_seconds()
            backoff_seconds = min(
                float(MAX_RATE_LIMIT_BACKOFF_SECONDS),
                max(
                    base_seconds * 2**self._rate_limit_backoff_count,
                    err.retry_after or 0.0,
                ),
            )
            # The cap must never make polling faster than the configured interval.
            delay_seconds = max(base_seconds, backoff_seconds)
            self.update_interval = timedelta(seconds=delay_seconds)
            if not err.local_cooldown:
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
                # Before the first data, Home Assistant schedules the setup retry;
                # afterwards update_interval already carries the backoff.
                retry_after=err.retry_after if self.data is None else None,
            ) from err
        except ItsMyDogError as err:
            raise UpdateFailed(
                translation_domain=DOMAIN,
                translation_key="cannot_connect",
            ) from err

        self.update_interval = update_interval = self._update_interval_for(data)
        if self._rate_limit_backoff_count > 0:
            _LOGGER.info(
                "IT'S MY DOG API recovered for %s; restoring polling interval to %.0fs",
                self.name,
                update_interval.total_seconds(),
            )
            self._rate_limit_backoff_count = 0

        self._last_sync_at = dt_util.utcnow()
        return data

    @override
    @callback
    def _async_refresh_finished(self) -> None:
        """Publish repeated failures, which the base class does not announce."""
        if not self.last_update_success:
            self.async_update_listeners()


class ItsMyDogStatusCoordinator(ItsMyDogBaseCoordinator[ItsMyDogStatusData]):
    """Fast-poll coordinator fetching tracker status and incremental positions."""

    def __init__(
        self,
        hass: HomeAssistant,
        config_entry: ItsMyDogConfigEntry,
        client: ItsMyDogApiClient,
        serialnumber: str,
        update_interval: timedelta,
        *,
        live_tracking_interval: timedelta = timedelta(
            minutes=DEFAULT_LIVE_TRACKING_SCAN_INTERVAL_MINUTES
        ),
        max_position_age: timedelta = timedelta(
            minutes=DEFAULT_MAX_POSITION_AGE_MINUTES
        ),
        tracker_number: int = 1,
    ) -> None:
        """Initialize the fast status & position coordinator."""
        super().__init__(
            hass,
            config_entry,
            client,
            serialnumber,
            name_suffix="status",
            update_interval=update_interval,
            tracker_number=tracker_number,
        )
        self._last_received_at: str | None = None
        self._latest_position: Position | None = None
        self._last_online_at: datetime | None = None
        # Live tracking must never slow polling down.
        self._live_tracking_interval = min(live_tracking_interval, update_interval)
        # Below two polls, a healthy tracker would expire between updates.
        self._max_position_age = max(max_position_age, update_interval * 2)
        self._unsub_position_expiry: CALLBACK_TYPE | None = None

    @override
    def _update_interval_for(self, data: ItsMyDogStatusData) -> timedelta:
        """Poll faster while live tracking is active."""
        if data.status.live_tracking.enabled:
            return self._live_tracking_interval
        return self._base_update_interval

    @property
    def _position_expires_at(self) -> datetime | None:
        """Return when the position becomes too old to rely on.

        A resting tracker can be silent for hours while the API still reports it
        as online. Each such poll confirms the position, so the age limit only
        runs while the tracker is offline or the API is unreachable.
        """
        if self.data is None or self.data.latest_position is None:
            return None
        last_contact = self.data.latest_position.received_at
        if (last_seen_at := self.data.status.last_seen_at) is not None:
            last_contact = max(last_contact, last_seen_at)
        if self._last_online_at is not None:
            last_contact = max(last_contact, self._last_online_at)
        return last_contact + self._max_position_age

    @property
    def position_is_current(self) -> bool:
        """Return True while the latest position is recent enough to rely on."""
        expires_at = self._position_expires_at
        return expires_at is not None and dt_util.utcnow() < expires_at

    @callback
    def _async_cancel_position_expiry(self) -> None:
        """Cancel the pending position expiry callback."""
        if self._unsub_position_expiry is not None:
            self._unsub_position_expiry()
            self._unsub_position_expiry = None

    @callback
    def _async_position_expired(self, _now: datetime) -> None:
        """Update entities as soon as the position is too old."""
        self._unsub_position_expiry = None
        self.async_update_listeners()

    @override
    @callback
    def _async_refresh_finished(self) -> None:
        """Reschedule position expiry after every poll."""
        self._async_cancel_position_expiry()
        if self.position_is_current and not self._shutdown_requested:
            expires_at = self._position_expires_at
            assert expires_at is not None
            self._unsub_position_expiry = async_track_point_in_utc_time(
                self.hass, self._async_position_expired, expires_at
            )
        super()._async_refresh_finished()

    @override
    async def async_shutdown(self) -> None:
        """Cancel the expiry callback along with scheduled polling."""
        self._async_cancel_position_expiry()
        await super().async_shutdown()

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
        if not status.offline:
            self._last_online_at = dt_util.utcnow()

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
        *,
        tracker_number: int = 1,
    ) -> None:
        """Initialize the slow details coordinator."""
        super().__init__(
            hass,
            config_entry,
            client,
            serialnumber,
            name_suffix="details",
            update_interval=update_interval,
            tracker_number=tracker_number,
        )
        self._failed_parts: frozenset[str] = frozenset()

    async def _async_fetch_part[T](
        self, part: str, request: Awaitable[T], fallback: T, failed: set[str]
    ) -> T:
        """Fetch one part of the details, using the fallback if only it fails.

        Auth, service plan, and rate-limit errors affect every request, so they
        still fail the whole update.
        """
        try:
            result = await request
        except (
            ItsMyDogAuthError,
            ItsMyDogPaymentRequiredError,
            ItsMyDogRateLimitError,
        ):
            raise
        except ItsMyDogError as err:
            failed.add(part)
            if part not in self._failed_parts:
                _LOGGER.warning(
                    "Could not update %s for %s; keeping previous data: %s",
                    part,
                    self.name,
                    err,
                )
            return fallback
        if part in self._failed_parts:
            _LOGGER.info("Updating %s for %s recovered", part, self.name)
        return result

    async def _async_fetch_fences(self) -> tuple[Fence, ...]:
        """Fetch Safe Zones, treating HTTP 404 as none configured."""
        try:
            return tuple(await self.client.async_get_fences(self.serialnumber))
        except ItsMyDogNotFoundError:
            return ()

    @override
    async def _async_fetch_data(self) -> ItsMyDogDetailsData:
        """Fetch device metadata, Safe Zones, movement goal, today's activity, and trips."""
        device = await self.client.async_get_device(self.serialnumber)

        previous: ItsMyDogDetailsData | None = self.data
        failed: set[str] = set()

        # Never gate /fences on device.features.geofence (can report False on migrated trackers).
        fences = await self._async_fetch_part(
            "fences",
            self._async_fetch_fences(),
            previous.fences if previous else (),
            failed,
        )

        time_zone = self.hass.config.time_zone or "UTC"
        movement_goal: MovementGoal | None = None
        activity: ActivityDaysResponse | None = None
        if device.features.pet_activity:
            movement_goal = await self._async_fetch_part(
                "movement_goal",
                self.client.async_get_movement_goal(
                    self.serialnumber,
                    time_zone=time_zone,
                ),
                previous.movement_goal if previous else None,
                failed,
            )
            today = dt_util.now().date()
            activity = await self._async_fetch_part(
                "activity",
                self.client.async_get_activity_days(
                    self.serialnumber,
                    from_date=today,
                    to_date=today,
                    time_zone=time_zone,
                ),
                previous.activity if previous else None,
                failed,
            )

        trips = await self._async_fetch_part(
            "trips",
            self.client.async_get_trips(
                self.serialnumber,
                since=dt_util.now() - timedelta(days=TRIPS_LOOKBACK_DAYS),
            ),
            previous.trips if previous else (),
            failed,
        )

        self._failed_parts = frozenset(failed)
        return ItsMyDogDetailsData(
            device=device,
            fences=fences,
            movement_goal=movement_goal,
            activity=activity,
            trips=tuple(trips),
            failed_parts=self._failed_parts,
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
        """Prefer 60 minutes, then any limited duration, to protect the battery."""
        options = self.get_live_tracking_duration_options()
        limited = [
            option for option in options if option != LIVE_TRACKING_DURATION_INDEFINITE
        ]
        default = format_duration_option(DEFAULT_LIVE_TRACKING_DURATION_MINUTES)
        if default in limited:
            self.live_tracking_duration_option = default
        elif limited:
            self.live_tracking_duration_option = limited[0]


@dataclass(slots=True)
class ItsMyDogRuntimeData:
    """Runtime objects stored on the Home Assistant ConfigEntry."""

    client: ItsMyDogApiClient
    devices: dict[str, ItsMyDogDeviceCoordinators]
    # Every tracker in the account, including those without a service plan.
    account_serialnumbers: frozenset[str]


type ItsMyDogConfigEntry = ConfigEntry[ItsMyDogRuntimeData]
