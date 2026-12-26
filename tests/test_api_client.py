"""Offline unit tests for ItsMyDogApiClient (strictly local, zero network I/O)."""

import asyncio
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from email.utils import format_datetime
import json
import logging
from pathlib import Path
from typing import Any, Self, cast

import aiohttp
import pytest

from custom_components.itsmydog.api import (
    API_PREFIX,
    APP_BRAND,
    DEFAULT_BASE_URL,
    ItsMyDogApiClient,
    ItsMyDogAuthError,
    ItsMyDogConnectionError,
    ItsMyDogNotFoundError,
    ItsMyDogPaymentRequiredError,
    ItsMyDogRateLimitError,
    ItsMyDogValidationError,
)

FIXTURES_DIR = Path(__file__).parent / "fixtures"
TEST_SERIAL = "000000001"
TEST_TOKEN = "test-access-token"
TEST_POLLING_TOKEN = "test-polling-token"
TEST_EMAIL = "user@example.com"


def _load_fixture(name: str) -> dict[str, Any]:
    """Load a synthetic JSON fixture from tests/fixtures/."""
    with (FIXTURES_DIR / name).open(encoding="utf-8") as file:
        data: dict[str, Any] = json.load(file)
    return data


@dataclass(frozen=True, slots=True)
class RecordedRequest:
    """Captured outgoing HTTP request metadata."""

    method: str
    url: str
    params: dict[str, str] | None
    json_body: dict[str, Any] | None
    headers: dict[str, str]


class FakeResponse:
    """Minimal async context manager emulating aiohttp.ClientResponse offline."""

    def __init__(
        self,
        status: int = 200,
        payload: Any = None,
        *,
        headers: Mapping[str, str] | None = None,
        json_error: Exception | None = None,
    ) -> None:
        """Initialize the scripted fake HTTP response."""
        self.status = status
        self._payload = payload
        self.headers: dict[str, str] = dict(headers or {})
        self._json_error = json_error

    async def __aenter__(self) -> Self:
        """Enter async response context."""
        return self

    async def __aexit__(self, *args: object) -> None:
        """Exit async response context."""

    async def json(self, *, content_type: str | None = None) -> Any:
        """Return scripted JSON payload or raise configured decoding error."""
        if self._json_error is not None:
            raise self._json_error
        return self._payload


