"""Async HTTP client for the IoT Venture Pet Tracker API v3 (IT'S MY DOG)."""

import asyncio
from collections.abc import Callable, Mapping
from datetime import UTC, date, datetime
from email.utils import parsedate_to_datetime
import logging
import re
import time
from typing import Any
from urllib.parse import quote

import aiohttp

from .exceptions import (
    ItsMyDogAuthError,
    ItsMyDogConnectionError,
    ItsMyDogNotFoundError,
    ItsMyDogPaymentRequiredError,
    ItsMyDogRateLimitError,
    ItsMyDogValidationError,
)
from .models import (
    ActivityDaysResponse,
    Device,
    DeviceStatus,
    DeviceSummary,
    Fence,
    FenceNotificationSetting,
    MagicLinkResponse,
    MovementGoal,
    Position,
    TokenCheckResponse,
    Trip,
    TripSummary,
    UserProfile,
)

_LOGGER = logging.getLogger(__name__)

DEFAULT_BASE_URL = "https://platform.iot-venture.com"
API_PREFIX = "/api/pet_tracker/v3"
APP_BRAND = "its_my_dog"
DEFAULT_TIMEOUT = 15.0
DEFAULT_RATE_LIMIT_COOLDOWN = 60.0


def _parse_retry_after(header_value: str | None) -> float | None:
    """Parse an HTTP Retry-After header (seconds or HTTP-date) into delay seconds."""
    if not header_value:
        return None
    stripped = header_value.strip()
    try:
        seconds = float(stripped)
    except ValueError:
        pass
    else:
        return max(0.0, seconds)

    try:
        target = parsedate_to_datetime(stripped)
    except TypeError, ValueError:
        return None

    if target.tzinfo is None:
        target = target.replace(tzinfo=UTC)
    delta = (target - datetime.now(tz=UTC)).total_seconds()
    return max(0.0, delta)


def _format_timestamp_param(value: datetime | str) -> str:
    """Convert a datetime or ISO string to an ISO-8601 query parameter value."""
    if isinstance(value, datetime):
        return value.isoformat()
    return value


def _format_date_param(value: date | str) -> str:
    """Convert a date or YYYY-MM-DD string to an ISO date query parameter value."""
    if isinstance(value, date):
        return value.isoformat()
    return value


def _redact_path(path: str) -> str:
    """Replace the tracker serial number in a path for logs and error messages."""
    return re.sub(r"^/devices/[^/]+", "/devices/<serial>", path)


def _quote_segment(segment: str) -> str:
    """URL-encode a single path segment."""
    return quote(segment, safe="")


