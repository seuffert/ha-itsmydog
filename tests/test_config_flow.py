"""Tests for the IT'S MY DOG config flow, reauth, reconfigure, and options flow."""

from collections.abc import Generator
from unittest.mock import AsyncMock, patch

import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.itsmydog.api import (
    ItsMyDogAuthError,
    ItsMyDogConnectionError,
    ItsMyDogRateLimitError,
    TokenCheckResponse,
    UserProfile,
)
from custom_components.itsmydog.const import (
    CONF_DETAILS_SCAN_INTERVAL,
    CONF_LIVE_TRACKING_SCAN_INTERVAL,
    CONF_MAX_POSITION_AGE,
    CONF_USER_ID,
    DOMAIN,
)
from homeassistant.config_entries import SOURCE_USER
from homeassistant.const import CONF_ACCESS_TOKEN, CONF_EMAIL, CONF_SCAN_INTERVAL
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType

from .conftest import TEST_ACCESS_TOKEN, TEST_EMAIL, TEST_USER_ID


@pytest.fixture(autouse=True)
def bypass_setup_entry() -> object:
    """Prevent full integration setup during config flow unit tests."""
    with patch(
        "custom_components.itsmydog.async_setup_entry",
        return_value=True,
    ) as mock_setup:
        yield mock_setup


async def test_magic_link_full_flow(
    hass: HomeAssistant,
    mock_api_client: AsyncMock,
) -> None:
    """User chooses Magic Link, confirms email, and config entry is created."""
    mock_api_client.async_check_user_token.side_effect = [
        TokenCheckResponse(token_valid=False),
        TokenCheckResponse(token_valid=True, access_token=TEST_ACCESS_TOKEN),
    ]

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.MENU
    assert result["step_id"] == "user"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": "magic_link"}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "magic_link"

    with patch(
        "custom_components.itsmydog.config_flow.MAGIC_LINK_POLL_INTERVAL_SECONDS",
        0,
    ):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_EMAIL: TEST_EMAIL}
        )
        assert result["type"] is FlowResultType.SHOW_PROGRESS
        assert result["step_id"] == "magic_link_wait"

        await hass.async_block_till_done()

        result = await hass.config_entries.flow.async_configure(result["flow_id"])

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == TEST_EMAIL
    assert result["data"] == {
        CONF_USER_ID: TEST_USER_ID,
        CONF_EMAIL: TEST_EMAIL,
        CONF_ACCESS_TOKEN: TEST_ACCESS_TOKEN,
    }


@pytest.mark.parametrize(
    ("side_effect", "expected_error"),
    [
        (ItsMyDogRateLimitError(retry_after=60.0), "rate_limited"),
        (ItsMyDogAuthError("bad email"), "invalid_auth"),
        (ItsMyDogConnectionError("offline"), "cannot_connect"),
        (RuntimeError("boom"), "unknown"),
    ],
)
async def test_magic_link_request_errors(
    hass: HomeAssistant,
    mock_api_client: AsyncMock,
    side_effect: Exception,
    expected_error: str,
) -> None:
    """Errors while requesting a Magic Link map to translated form errors."""
    mock_api_client.async_request_magic_link.side_effect = side_effect

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": "magic_link"}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_EMAIL: TEST_EMAIL}
    )

    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "magic_link"
    assert result["errors"] == {"base": expected_error}


@pytest.mark.parametrize(
    ("poll_error", "expected_error"),
    [
        (TimeoutError(), "magic_link_timeout"),
        (ItsMyDogRateLimitError(retry_after=60.0), "rate_limited"),
        (ItsMyDogAuthError("expired"), "invalid_auth"),
        (ItsMyDogConnectionError("network"), "cannot_connect"),
    ],
)
async def test_magic_link_polling_errors(
    hass: HomeAssistant,
    mock_api_client: AsyncMock,
    no_poll_delay: None,
    poll_error: Exception,
    expected_error: str,
) -> None:
    """Errors while polling check_user_token return cleanly to the email form."""
    mock_api_client.async_check_user_token.side_effect = poll_error

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": "magic_link"}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_EMAIL: TEST_EMAIL}
    )
    if result["type"] is FlowResultType.SHOW_PROGRESS:
        await hass.async_block_till_done()
        result = await hass.config_entries.flow.async_configure(result["flow_id"])

    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "magic_link"
    assert result["errors"] == {"base": expected_error}


