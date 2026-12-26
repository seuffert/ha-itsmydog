"""Button platform for the IT'S MY DOG integration."""

from typing import override

from homeassistant.components.button import ButtonEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .api import ItsMyDogError
from .coordinator import (
    ItsMyDogConfigEntry,
    ItsMyDogDeviceCoordinators,
    ItsMyDogStatusCoordinator,
)
from .entity import ItsMyDogEntity

PARALLEL_UPDATES = 1


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ItsMyDogConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up IT'S MY DOG button entities from a config entry."""
    async_add_entities(
        ItsMyDogRefreshButton(device_coordinators)
        for device_coordinators in entry.runtime_data.devices.values()
    )


class ItsMyDogRefreshButton(
    ItsMyDogEntity[ItsMyDogStatusCoordinator],
    ButtonEntity,
):
    """Button entity triggering an immediate manual poll of status and details."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_translation_key = "refresh"

    def __init__(self, device_coordinators: ItsMyDogDeviceCoordinators) -> None:
        """Initialize the manual refresh button."""
        super().__init__(
            device_coordinators.status,
            device_coordinators,
            "refresh",
        )

    @property
    @override
    def available(self) -> bool:
        """Stay available so a refresh can be requested after a failed poll."""
        return True

    @override
    async def async_press(self) -> None:
        """Refresh all data, reloading if trackers were added or removed."""
        entry = self.coordinator.config_entry
        try:
            summaries = await self.coordinator.client.async_get_devices()
        except ItsMyDogError:
            # The refreshes below report connection, auth, and rate-limit problems.
            pass
        else:
            serialnumbers = {summary.serialnumber for summary in summaries}
            if serialnumbers != entry.runtime_data.account_serialnumbers:
                self.hass.config_entries.async_schedule_reload(entry.entry_id)
                return
        await self._device_coordinators.status.async_refresh()
        await self._device_coordinators.details.async_refresh()
