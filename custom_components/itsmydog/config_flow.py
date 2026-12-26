"""Config flow and Options flow for the IT'S MY DOG integration."""

import asyncio
from collections.abc import Mapping
import logging
from typing import Any, override

import probatio

from homeassistant.config_entries import (
    SOURCE_REAUTH,
    SOURCE_RECONFIGURE,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.const import CONF_ACCESS_TOKEN, CONF_EMAIL, CONF_SCAN_INTERVAL
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .api import (
    ItsMyDogApiClient,
    ItsMyDogAuthError,
    ItsMyDogConnectionError,
    ItsMyDogError,
    ItsMyDogNotFoundError,
    ItsMyDogRateLimitError,
    ItsMyDogValidationError,
    UserProfile,
)
from .const import (
    CONF_DETAILS_SCAN_INTERVAL,
    CONF_LIVE_TRACKING_SCAN_INTERVAL,
    CONF_MAX_POSITION_AGE,
    CONF_USER_ID,
    DEFAULT_DETAILS_SCAN_INTERVAL_MINUTES,
    DEFAULT_LIVE_TRACKING_SCAN_INTERVAL_MINUTES,
    DEFAULT_MAX_POSITION_AGE_MINUTES,
    DEFAULT_SCAN_INTERVAL_MINUTES,
    DOMAIN,
    MAGIC_LINK_MAX_CONNECTION_ERRORS,
    MAGIC_LINK_POLL_INTERVAL_SECONDS,
    MAGIC_LINK_TIMEOUT_SECONDS,
    MAX_DETAILS_SCAN_INTERVAL_MINUTES,
    MAX_MAX_POSITION_AGE_MINUTES,
    MAX_SCAN_INTERVAL_MINUTES,
    MIN_DETAILS_SCAN_INTERVAL_MINUTES,
    MIN_MAX_POSITION_AGE_MINUTES,
    MIN_SCAN_INTERVAL_MINUTES,
)
from .coordinator import ItsMyDogConfigEntry

_LOGGER = logging.getLogger(__name__)

STEP_MAGIC_LINK_SCHEMA = probatio.Schema(
    {
        probatio.Required(CONF_EMAIL): TextSelector(
            TextSelectorConfig(
                type=TextSelectorType.EMAIL,
                autocomplete="email",
            )
        ),
    }
)

STEP_TOKEN_SCHEMA = probatio.Schema(
    {
        probatio.Required(CONF_ACCESS_TOKEN): TextSelector(
            TextSelectorConfig(type=TextSelectorType.PASSWORD)
        ),
    }
)


class ItsMyDogConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for IT'S MY DOG."""

    VERSION = 1

    def __init__(self) -> None:
        """Initialize config flow transient state."""
        self._client: ItsMyDogApiClient | None = None
        self._email: str | None = None
        self._polling_token: str | None = None
        self._magic_link_task: asyncio.Task[tuple[str, UserProfile]] | None = None

    @staticmethod
    @callback
    @override
    def async_get_options_flow(
        config_entry: ItsMyDogConfigEntry,
    ) -> ItsMyDogOptionsFlow:
        """Return the options flow handler."""
        return ItsMyDogOptionsFlow()

    def _get_client(self, access_token: str | None = None) -> ItsMyDogApiClient:
        """Create or reuse an API client bound to Home Assistant's aiohttp session."""
        if self._client is None:
            self._client = ItsMyDogApiClient(
                session=async_get_clientsession(self.hass),
                access_token=access_token,
            )
        elif access_token is not None:
            self._client.set_access_token(access_token)
        return self._client

    async def _async_wait_for_magic_link(self) -> tuple[str, UserProfile]:
        """Poll check_user_token until the Magic Link is confirmed, then fetch user."""
        assert self._polling_token is not None
        client = self._get_client()
        access_token: str | None = None
        connection_errors = 0

        async with asyncio.timeout(MAGIC_LINK_TIMEOUT_SECONDS):
            while True:
                try:
                    if access_token is None:
                        check = await client.async_check_user_token(self._polling_token)
                        if check.token_valid and check.access_token:
                            access_token = check.access_token
                            client.set_access_token(access_token)
                    if access_token is not None:
                        return access_token, await client.async_get_user()
                    connection_errors = 0
                except ItsMyDogConnectionError:
                    # A brief outage must not waste the emailed link.
                    connection_errors += 1
                    if connection_errors >= MAGIC_LINK_MAX_CONNECTION_ERRORS:
                        raise
                await asyncio.sleep(MAGIC_LINK_POLL_INTERVAL_SECONDS)

    async def _async_finalize_account(
        self,
        access_token: str,
        user: UserProfile,
    ) -> ConfigFlowResult:
        """Create or update the config entry for an authenticated IT'S MY DOG user."""
        entry_data = {
            CONF_USER_ID: user.id,
            CONF_EMAIL: user.email,
            CONF_ACCESS_TOKEN: access_token,
        }

        if self.source == SOURCE_REAUTH:
            reauth_entry = self._get_reauth_entry()
            if reauth_entry.data.get(CONF_USER_ID) != user.id:
                return self.async_abort(reason="account_change_not_allowed")
            return self.async_update_reload_and_abort(
                reauth_entry,
                data_updates=entry_data,
            )

        if self.source == SOURCE_RECONFIGURE:
            reconfig_entry = self._get_reconfigure_entry()
            if reconfig_entry.data.get(CONF_USER_ID) != user.id:
                return self.async_abort(reason="account_change_not_allowed")
            return self.async_update_reload_and_abort(
                reconfig_entry,
                title=user.email,
                data_updates=entry_data,
            )

        await self.async_set_unique_id(str(user.id))
        self._abort_if_unique_id_configured()
        return self.async_create_entry(title=user.email, data=entry_data)

    @override
    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Let the user choose Magic Link (recommended) or direct Access Token."""
        return self.async_show_menu(
            step_id="user",
            menu_options=["magic_link", "token"],
        )

    async def async_step_magic_link(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Request a Magic Link email for the user's IT'S MY DOG account."""
        errors: dict[str, str] = {}
        if user_input is not None:
            email = str(user_input[CONF_EMAIL]).strip()
            langcode = (self.hass.config.language or "en").split("-", maxsplit=1)[0]
            client = self._get_client()
            try:
                response = await client.async_request_magic_link(
                    email, langcode=langcode
                )
            except ItsMyDogRateLimitError:
                errors["base"] = "rate_limited"
            except ItsMyDogAuthError, ItsMyDogValidationError, ItsMyDogNotFoundError:
                errors["base"] = "invalid_auth"
            except ItsMyDogConnectionError:
                errors["base"] = "cannot_connect"
            except Exception:
                _LOGGER.exception("Unexpected error requesting IT'S MY DOG magic link")
                errors["base"] = "unknown"
            else:
                self._email = email
                self._polling_token = response.polling_token
                return await self.async_step_magic_link_wait()

        suggested_email: str | None = self._email
        if suggested_email is None and self.source == SOURCE_REAUTH:
            suggested_email = self._get_reauth_entry().data.get(CONF_EMAIL)
        elif suggested_email is None and self.source == SOURCE_RECONFIGURE:
            suggested_email = self._get_reconfigure_entry().data.get(CONF_EMAIL)

        schema = STEP_MAGIC_LINK_SCHEMA
        if suggested_email is not None:
            schema = self.add_suggested_values_to_schema(
                schema, {CONF_EMAIL: suggested_email}
            )
        return self.async_show_form(
            step_id="magic_link",
            data_schema=schema,
            errors=errors,
        )

    async def async_step_magic_link_wait(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show progress indicator while waiting for the Magic Link email click."""
        if self._magic_link_task is None:
            self._magic_link_task = self.hass.async_create_task(
                self._async_wait_for_magic_link()
            )

        if self._magic_link_task.done():
            return self.async_show_progress_done(next_step_id="magic_link_finish")

        return self.async_show_progress(
            step_id="magic_link_wait",
            progress_action="wait_for_magic_link",
            description_placeholders={"email": self._email or ""},
            progress_task=self._magic_link_task,
        )

    async def async_step_magic_link_finish(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Complete Magic Link authentication or surface any error cleanly."""
        assert self._magic_link_task is not None
        error_key: str | None = None
        result: tuple[str, UserProfile] | None = None

        try:
            result = await self._magic_link_task
        except TimeoutError:
            error_key = "magic_link_timeout"
        except ItsMyDogRateLimitError:
            error_key = "rate_limited"
        except ItsMyDogAuthError, ItsMyDogNotFoundError:
            error_key = "invalid_auth"
        except ItsMyDogConnectionError:
            error_key = "cannot_connect"
        except Exception:
            _LOGGER.exception("Unexpected error completing IT'S MY DOG magic link")
            error_key = "unknown"
        finally:
            self._magic_link_task = None
            self._polling_token = None

        if error_key is not None or result is None:
            schema = STEP_MAGIC_LINK_SCHEMA
            if self._email is not None:
                schema = self.add_suggested_values_to_schema(
                    schema, {CONF_EMAIL: self._email}
                )
            return self.async_show_form(
                step_id="magic_link",
                data_schema=schema,
                errors={"base": error_key or "unknown"},
            )

        access_token, user = result
        return await self._async_finalize_account(access_token, user)

    async def async_step_token(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Authenticate using an existing IT'S MY DOG API access token."""
        errors: dict[str, str] = {}
        if user_input is not None:
            access_token = str(user_input[CONF_ACCESS_TOKEN]).strip()
            client = self._get_client(access_token=access_token)
            try:
                user = await client.async_get_user()
            except ItsMyDogRateLimitError:
                errors["base"] = "rate_limited"
            except ItsMyDogAuthError:
                errors["base"] = "invalid_auth"
            except ItsMyDogConnectionError, ItsMyDogError:
                errors["base"] = "cannot_connect"
            except Exception:
                _LOGGER.exception("Unexpected error validating IT'S MY DOG token")
                errors["base"] = "unknown"
            else:
                return await self._async_finalize_account(access_token, user)

        return self.async_show_form(
            step_id="token",
            data_schema=STEP_TOKEN_SCHEMA,
            errors=errors,
        )

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """Start re-authentication when the stored access token expires or is revoked."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Let the user re-authenticate via Magic Link or direct Access Token."""
        return self.async_show_menu(
            step_id="reauth_confirm",
            menu_options=["magic_link", "token"],
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Allow reconfiguring authentication credentials for an existing entry."""
        return self.async_show_menu(
            step_id="reconfigure",
            menu_options=["magic_link", "token"],
        )


class ItsMyDogOptionsFlow(OptionsFlowWithReload):
    """Handle options for configuring IT'S MY DOG polling intervals."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Configure fast status/position and slow details polling intervals."""
        if user_input is not None:
            return self.async_create_entry(
                data={
                    CONF_SCAN_INTERVAL: int(user_input[CONF_SCAN_INTERVAL]),
                    CONF_LIVE_TRACKING_SCAN_INTERVAL: int(
                        user_input[CONF_LIVE_TRACKING_SCAN_INTERVAL]
                    ),
                    CONF_DETAILS_SCAN_INTERVAL: int(
                        user_input[CONF_DETAILS_SCAN_INTERVAL]
                    ),
                    CONF_MAX_POSITION_AGE: int(user_input[CONF_MAX_POSITION_AGE]),
                }
            )

        current_fast = self.config_entry.options.get(
            CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL_MINUTES
        )
        current_slow = self.config_entry.options.get(
            CONF_DETAILS_SCAN_INTERVAL, DEFAULT_DETAILS_SCAN_INTERVAL_MINUTES
        )

        current_live = self.config_entry.options.get(
            CONF_LIVE_TRACKING_SCAN_INTERVAL,
            DEFAULT_LIVE_TRACKING_SCAN_INTERVAL_MINUTES,
        )
        current_max_age = self.config_entry.options.get(
            CONF_MAX_POSITION_AGE, DEFAULT_MAX_POSITION_AGE_MINUTES
        )

        schema = probatio.Schema(
            {
                probatio.Required(
                    CONF_SCAN_INTERVAL,
                    default=current_fast,
                ): NumberSelector(
                    NumberSelectorConfig(
                        min=MIN_SCAN_INTERVAL_MINUTES,
                        max=MAX_SCAN_INTERVAL_MINUTES,
                        step=1,
                        unit_of_measurement="min",
                        mode=NumberSelectorMode.BOX,
                    )
                ),
                probatio.Required(
                    CONF_LIVE_TRACKING_SCAN_INTERVAL,
                    default=current_live,
                ): NumberSelector(
                    NumberSelectorConfig(
                        min=MIN_SCAN_INTERVAL_MINUTES,
                        max=MAX_SCAN_INTERVAL_MINUTES,
                        step=1,
                        unit_of_measurement="min",
                        mode=NumberSelectorMode.BOX,
                    )
                ),
                probatio.Required(
                    CONF_DETAILS_SCAN_INTERVAL,
                    default=current_slow,
                ): NumberSelector(
                    NumberSelectorConfig(
                        min=MIN_DETAILS_SCAN_INTERVAL_MINUTES,
                        max=MAX_DETAILS_SCAN_INTERVAL_MINUTES,
                        step=5,
                        unit_of_measurement="min",
                        mode=NumberSelectorMode.BOX,
                    )
                ),
                probatio.Required(
                    CONF_MAX_POSITION_AGE,
                    default=current_max_age,
                ): NumberSelector(
                    NumberSelectorConfig(
                        min=MIN_MAX_POSITION_AGE_MINUTES,
                        max=MAX_MAX_POSITION_AGE_MINUTES,
                        step=5,
                        unit_of_measurement="min",
                        mode=NumberSelectorMode.BOX,
                    )
                ),
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema)