async def test_token_flow_success_and_duplicate_abort(
    hass: HomeAssistant,
    mock_api_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
) -> None:
    """Access token login succeeds and aborts if the same account is already added."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": "token"}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "token"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_ACCESS_TOKEN: TEST_ACCESS_TOKEN}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == TEST_EMAIL

    # Adding the same user ID a second time aborts as already_configured
    result2 = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result2 = await hass.config_entries.flow.async_configure(
        result2["flow_id"], {"next_step_id": "token"}
    )
    result2 = await hass.config_entries.flow.async_configure(
        result2["flow_id"], {CONF_ACCESS_TOKEN: TEST_ACCESS_TOKEN}
    )
    assert result2["type"] is FlowResultType.ABORT
    assert result2["reason"] == "already_configured"


async def test_token_flow_errors(
    hass: HomeAssistant,
    mock_api_client: AsyncMock,
) -> None:
    """Invalid token and rate-limit errors surface on the token form."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": "token"}
    )

    mock_api_client.async_get_user.side_effect = ItsMyDogAuthError("bad token")
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_ACCESS_TOKEN: "bad-token"}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "invalid_auth"}

    mock_api_client.async_get_user.side_effect = ItsMyDogRateLimitError(
        retry_after=60.0
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_ACCESS_TOKEN: "bad-token"}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "rate_limited"}


async def test_reauth_flow_success_and_wrong_account_abort(
    hass: HomeAssistant,
    mock_api_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
) -> None:
    """Reauth updates token for the same account and rejects a different account."""
    mock_config_entry.add_to_hass(hass)

    # Reject different account ID
    mock_api_client.async_get_user.return_value = UserProfile(
        id=999999,
        email="other@example.com",
    )
    result = await mock_config_entry.start_reauth_flow(hass)
    assert result["type"] is FlowResultType.MENU
    assert result["step_id"] == "reauth_confirm"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": "token"}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_ACCESS_TOKEN: "other-token"}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "account_change_not_allowed"

    # Accept matching account ID and update stored access_token
    mock_api_client.async_get_user.return_value = UserProfile(
        id=TEST_USER_ID,
        email=TEST_EMAIL,
    )
    result = await mock_config_entry.start_reauth_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": "token"}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_ACCESS_TOKEN: "refreshed-access-token"}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    assert mock_config_entry.data[CONF_ACCESS_TOKEN] == "refreshed-access-token"


async def test_reconfigure_flow_updates_token(
    hass: HomeAssistant,
    mock_api_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
) -> None:
    """Reconfigure flow updates credentials for the existing config entry."""
    mock_config_entry.add_to_hass(hass)

    result = await mock_config_entry.start_reconfigure_flow(hass)
    assert result["type"] is FlowResultType.MENU
    assert result["step_id"] == "reconfigure"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": "token"}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_ACCESS_TOKEN: "reconfigured-token"}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert mock_config_entry.data[CONF_ACCESS_TOKEN] == "reconfigured-token"


async def test_options_flow_updates_polling_intervals(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
) -> None:
    """Options flow stores custom fast and slow polling intervals."""
    mock_config_entry.add_to_hass(hass)

    result = await hass.config_entries.options.async_init(mock_config_entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "init"

    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            CONF_SCAN_INTERVAL: 5,
            CONF_LIVE_TRACKING_SCAN_INTERVAL: 3,
            CONF_DETAILS_SCAN_INTERVAL: 30,
            CONF_MAX_POSITION_AGE: 90,
        },
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert mock_config_entry.options == {
        CONF_SCAN_INTERVAL: 5,
        CONF_LIVE_TRACKING_SCAN_INTERVAL: 3,
        CONF_DETAILS_SCAN_INTERVAL: 30,
        CONF_MAX_POSITION_AGE: 90,
    }


@pytest.fixture
def no_poll_delay() -> Generator[None]:
    """Poll for Magic Link confirmation without waiting between attempts."""
    with patch(
        "custom_components.itsmydog.config_flow.MAGIC_LINK_POLL_INTERVAL_SECONDS", 0
    ):
        yield


async def test_magic_link_survives_brief_outage(
    hass: HomeAssistant,
    mock_api_client: AsyncMock,
    no_poll_delay: None,
) -> None:
    """Connection errors before and after confirmation do not waste the link."""
    confirmed = mock_api_client.async_check_user_token.return_value
    user = mock_api_client.async_get_user.return_value
    mock_api_client.async_check_user_token.side_effect = [
        ItsMyDogConnectionError("network"),
        confirmed,
    ]
    mock_api_client.async_get_user.side_effect = [
        ItsMyDogConnectionError("network"),
        user,
    ]

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": "magic_link"}
    )
    with patch("custom_components.itsmydog.async_setup_entry", return_value=True):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_EMAIL: TEST_EMAIL}
        )
        if result["type"] is FlowResultType.SHOW_PROGRESS:
            await hass.async_block_till_done()
            result = await hass.config_entries.flow.async_configure(result["flow_id"])
        await hass.async_block_till_done()

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert mock_api_client.async_check_user_token.await_count == 2