class FakeSession:
    """Strictly offline stand-in for aiohttp.ClientSession."""

    def __init__(self, responses: list[FakeResponse | Exception]) -> None:
        """Initialize with a FIFO queue of scripted responses or exceptions."""
        self._responses = list(responses)
        self.requests: list[RecordedRequest] = []

    def request(
        self,
        method: str,
        url: str,
        *,
        params: Mapping[str, str] | None = None,
        json: Mapping[str, Any] | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> FakeResponse:
        """Record the request and return the next scripted response."""
        self.requests.append(
            RecordedRequest(
                method=method,
                url=url,
                params=dict(params) if params is not None else None,
                json_body=dict(json) if json is not None else None,
                headers=dict(headers or {}),
            )
        )
        if not self._responses:
            raise AssertionError(f"Unexpected extra HTTP request: {method} {url}")
        outcome = self._responses.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


def _make_client(
    responses: list[FakeResponse | Exception],
    *,
    access_token: str | None = TEST_TOKEN,
    default_rate_limit_cooldown: float = 60.0,
    monotonic_box: list[float] | None = None,
) -> tuple[ItsMyDogApiClient, FakeSession]:
    """Construct an ItsMyDogApiClient wired to a FakeSession."""
    session = FakeSession(responses)
    clock = monotonic_box if monotonic_box is not None else [1000.0]
    client = ItsMyDogApiClient(
        session=cast(aiohttp.ClientSession, session),
        access_token=access_token,
        default_rate_limit_cooldown=default_rate_limit_cooldown,
        monotonic=lambda: clock[0],
    )
    return client, session


async def test_magic_link_auth_flow() -> None:
    """Magic Link request and polling token check use expected endpoints & headers."""
    client, session = _make_client(
        [
            FakeResponse(
                200,
                {
                    "user_token": {
                        "token_valid": False,
                        "polling_token": TEST_POLLING_TOKEN,
                    }
                },
            ),
            FakeResponse(200, {"user_token": {"token_valid": False}}),
            FakeResponse(
                200,
                {
                    "user_token": {
                        "token_valid": True,
                        "access_token": TEST_TOKEN,
                    }
                },
            ),
        ],
        access_token=None,
    )
    assert client.has_access_token is False

    magic = await client.async_request_magic_link(TEST_EMAIL, langcode="de")
    assert magic.token_valid is False
    assert magic.polling_token == TEST_POLLING_TOKEN
    assert session.requests[0].method == "POST"
    assert (
        session.requests[0].url
        == f"{DEFAULT_BASE_URL}{API_PREFIX}/magic_link_authentications"
    )
    assert "Authorization" not in session.requests[0].headers
    assert session.requests[0].json_body == {
        "user": {
            "email": TEST_EMAIL,
            "app_brand": APP_BRAND,
            "langcode": "de",
        }
    }

    pending = await client.async_check_user_token(TEST_POLLING_TOKEN)
    assert pending.token_valid is False
    assert pending.access_token is None
    assert (
        session.requests[1].headers["Authorization"]
        == f"Token token={TEST_POLLING_TOKEN}"
    )

    confirmed = await client.async_check_user_token(TEST_POLLING_TOKEN)
    assert confirmed.token_valid is True
    assert confirmed.access_token == TEST_TOKEN

    client.set_access_token(confirmed.access_token)
    assert client.has_access_token is True


async def test_missing_access_token_raises_auth_error_without_request() -> None:
    """Authenticated calls without a token fail immediately without network I/O."""
    client, session = _make_client([], access_token=None)

    with pytest.raises(ItsMyDogAuthError):
        await client.async_get_devices()

    assert session.requests == []


async def test_read_endpoints_parse_fixtures_and_query_params() -> None:
    """All read-only endpoints send correct paths, headers, and query parameters."""
    client, session = _make_client(
        [
            FakeResponse(200, _load_fixture("user.json")),
            FakeResponse(200, _load_fixture("devices.json")),
            FakeResponse(200, _load_fixture("device.json")),
            FakeResponse(200, _load_fixture("status.json")),
            FakeResponse(200, _load_fixture("positions.json")),
            FakeResponse(200, {"positions": []}),
            FakeResponse(200, _load_fixture("fences.json")),
            FakeResponse(200, _load_fixture("movement_goal.json")),
            FakeResponse(200, _load_fixture("activity_days.json")),
            FakeResponse(200, _load_fixture("trips.json")),
            FakeResponse(200, _load_fixture("trip_detail.json")),
        ]
    )

    user = await client.async_get_user()
    devices = await client.async_get_devices()
    device = await client.async_get_device(TEST_SERIAL)
    status = await client.async_get_status(TEST_SERIAL)
    positions = await client.async_get_positions(TEST_SERIAL)
    incremental = await client.async_get_positions(
        TEST_SERIAL, since=positions[0].received_at_raw
    )
    fences = await client.async_get_fences(TEST_SERIAL)
    goal = await client.async_get_movement_goal(TEST_SERIAL, time_zone="Europe/Berlin")
    activity = await client.async_get_activity_days(
        TEST_SERIAL,
        from_date=date(2026, 12, 23),
        to_date=date(2026, 12, 25),
        time_zone="Europe/Berlin",
    )
    trips = await client.async_get_trips(
        TEST_SERIAL,
        since=datetime(2026, 12, 18, 0, 0, tzinfo=UTC),
    )
    trip = await client.async_get_trip(TEST_SERIAL, 900002)

    assert user.id == 100001
    assert devices[0].serialnumber == TEST_SERIAL
    assert device.features.geofence is False
    assert status.battery == 78
    assert len(positions) == 2
    assert incremental == []
    # Fences succeed even though device.features.geofence is False
    assert len(fences) == 1
    assert fences[0].name == "Home"
    assert goal.minutes == 90
    assert len(activity.activity_days) == 3
    assert len(trips) == 2
    assert len(trip.datapoints) == 2

    # Check incremental ?from= query param on positions
    assert session.requests[4].params is None
    assert session.requests[5].params == {"from": "2026-12-25T10:15:00.250+01:00"}

    # Check time_zone and date formatting on movement_goal and activity_days
    assert session.requests[7].params == {"time_zone": "Europe/Berlin"}
    assert session.requests[8].params == {
        "from": "2026-12-23",
        "to": "2026-12-25",
        "time_zone": "Europe/Berlin",
    }
    assert session.requests[9].params == {"from": "2026-12-18T00:00:00+00:00"}

    for req in session.requests:
        assert req.headers["Authorization"] == f"Token token={TEST_TOKEN}"


async def test_control_and_write_endpoints() -> None:
    """Control endpoints send exact HTTP methods and JSON request bodies."""
    client, session = _make_client(
        [
            FakeResponse(204),
            FakeResponse(204),
            FakeResponse(204),
            FakeResponse(204),
            FakeResponse(204),
            FakeResponse(204),
            FakeResponse(204),
            FakeResponse(
                200,
                {
                    "minutes": 120,
                    "suggested_minutes": 75,
                    "limits": {"min": 15, "max": 180, "step": 5},
                },
            ),
            FakeResponse(200, {"notifications": False, "critical": True}),
        ]
    )

    await client.async_set_flashlight(TEST_SERIAL, enabled=True)
    await client.async_set_flashlight(TEST_SERIAL, enabled=False)
    await client.async_set_energy_saving(TEST_SERIAL, enabled=True)
    await client.async_set_energy_saving(TEST_SERIAL, enabled=False)
    await client.async_set_live_tracking(TEST_SERIAL, enabled=True, minutes=60)
    await client.async_set_live_tracking(TEST_SERIAL, enabled=True, minutes=None)
    await client.async_set_live_tracking(TEST_SERIAL, enabled=False)
    updated_goal = await client.async_set_movement_goal(
        TEST_SERIAL, 120, time_zone="Europe/Berlin"
    )
    updated_fence_notif = await client.async_update_fence_notification_setting(
        TEST_SERIAL, 42, notifications=False
    )

    assert updated_goal.minutes == 120
    assert updated_fence_notif.notifications is False
    assert updated_fence_notif.critical is True

    assert (
        session.requests[0].method,
        session.requests[0].url.endswith("/flashlight"),
    ) == (
        "POST",
        True,
    )
    assert (
        session.requests[1].method,
        session.requests[1].url.endswith("/flashlight"),
    ) == (
        "DELETE",
        True,
    )
    assert (
        session.requests[2].method,
        session.requests[2].url.endswith("/energy_saving"),
    ) == ("POST", True)
    assert (
        session.requests[3].method,
        session.requests[3].url.endswith("/energy_saving"),
    ) == ("DELETE", True)
    assert session.requests[4].method == "POST"
    assert session.requests[4].json_body == {"minutes": 60}
    assert session.requests[5].method == "POST"
    assert session.requests[5].json_body is None
    assert session.requests[6].method == "DELETE"
    assert session.requests[7].method == "PUT"
    assert session.requests[7].json_body == {"movement_goal": {"minutes": 120}}
    assert session.requests[7].params == {"time_zone": "Europe/Berlin"}
    assert session.requests[8].method == "PATCH"
    assert session.requests[8].json_body == {
        "notification_setting": {"notifications": False}
    }


@pytest.mark.parametrize(
    ("status", "expected_exc"),
    [
        (401, ItsMyDogAuthError),
        (402, ItsMyDogPaymentRequiredError),
        (404, ItsMyDogNotFoundError),
        (400, ItsMyDogValidationError),
        (409, ItsMyDogValidationError),
        (422, ItsMyDogValidationError),
        (500, ItsMyDogConnectionError),
        (503, ItsMyDogConnectionError),
    ],
)
async def test_http_error_mapping(
    status: int,
    expected_exc: type[Exception],
) -> None:
    """HTTP error codes map to the typed exception hierarchy."""
    client, _ = _make_client([FakeResponse(status, {"error": "failure"})])

    with pytest.raises(expected_exc):
        await client.async_get_status(TEST_SERIAL)


async def test_payment_required_is_not_auth_error() -> None:
    """HTTP 402 raises ItsMyDogPaymentRequiredError and must not match auth error."""
    client, _ = _make_client([FakeResponse(402, {"error": "no active service"})])

    with pytest.raises(ItsMyDogPaymentRequiredError) as exc_info:
        await client.async_get_status(TEST_SERIAL)
    assert not isinstance(exc_info.value, ItsMyDogAuthError)


async def test_rate_limit_without_retry_after_enforces_shared_cooldown() -> None:
    """HTTP 429 without Retry-After activates a shared client cooldown window."""
    clock = [1000.0]
    client, session = _make_client(
        [
            FakeResponse(429, {"status": 429, "error": "Too Many Requests"}),
            FakeResponse(200, _load_fixture("status.json")),
        ],
        default_rate_limit_cooldown=120.0,
        monotonic_box=clock,
    )

    with pytest.raises(ItsMyDogRateLimitError) as exc_info:
        await client.async_get_status(TEST_SERIAL)
    assert exc_info.value.retry_after == pytest.approx(120.0)
    assert client.rate_limit_remaining == pytest.approx(120.0)
    assert len(session.requests) == 1

    # Second call 30s later is short-circuited locally without touching the session
    clock[0] += 30.0
    with pytest.raises(ItsMyDogRateLimitError) as second_exc:
        await client.async_get_positions(TEST_SERIAL)
    assert second_exc.value.retry_after == pytest.approx(90.0)
    assert len(session.requests) == 1

    # Once cooldown expires, requests resume normally
    clock[0] += 95.0
    assert client.rate_limit_remaining == 0.0
    status = await client.async_get_status(TEST_SERIAL)
    assert status.battery == 78
    assert len(session.requests) == 2


async def test_rate_limit_parses_numeric_and_http_date_retry_after() -> None:
    """HTTP 429 parses Retry-After header in numeric seconds and HTTP-date format."""
    client_num, _ = _make_client(
        [FakeResponse(429, headers={"Retry-After": "45"})],
        default_rate_limit_cooldown=60.0,
    )
    with pytest.raises(ItsMyDogRateLimitError) as num_exc:
        await client_num.async_get_status(TEST_SERIAL)
    assert num_exc.value.retry_after == pytest.approx(45.0)

    future_http_date = format_datetime(
        datetime.now(tz=UTC) + timedelta(seconds=90), usegmt=True
    )
    client_date, _ = _make_client(
        [FakeResponse(429, headers={"Retry-After": future_http_date})],
        default_rate_limit_cooldown=60.0,
    )
    with pytest.raises(ItsMyDogRateLimitError) as date_exc:
        await client_date.async_get_status(TEST_SERIAL)
    assert date_exc.value.retry_after is not None
    assert 80.0 <= date_exc.value.retry_after <= 95.0


@pytest.mark.parametrize(
    "outcome",
    [
        TimeoutError("timed out"),
        aiohttp.ClientError("network down"),
        OSError("network unreachable"),
        FakeResponse(200, json_error=ValueError("invalid json")),
        FakeResponse(200, ["not", "an", "object"]),
        FakeResponse(200, {"battery": "wrong-type"}),
    ],
)
async def test_transport_and_malformed_payload_errors(
    outcome: FakeResponse | Exception,
) -> None:
    """Timeouts, OS/aiohttp errors, invalid JSON, and bad schemas raise ConnectionError."""
    client, _ = _make_client([outcome])

    with pytest.raises(ItsMyDogConnectionError):
        await client.async_get_status(TEST_SERIAL)


async def test_request_timeout_aborts_hanging_endpoint() -> None:
    """A hanging endpoint is aborted cleanly via asyncio.timeout as ConnectionError."""

    class HangingResponse(FakeResponse):
        async def __aenter__(self) -> Self:
            await asyncio.sleep(5.0)
            return self

    session = FakeSession([HangingResponse(200, {})])
    client = ItsMyDogApiClient(
        session=cast(aiohttp.ClientSession, session),
        access_token=TEST_TOKEN,
        request_timeout=0.05,
    )

    with pytest.raises(ItsMyDogConnectionError, match="timed out"):
        await client.async_get_status(TEST_SERIAL)


def test_invalid_request_timeout_rejected() -> None:
    """Non-positive request timeouts raise ValueError immediately."""
    session = FakeSession([])
    with pytest.raises(ValueError, match="request_timeout"):
        ItsMyDogApiClient(
            session=cast(aiohttp.ClientSession, session),
            request_timeout=0,
        )


async def test_logs_never_contain_personal_data(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Client DEBUG/WARNING logs must never leak tokens, emails, or serial numbers."""
    client, _ = _make_client(
        [
            FakeResponse(
                200,
                {
                    "user_token": {
                        "token_valid": False,
                        "polling_token": TEST_POLLING_TOKEN,
                    }
                },
            ),
            FakeResponse(429, {"status": 429, "error": "Too Many Requests"}),
        ],
        access_token=TEST_TOKEN,
    )

    with caplog.at_level(logging.DEBUG, logger="custom_components.itsmydog.api"):
        await client.async_request_magic_link(TEST_EMAIL)
        with pytest.raises(ItsMyDogRateLimitError):
            await client.async_get_status(TEST_SERIAL)

    combined = "\n".join(record.getMessage() for record in caplog.records)
    assert "/devices/<serial>/status" in combined
    assert TEST_SERIAL not in combined
    assert TEST_EMAIL not in combined
    assert TEST_TOKEN not in combined
    assert TEST_POLLING_TOKEN not in combined
    assert "Authorization" not in combined
