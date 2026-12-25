"""Shared base entity for the IT'S MY DOG integration."""

from typing import Any

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .api import Fence
from .const import DOMAIN, MANUFACTURER
from .coordinator import ItsMyDogBaseCoordinator, ItsMyDogDeviceCoordinators


class ItsMyDogEntity[CoordinatorT: ItsMyDogBaseCoordinator[Any]](
    CoordinatorEntity[CoordinatorT]
):
    """Base entity binding all platforms to a shared tracker DeviceInfo."""

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: CoordinatorT,
        device_coordinators: ItsMyDogDeviceCoordinators,
        unique_id_suffix: str,
    ) -> None:
        """Initialize the base entity with stable unique_id and DeviceInfo."""
        super().__init__(coordinator)
        self._device_coordinators = device_coordinators
        serial = device_coordinators.serialnumber
        device = device_coordinators.details.data.device

        self._attr_unique_id = f"{serial}_{unique_id_suffix}"
        model = (
            f"IT'S MY DOG Tracker ({device.type})"
            if device.type
            else "IT'S MY DOG Tracker"
        )
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, serial)},
            manufacturer=MANUFACTURER,
            name=device.name,
            model=model,
            hw_version=device.generation,
            serial_number=serial,
        )

    def _set_fence_name(self, fence: Fence) -> None:
        """Use the fence's current name in the translated entity name."""
        self._attr_translation_placeholders = {
            "fence_name": fence.name or f"#{fence.id}"
        }
        # Home Assistant caches the name and does not track placeholder changes.
        self.__dict__.pop("name", None)
