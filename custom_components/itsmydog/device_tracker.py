"""Device tracker platform for the IT'S MY DOG integration."""

from typing import Any, override

from homeassistant.components.device_tracker import SourceType, TrackerEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import (
    ItsMyDogConfigEntry,
    ItsMyDogDeviceCoordinators,
    ItsMyDogStatusCoordinator,
)
from .entity import ItsMyDogEntity

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ItsMyDogConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up IT'S MY DOG GPS device trackers from a config entry."""
    async_add_entities(
        ItsMyDogTrackerEntity(device_coordinators)
        for device_coordinators in entry.runtime_data.devices.values()
    )


class ItsMyDogTrackerEntity(
    ItsMyDogEntity[ItsMyDogStatusCoordinator],
    TrackerEntity,
):
    """GPS location tracker entity for an IT'S MY DOG device."""

    _attr_translation_key = "location"
    _attr_source_type = SourceType.GPS

    def __init__(self, device_coordinators: ItsMyDogDeviceCoordinators) -> None:
        """Initialize the GPS device tracker."""
        super().__init__(
            device_coordinators.status,
            device_coordinators,
            "location",
        )

    @override
    async def async_added_to_hass(self) -> None:
        """Subscribe to slow details updates so refreshed icon URLs propagate."""
        await super().async_added_to_hass()
        self.async_on_remove(
            self._device_coordinators.details.async_add_listener(
                self._handle_details_update
            )
        )

    @callback
    def _handle_details_update(self) -> None:
        """Update state when the details coordinator refreshes metadata/icon."""
        self.async_write_ha_state()

    @property
    @override
    def available(self) -> bool:
        """Keep the last location through failed polls until it is too old."""
        return super().available or self.coordinator.position_is_current

    @property
    @override
    def latitude(self) -> float | None:
        """Return the latest latitude reported by the tracker."""
        pos = self.coordinator.data.latest_position
        return pos.latitude if pos is not None else None

    @property
    @override
    def longitude(self) -> float | None:
        """Return the latest longitude reported by the tracker."""
        pos = self.coordinator.data.latest_position
        return pos.longitude if pos is not None else None

    @property
    @override
    def location_accuracy(self) -> int:
        """Return horizontal GPS accuracy in meters."""
        pos = self.coordinator.data.latest_position
        if pos is None or pos.h_pos_error is None:
            return 0
        return pos.h_pos_error

    @property
    @override
    def entity_picture(self) -> str | None:
        """Return the periodically refreshed signed pet icon URL."""
        return self._device_coordinators.details.data.device.icon

    @property
    @override
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return GPS sample and receipt timestamps from the latest fix."""
        pos = self.coordinator.data.latest_position
        if pos is None:
            return None
        return {
            "sampled_at": (
                pos.sampled_at.isoformat() if pos.sampled_at is not None else None
            ),
            "received_at": pos.received_at.isoformat(),
        }
