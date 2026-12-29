"""Switch platform for the IT'S MY DOG integration."""

from typing import Any, override

from homeassistant.components.switch import SwitchEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .api import (
    Fence,
    ItsMyDogAuthError,
    ItsMyDogConnectionError,
    ItsMyDogError,
    ItsMyDogPaymentRequiredError,
    ItsMyDogRateLimitError,
)
from .const import DOMAIN
from .coordinator import (
    ItsMyDogConfigEntry,
    ItsMyDogDetailsCoordinator,
    ItsMyDogDeviceCoordinators,
    ItsMyDogStatusCoordinator,
    parse_duration_option,
)
from .entity import ItsMyDogEntity

PARALLEL_UPDATES = 1


def _raise_for_api_error(
    hass: HomeAssistant,
    entry: ItsMyDogConfigEntry,
    err: ItsMyDogError,
) -> None:
    """Map an API exception during a switch action into a translated HA error."""
    if isinstance(err, ItsMyDogAuthError):
        entry.async_start_reauth(hass)
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="invalid_auth",
        ) from err
    if isinstance(err, ItsMyDogPaymentRequiredError):
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="payment_required",
        ) from err
    if isinstance(err, ItsMyDogRateLimitError):
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="rate_limited",
        ) from err
    if isinstance(err, ItsMyDogConnectionError):
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="cannot_connect",
        ) from err
    raise HomeAssistantError(
        translation_domain=DOMAIN,
        translation_key="action_failed",
    ) from err


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ItsMyDogConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up IT'S MY DOG switch entities from a config entry."""
    entities: list[SwitchEntity] = []

    for device_coordinators in entry.runtime_data.devices.values():
        details_data = device_coordinators.details.data
        features = details_data.device.features

        entities.append(ItsMyDogLiveTrackingSwitch(device_coordinators))
        if features.energy_saving_mode:
            entities.append(ItsMyDogEnergySavingSwitch(device_coordinators))
        if features.flash_light:
            entities.append(ItsMyDogFlashlightSwitch(device_coordinators))

        fence_ids: set[int] = set()
        for fence in details_data.fences:
            fence_ids.add(fence.id)
            entities.append(
                ItsMyDogFenceNotificationsSwitch(device_coordinators, fence)
            )

        @callback
        def _async_add_new_fence_switches(
            dev_coords: ItsMyDogDeviceCoordinators = device_coordinators,
            tracked_ids: set[int] = fence_ids,
        ) -> None:
            new_entities: list[SwitchEntity] = []
            tracked_ids.intersection_update(
                fence.id for fence in dev_coords.details.data.fences
            )
            for fence in dev_coords.details.data.fences:
                if fence.id not in tracked_ids:
                    tracked_ids.add(fence.id)
                    new_entities.append(
                        ItsMyDogFenceNotificationsSwitch(dev_coords, fence)
                    )
            if new_entities:
                async_add_entities(new_entities)

        entry.async_on_unload(
            device_coordinators.details.async_add_listener(
                _async_add_new_fence_switches
            )
        )

    async_add_entities(entities)


class ItsMyDogLiveTrackingSwitch(
    ItsMyDogEntity[ItsMyDogStatusCoordinator],
    SwitchEntity,
):
    """Switch to enable or disable live GPS tracking on the tracker."""

    _attr_translation_key = "live_tracking"

    def __init__(self, device_coordinators: ItsMyDogDeviceCoordinators) -> None:
        """Initialize the live tracking switch."""
        super().__init__(
            device_coordinators.status,
            device_coordinators,
            "live_tracking",
        )

    @property
    @override
    def is_on(self) -> bool:
        """Return True when live tracking is currently enabled."""
        return self.coordinator.data.status.live_tracking.enabled

    @override
    async def async_turn_on(self, **kwargs: Any) -> None:
        """Enable live tracking using the currently selected duration preset."""
        minutes = parse_duration_option(
            self._device_coordinators.live_tracking_duration_option
        )
        try:
            await self.coordinator.client.async_set_live_tracking(
                self.coordinator.serialnumber,
                enabled=True,
                minutes=minutes,
            )
        except ItsMyDogError as err:
            _raise_for_api_error(self.hass, self.coordinator.config_entry, err)
        await self.coordinator.async_request_refresh()

    @override
    async def async_turn_off(self, **kwargs: Any) -> None:
        """Disable live tracking."""
        try:
            await self.coordinator.client.async_set_live_tracking(
                self.coordinator.serialnumber,
                enabled=False,
            )
        except ItsMyDogError as err:
            _raise_for_api_error(self.hass, self.coordinator.config_entry, err)
        await self.coordinator.async_request_refresh()