class ItsMyDogApiClient:
    """Standalone async client for the IT'S MY DOG Pet Tracker API v3."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        access_token: str | None = None,
        *,
        base_url: str = DEFAULT_BASE_URL,
        app_brand: str = APP_BRAND,
        request_timeout: float = DEFAULT_TIMEOUT,
        default_rate_limit_cooldown: float = DEFAULT_RATE_LIMIT_COOLDOWN,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        """Initialize the API client with an injected aiohttp ClientSession."""
        if request_timeout <= 0:
            raise ValueError("request_timeout must be greater than 0")
        self._session = session
        self._access_token = access_token
        self._base_url = base_url.rstrip("/")
        self._app_brand = app_brand
        self._request_timeout = request_timeout
        self._default_rate_limit_cooldown = default_rate_limit_cooldown
        self._monotonic = monotonic
        self._rate_limited_until: float | None = None

    @property
    def has_access_token(self) -> bool:
        """Return True when an access token is configured on the client."""
        return bool(self._access_token)

    @property
    def rate_limit_remaining(self) -> float:
        """Return remaining local rate-limit cooldown in seconds (0.0 if clear)."""
        if self._rate_limited_until is None:
            return 0.0
        remaining = self._rate_limited_until - self._monotonic()
        if remaining <= 0.0:
            self._rate_limited_until = None
            return 0.0
        return remaining

    def set_access_token(self, access_token: str) -> None:
        """Update the user access token used for authenticated requests."""
        self._access_token = access_token

    async def _request(
        self,
        method: str,
        path: str,
        *,
        params: Mapping[str, str] | None = None,
        json_body: Mapping[str, Any] | None = None,
        authenticated: bool = True,
        token_override: str | None = None,
    ) -> Any:
        """Send an HTTP request to Pet Tracker API v3 and return decoded JSON or None."""
        url = f"{self._base_url}{API_PREFIX}{path}"
        path = _redact_path(path)
        cooldown_remaining = self.rate_limit_remaining
        if cooldown_remaining > 0.0:
            _LOGGER.debug(
                "Skipping %s %s during rate-limit cooldown (%.1fs remaining)",
                method,
                path,
                cooldown_remaining,
            )
            raise ItsMyDogRateLimitError(
                "Rate limit cooldown active",
                retry_after=cooldown_remaining,
                local_cooldown=True,
            )

        headers: dict[str, str] = {"Accept": "application/json"}
        if authenticated:
            token = token_override if token_override is not None else self._access_token
            if not token:
                raise ItsMyDogAuthError("Missing access token")
            headers["Authorization"] = f"Token token={token}"

        _LOGGER.debug("Requesting %s %s", method, path)

        try:
            async with (
                asyncio.timeout(self._request_timeout),
                self._session.request(
                    method,
                    url,
                    params=params,
                    json=json_body,
                    headers=headers,
                ) as response,
            ):
                status = response.status
                if status == 204:
                    self._rate_limited_until = None
                    return None

                if status == 401:
                    raise ItsMyDogAuthError("Authentication failed (HTTP 401)")
                if status == 402:
                    raise ItsMyDogPaymentRequiredError(
                        "Device has no active service booking (HTTP 402)"
                    )
                if status == 404:
                    raise ItsMyDogNotFoundError(f"Resource not found: {path}")
                if status == 429:
                    retry_after = _parse_retry_after(
                        response.headers.get("Retry-After")
                    )
                    cooldown = (
                        retry_after
                        if retry_after is not None and retry_after > 0.0
                        else self._default_rate_limit_cooldown
                    )
                    self._rate_limited_until = self._monotonic() + cooldown
                    _LOGGER.warning(
                        "IT'S MY DOG API rate limited %s %s (HTTP 429); cooldown %.1fs",
                        method,
                        path,
                        cooldown,
                    )
                    raise ItsMyDogRateLimitError(
                        "API rate limit exceeded (HTTP 429)",
                        retry_after=cooldown,
                    )
                if status in (400, 409, 422):
                    raise ItsMyDogValidationError(
                        f"Request rejected for {path} (HTTP {status})"
                    )
                if status >= 500 or status < 200 or status >= 300:
                    raise ItsMyDogConnectionError(
                        f"Unexpected API status {status} for {path}"
                    )

                self._rate_limited_until = None
                try:
                    return await response.json(content_type=None)
                except (aiohttp.ContentTypeError, ValueError) as err:
                    raise ItsMyDogConnectionError(
                        f"Invalid JSON payload from {path}"
                    ) from err
        except TimeoutError as err:
            raise ItsMyDogConnectionError(f"Request timed out for {path}") from err
        except (aiohttp.ClientError, OSError) as err:
            raise ItsMyDogConnectionError(f"Connection error for {path}") from err

    def _parse_object[T](
        self,
        payload: Any,
        parser: Callable[[Mapping[str, Any]], T],
        path: str,
    ) -> T:
        """Validate a JSON object payload and parse it into a typed model."""
        path = _redact_path(path)
        if not isinstance(payload, Mapping):
            raise ItsMyDogConnectionError(f"Expected JSON object from {path}")
        try:
            return parser(payload)
        except (KeyError, TypeError, ValueError) as err:
            raise ItsMyDogConnectionError(
                f"Malformed response payload from {path}"
            ) from err

    def _parse_wrapped_list[T](
        self,
        payload: Any,
        wrapper_key: str,
        parser: Callable[[Mapping[str, Any]], T],
        path: str,
    ) -> list[T]:
        """Validate a JSON object containing a named list and parse each item."""
        path = _redact_path(path)
        if not isinstance(payload, Mapping):
            raise ItsMyDogConnectionError(f"Expected JSON object from {path}")
        items = payload.get(wrapper_key)
        if not isinstance(items, list):
            raise ItsMyDogConnectionError(
                f"Expected list under {wrapper_key!r} from {path}"
            )
        if not all(isinstance(item, Mapping) for item in items):
            raise ItsMyDogConnectionError(
                f"Expected object items under {wrapper_key!r} from {path}"
            )
        try:
            return [parser(item) for item in items]
        except (KeyError, TypeError, ValueError) as err:
            raise ItsMyDogConnectionError(
                f"Malformed list item in {wrapper_key!r} from {path}"
            ) from err

    # ------------------------------------------------------------------
    # Authentication (Passwordless Magic Link)
    # ------------------------------------------------------------------

    async def async_request_magic_link(
        self,
        email: str,
        *,
        langcode: str | None = None,
    ) -> MagicLinkResponse:
        """Request a Magic Link email for the given IT'S MY DOG account."""
        user_payload: dict[str, str] = {
            "email": email,
            "app_brand": self._app_brand,
        }
        if langcode is not None:
            user_payload["langcode"] = langcode

        path = "/magic_link_authentications"
        payload = await self._request(
            "POST",
            path,
            json_body={"user": user_payload},
            authenticated=False,
        )
        return self._parse_object(payload, MagicLinkResponse.from_dict, path)

    async def async_check_user_token(self, polling_token: str) -> TokenCheckResponse:
        """Poll whether the Magic Link has been confirmed and retrieve access_token."""
        path = "/magic_link_authentications/check_user_token"
        payload = await self._request(
            "GET",
            path,
            authenticated=True,
            token_override=polling_token,
        )
        return self._parse_object(payload, TokenCheckResponse.from_dict, path)

    # ------------------------------------------------------------------
    # User & Devices
    # ------------------------------------------------------------------

    async def async_get_user(self) -> UserProfile:
        """Return the authenticated user's profile."""
        path = "/user"
        payload = await self._request("GET", path)
        return self._parse_object(payload, UserProfile.from_dict, path)

    async def async_get_devices(self) -> list[DeviceSummary]:
        """Return all pet trackers linked to the authenticated account."""
        path = "/devices"
        payload = await self._request("GET", path)
        return self._parse_wrapped_list(
            payload, "devices", DeviceSummary.from_dict, path
        )

    async def async_get_device(self, serialnumber: str) -> Device:
        """Return detailed metadata and capabilities for one tracker."""
        path = f"/devices/{_quote_segment(serialnumber)}"
        payload = await self._request("GET", path)
        return self._parse_object(payload, Device.from_dict, path)

    async def async_get_status(self, serialnumber: str) -> DeviceStatus:
        """Return battery, connectivity, mode, and flashlight status for one tracker."""
        path = f"/devices/{_quote_segment(serialnumber)}/status"
        payload = await self._request("GET", path)
        return self._parse_object(payload, DeviceStatus.from_dict, path)

    async def async_get_positions(
        self,
        serialnumber: str,
        *,
        since: datetime | str | None = None,
    ) -> list[Position]:
        """Return GPS positions (newest first), optionally narrowed with ?from=."""
        path = f"/devices/{_quote_segment(serialnumber)}/positions"
        params = {"from": _format_timestamp_param(since)} if since is not None else None
        payload = await self._request("GET", path, params=params)
        return self._parse_wrapped_list(payload, "positions", Position.from_dict, path)

    # ------------------------------------------------------------------
    # Device Controls
    # ------------------------------------------------------------------

    async def async_set_flashlight(self, serialnumber: str, *, enabled: bool) -> None:
        """Turn the tracker flashlight on or off."""
        method = "POST" if enabled else "DELETE"
        await self._request(
            method,
            f"/devices/{_quote_segment(serialnumber)}/flashlight",
        )

    async def async_set_energy_saving(
        self, serialnumber: str, *, enabled: bool
    ) -> None:
        """Enable or disable tracker energy-saving mode."""
        method = "POST" if enabled else "DELETE"
        await self._request(
            method,
            f"/devices/{_quote_segment(serialnumber)}/energy_saving",
        )

    async def async_set_live_tracking(
        self,
        serialnumber: str,
        *,
        enabled: bool,
        minutes: int | None = None,
    ) -> None:
        """Enable (optionally for a duration in minutes) or disable live tracking."""
        path = f"/devices/{_quote_segment(serialnumber)}/live_tracking"
        if not enabled:
            await self._request("DELETE", path)
            return

        body: dict[str, int] | None = (
            {"minutes": minutes} if minutes is not None else None
        )
        await self._request("POST", path, json_body=body)

    # ------------------------------------------------------------------
    # Safe Zones (Fences)
    # ------------------------------------------------------------------

    async def async_get_fences(self, serialnumber: str) -> list[Fence]:
        """Return configured Safe Zones for a tracker.

        Note: Always callable regardless of ``device.features.geofence``, which
        can report ``False`` on migrated trackers with active fences.
        """
        path = f"/devices/{_quote_segment(serialnumber)}/fences"
        payload = await self._request("GET", path)
        return self._parse_wrapped_list(payload, "fences", Fence.from_dict, path)

    async def async_update_fence_notification_setting(
        self,
        serialnumber: str,
        fence_id: int,
        *,
        notifications: bool | None = None,
        critical: bool | None = None,
    ) -> FenceNotificationSetting:
        """Update the current user's notification preferences for a fence."""
        settings: dict[str, bool] = {}
        if notifications is not None:
            settings["notifications"] = notifications
        if critical is not None:
            settings["critical"] = critical

        path = (
            f"/devices/{_quote_segment(serialnumber)}"
            f"/fences/{fence_id}/notification_setting"
        )
        payload = await self._request(
            "PATCH",
            path,
            json_body={"notification_setting": settings},
        )
        return self._parse_object(payload, FenceNotificationSetting.from_dict, path)

    # ------------------------------------------------------------------
    # Activity & Movement Goal
    # ------------------------------------------------------------------

    async def async_get_movement_goal(
        self,
        serialnumber: str,
        *,
        time_zone: str | None = None,
    ) -> MovementGoal:
        """Return the tracker's daily movement goal and suggested goal."""
        path = f"/devices/{_quote_segment(serialnumber)}/movement_goal"
        params = {"time_zone": time_zone} if time_zone is not None else None
        payload = await self._request("GET", path, params=params)
        return self._parse_object(payload, MovementGoal.from_dict, path)

    async def async_set_movement_goal(
        self,
        serialnumber: str,
        minutes: int,
        *,
        time_zone: str | None = None,
    ) -> MovementGoal:
        """Update the tracker's daily movement goal (in minutes)."""
        path = f"/devices/{_quote_segment(serialnumber)}/movement_goal"
        params = {"time_zone": time_zone} if time_zone is not None else None
        payload = await self._request(
            "PUT",
            path,
            params=params,
            json_body={"movement_goal": {"minutes": minutes}},
        )
        return self._parse_object(payload, MovementGoal.from_dict, path)

    async def async_get_activity_days(
        self,
        serialnumber: str,
        *,
        from_date: date | str,
        to_date: date | str,
        time_zone: str | None = None,
    ) -> ActivityDaysResponse:
        """Return daily movement and intensity data between from_date and to_date."""
        path = f"/devices/{_quote_segment(serialnumber)}/activity_days"
        params: dict[str, str] = {
            "from": _format_date_param(from_date),
            "to": _format_date_param(to_date),
        }
        if time_zone is not None:
            params["time_zone"] = time_zone

        payload = await self._request("GET", path, params=params)
        return self._parse_object(payload, ActivityDaysResponse.from_dict, path)

    # ------------------------------------------------------------------
    # Trips (Walks)
    # ------------------------------------------------------------------

    async def async_get_trips(
        self,
        serialnumber: str,
        *,
        since: datetime | str | None = None,
    ) -> list[TripSummary]:
        """Return recorded walks/trips (newest first), optionally narrowed with ?from=."""
        path = f"/devices/{_quote_segment(serialnumber)}/trips"
        params = {"from": _format_timestamp_param(since)} if since is not None else None
        payload = await self._request("GET", path, params=params)
        return self._parse_wrapped_list(payload, "trips", TripSummary.from_dict, path)

    async def async_get_trip(self, serialnumber: str, trip_id: int) -> Trip:
        """Return full details and GPS datapoints for a single trip."""
        path = f"/devices/{_quote_segment(serialnumber)}/trips/{trip_id}"
        payload = await self._request("GET", path)
        return self._parse_object(payload, Trip.from_dict, path)
