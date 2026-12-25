"""Select platform for the IT'S MY DOG integration."""

from typing import override

from homeassistant.components.select import SelectEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from .coordinator import (
    ItsMyDogConfigEntry,
    ItsMyDogDetailsCoordinator,
    ItsMyDogDeviceCoordinators,
)
from .entity import ItsMyDogEntity

PARALLEL_UPDATES = 1


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ItsMyDogConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up IT'S MY DOG select entities from a config entry."""
    entities: list[SelectEntity] = []
    for device_coordinators in entry.runtime_data.devices.values():
        options = device_coordinators.get_live_tracking_duration_options()
        if (
            len(options) > 1
            or device_coordinators.details.data.device.features.flexible_live_tracking
        ):
            entities.append(ItsMyDogLiveTrackingDurationSelect(device_coordinators))
    async_add_entities(entities)


class ItsMyDogLiveTrackingDurationSelect(
    ItsMyDogEntity[ItsMyDogDetailsCoordinator],
    RestoreEntity,
    SelectEntity,
):
    """Select entity choosing the duration preset used when enabling live tracking."""

    _attr_entity_category = EntityCategory.CONFIG
    _attr_translation_key = "live_tracking_duration"

    def __init__(self, device_coordinators: ItsMyDogDeviceCoordinators) -> None:
        """Initialize the live tracking duration select entity."""
        super().__init__(
            device_coordinators.details,
            device_coordinators,
            "live_tracking_duration",
        )

    @override
    async def async_added_to_hass(self) -> None:
        """Restore the previously selected duration option across HA restarts."""
        await super().async_added_to_hass()
        last_state = await self.async_get_last_state()
        if last_state is not None and last_state.state in self.options:
            self._device_coordinators.live_tracking_duration_option = last_state.state

    @property
    @override
    def options(self) -> list[str]:
        """Return available live tracking duration options from the tracker."""
        return self._device_coordinators.get_live_tracking_duration_options()

    @property
    @override
    def current_option(self) -> str | None:
        """Return the currently selected duration option."""
        current = self._device_coordinators.live_tracking_duration_option
        if current in self.options:
            return current
        return self.options[0] if self.options else None

    @override
    async def async_select_option(self, option: str) -> None:
        """Update the selected duration preset for future live tracking sessions."""
        self._device_coordinators.live_tracking_duration_option = option
        self.async_write_ha_state()