class ItsMyDogEnergySavingSwitch(
    ItsMyDogEntity[ItsMyDogStatusCoordinator],
    SwitchEntity,
):
    """Switch to enable or disable tracker energy-saving mode."""

    _attr_translation_key = "energy_saving"

    def __init__(self, device_coordinators: ItsMyDogDeviceCoordinators) -> None:
        """Initialize the energy saving switch."""
        super().__init__(
            device_coordinators.status,
            device_coordinators,
            "energy_saving",
        )

    @property
    @override
    def is_on(self) -> bool:
        """Return True when energy-saving mode is active."""
        return self.coordinator.data.status.energy_saving.enabled

    @override
    async def async_turn_on(self, **kwargs: Any) -> None:
        """Enable energy-saving mode."""
        try:
            await self.coordinator.client.async_set_energy_saving(
                self.coordinator.serialnumber,
                enabled=True,
            )
        except ItsMyDogError as err:
            _raise_for_api_error(self.hass, self.coordinator.config_entry, err)
        await self.coordinator.async_request_refresh()

    @override
    async def async_turn_off(self, **kwargs: Any) -> None:
        """Disable energy-saving mode."""
        try:
            await self.coordinator.client.async_set_energy_saving(
                self.coordinator.serialnumber,
                enabled=False,
            )
        except ItsMyDogError as err:
            _raise_for_api_error(self.hass, self.coordinator.config_entry, err)
        await self.coordinator.async_request_refresh()


class ItsMyDogFlashlightSwitch(
    ItsMyDogEntity[ItsMyDogStatusCoordinator],
    SwitchEntity,
):
    """Switch to control the tracker's built-in LED flashlight."""

    _attr_translation_key = "flashlight"

    def __init__(self, device_coordinators: ItsMyDogDeviceCoordinators) -> None:
        """Initialize the flashlight switch."""
        super().__init__(
            device_coordinators.status,
            device_coordinators,
            "flashlight",
        )

    @property
    @override
    def available(self) -> bool:
        """Return True when the LED can be activated or is currently on."""
        status = self.coordinator.data.status
        return super().available and (
            status.led_activatable or status.flashlight_enabled
        )

    @property
    @override
    def is_on(self) -> bool:
        """Return True when the flashlight is enabled."""
        return self.coordinator.data.status.flashlight_enabled

    @override
    async def async_turn_on(self, **kwargs: Any) -> None:
        """Turn the flashlight on."""
        try:
            await self.coordinator.client.async_set_flashlight(
                self.coordinator.serialnumber,
                enabled=True,
            )
        except ItsMyDogError as err:
            _raise_for_api_error(self.hass, self.coordinator.config_entry, err)
        await self.coordinator.async_request_refresh()

    @override
    async def async_turn_off(self, **kwargs: Any) -> None:
        """Turn the flashlight off."""
        try:
            await self.coordinator.client.async_set_flashlight(
                self.coordinator.serialnumber,
                enabled=False,
            )
        except ItsMyDogError as err:
            _raise_for_api_error(self.hass, self.coordinator.config_entry, err)
        await self.coordinator.async_request_refresh()


class ItsMyDogFenceNotificationsSwitch(
    ItsMyDogEntity[ItsMyDogDetailsCoordinator],
    SwitchEntity,
):
    """Configuration switch to mute/unmute IMD notifications for a Safe Zone."""

    _attr_entity_category = EntityCategory.CONFIG
    _attr_translation_key = "safe_zone_notifications"

    def __init__(
        self,
        device_coordinators: ItsMyDogDeviceCoordinators,
        fence: Fence,
    ) -> None:
        """Initialize the per-fence notification switch."""
        super().__init__(
            device_coordinators.details,
            device_coordinators,
            f"safe_zone_{fence.id}_notifications",
        )
        self._fence_id = fence.id
        self._set_fence_name(fence)

    def _get_fence(self) -> Fence | None:
        """Look up the latest definition for this fence ID."""
        for fence in self.coordinator.data.fences:
            if fence.id == self._fence_id:
                return fence
        return None

    @override
    @callback
    def _handle_coordinator_update(self) -> None:
        """Keep fence name placeholder updated when details refresh."""
        fence = self._get_fence()
        if fence is not None:
            self._set_fence_name(fence)
        super()._handle_coordinator_update()

    @property
    @override
    def available(self) -> bool:
        """Return True while details are available and the fence still exists."""
        return super().available and self._get_fence() is not None

    @property
    @override
    def is_on(self) -> bool | None:
        """Return True when notifications are enabled for this Safe Zone."""
        fence = self._get_fence()
        if fence is None:
            return None
        return fence.notification_setting.notifications

    @override
    async def async_turn_on(self, **kwargs: Any) -> None:
        """Enable notifications for this Safe Zone."""
        try:
            await self.coordinator.client.async_update_fence_notification_setting(
                self.coordinator.serialnumber,
                self._fence_id,
                notifications=True,
            )
        except ItsMyDogError as err:
            _raise_for_api_error(self.hass, self.coordinator.config_entry, err)
        await self.coordinator.async_request_refresh()

    @override
    async def async_turn_off(self, **kwargs: Any) -> None:
        """Mute notifications for this Safe Zone."""
        try:
            await self.coordinator.client.async_update_fence_notification_setting(
                self.coordinator.serialnumber,
                self._fence_id,
                notifications=False,
            )
        except ItsMyDogError as err:
            _raise_for_api_error(self.hass, self.coordinator.config_entry, err)
        await self.coordinator.async_request_refresh()
