"""Binary sensor platform for the IT'S MY DOG integration."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, override

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .api import Fence
from .coordinator import (
    ItsMyDogConfigEntry,
    ItsMyDogDetailsCoordinator,
    ItsMyDogDetailsData,
    ItsMyDogDeviceCoordinators,
    ItsMyDogStatusCoordinator,
    ItsMyDogStatusData,
)
from .entity import ItsMyDogEntity

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class ItsMyDogStatusBinarySensorEntityDescription(BinarySensorEntityDescription):
    """Describes a binary sensor backed by the fast status coordinator."""

    value_fn: Callable[[ItsMyDogStatusData], bool | None]
    exists_fn: Callable[[ItsMyDogDetailsData], bool] = lambda _: True


@dataclass(frozen=True, kw_only=True)
class ItsMyDogDetailsBinarySensorEntityDescription(BinarySensorEntityDescription):
    """Describes a binary sensor backed by the slow details coordinator."""

    value_fn: Callable[[ItsMyDogDetailsData], bool | None]
    exists_fn: Callable[[ItsMyDogDetailsData], bool] = lambda _: True


def _goal_reached_today(data: ItsMyDogDetailsData) -> bool | None:
    """Return whether today's daily movement goal has been reached."""
    if data.activity is None:
        return None
    today = data.activity.for_day(dt_util.now().date())
    return today.goal_reached if today is not None else None


STATUS_BINARY_SENSORS: tuple[ItsMyDogStatusBinarySensorEntityDescription, ...] = (
    ItsMyDogStatusBinarySensorEntityDescription(
        key="charging",
        translation_key="charging",
        device_class=BinarySensorDeviceClass.BATTERY_CHARGING,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: data.status.charging,
    ),
    ItsMyDogStatusBinarySensorEntityDescription(
        key="online",
        translation_key="online",
        device_class=BinarySensorDeviceClass.CONNECTIVITY,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: not data.status.offline,
    ),
    ItsMyDogStatusBinarySensorEntityDescription(
        key="flashlight_available",
        translation_key="flashlight_available",
        entity_category=EntityCategory.DIAGNOSTIC,
        exists_fn=lambda details: details.device.features.flash_light,
        value_fn=lambda data: data.status.led_activatable,
    ),
)

DETAILS_BINARY_SENSORS: tuple[ItsMyDogDetailsBinarySensorEntityDescription, ...] = (
    ItsMyDogDetailsBinarySensorEntityDescription(
        key="movement_goal_reached",
        translation_key="movement_goal_reached",
        exists_fn=lambda details: details.device.features.pet_activity,
        value_fn=_goal_reached_today,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ItsMyDogConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up IT'S MY DOG binary sensor entities from a config entry."""
    entities: list[BinarySensorEntity] = []
    known_fences: dict[str, set[int]] = {}

    for serial, device_coordinators in entry.runtime_data.devices.items():
        details_data = device_coordinators.details.data
        entities.extend(
            ItsMyDogStatusBinarySensor(device_coordinators, description)
            for description in STATUS_BINARY_SENSORS
            if description.exists_fn(details_data)
        )
        entities.extend(
            ItsMyDogDetailsBinarySensor(device_coordinators, description)
            for description in DETAILS_BINARY_SENSORS
            if description.exists_fn(details_data)
        )

        fence_ids: set[int] = set()
        for fence in details_data.fences:
            fence_ids.add(fence.id)
            entities.append(ItsMyDogSafeZoneBinarySensor(device_coordinators, fence))
        known_fences[serial] = fence_ids

        @callback
        def _async_add_new_fences(
            dev_coords: ItsMyDogDeviceCoordinators = device_coordinators,
            tracked_ids: set[int] = fence_ids,
        ) -> None:
            new_entities: list[BinarySensorEntity] = []
            tracked_ids.intersection_update(
                fence.id for fence in dev_coords.details.data.fences
            )
            for fence in dev_coords.details.data.fences:
                if fence.id not in tracked_ids:
                    tracked_ids.add(fence.id)
                    new_entities.append(ItsMyDogSafeZoneBinarySensor(dev_coords, fence))
            if new_entities:
                async_add_entities(new_entities)

        entry.async_on_unload(
            device_coordinators.details.async_add_listener(_async_add_new_fences)
        )

    async_add_entities(entities)


class ItsMyDogStatusBinarySensor(
    ItsMyDogEntity[ItsMyDogStatusCoordinator],
    BinarySensorEntity,
):
    """Binary sensor backed by the fast status coordinator."""

    entity_description: ItsMyDogStatusBinarySensorEntityDescription

    def __init__(
        self,
        device_coordinators: ItsMyDogDeviceCoordinators,
        description: ItsMyDogStatusBinarySensorEntityDescription,
    ) -> None:
        """Initialize the status binary sensor."""
        super().__init__(
            device_coordinators.status,
            device_coordinators,
            description.key,
        )
        self.entity_description = description

    @property
    @override
    def is_on(self) -> bool | None:
        """Return the binary state from the latest status snapshot."""
        return self.entity_description.value_fn(self.coordinator.data)


class ItsMyDogDetailsBinarySensor(
    ItsMyDogEntity[ItsMyDogDetailsCoordinator],
    BinarySensorEntity,
):
    """Binary sensor backed by the slow details coordinator."""

    entity_description: ItsMyDogDetailsBinarySensorEntityDescription

    def __init__(
        self,
        device_coordinators: ItsMyDogDeviceCoordinators,
        description: ItsMyDogDetailsBinarySensorEntityDescription,
    ) -> None:
        """Initialize the details binary sensor."""
        super().__init__(
            device_coordinators.details,
            device_coordinators,
            description.key,
        )
        self.entity_description = description

    @property
    @override
    def is_on(self) -> bool | None:
        """Return the binary state from the latest details snapshot."""
        return self.entity_description.value_fn(self.coordinator.data)


class ItsMyDogSafeZoneBinarySensor(
    ItsMyDogEntity[ItsMyDogStatusCoordinator],
    BinarySensorEntity,
):
    """Presence binary sensor reporting whether the tracker is inside an IMD Safe Zone."""

    _attr_device_class = BinarySensorDeviceClass.PRESENCE
    _attr_translation_key = "safe_zone"

    def __init__(
        self,
        device_coordinators: ItsMyDogDeviceCoordinators,
        fence: Fence,
    ) -> None:
        """Initialize the per-fence Safe Zone presence binary sensor."""
        super().__init__(
            device_coordinators.status,
            device_coordinators,
            f"safe_zone_{fence.id}",
        )
        self._fence_id = fence.id
        self._inside: bool | None = None
        self._set_fence_name(fence)
        self._update_inside()

    @override
    async def async_added_to_hass(self) -> None:
        """Also listen to details coordinator updates for fence definition changes."""
        await super().async_added_to_hass()
        self.async_on_remove(
            self._device_coordinators.details.async_add_listener(
                self._handle_details_update
            )
        )

    @callback
    def _handle_details_update(self) -> None:
        """Refresh state if fence coordinates, radius, or name changed."""
        fence = self._get_fence()
        if fence is not None:
            self._set_fence_name(fence)
        self._update_inside()
        self.async_write_ha_state()

    @override
    @callback
    def _handle_coordinator_update(self) -> None:
        """Evaluate the Safe Zone against the latest GPS position."""
        self._update_inside()
        super()._handle_coordinator_update()

    def _update_inside(self) -> None:
        """Recalculate presence, ignoring fixes too inaccurate to decide."""
        fence = self._get_fence()
        pos = self.coordinator.data.latest_position
        if fence is None or pos is None:
            self._inside = None
        else:
            self._inside = fence.contains_position(pos, previous=self._inside)

    def _get_fence(self) -> Fence | None:
        """Look up the latest definition for this fence ID."""
        for fence in self._device_coordinators.details.data.fences:
            if fence.id == self._fence_id:
                return fence
        return None

    @property
    @override
    def available(self) -> bool:
        """Return True while the fence exists and data is usable.

        A failed poll alone must not trigger zone automations, so the last state
        is kept until the position is too old.
        """
        return (
            super().available or self.coordinator.position_is_current
        ) and self._get_fence() is not None

    @property
    @override
    def is_on(self) -> bool | None:
        """Return True inside the Safe Zone, or None if the position is too old."""
        return self._inside if self.coordinator.position_is_current else None

    @property
    @override
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return Safe Zone geometry and computed distance in meters."""
        fence = self._get_fence()
        if fence is None:
            return None
        pos = self.coordinator.data.latest_position
        distance_m = (
            round(fence.distance_to_m(pos.latitude, pos.longitude), 1)
            if pos is not None
            else None
        )
        return {
            "fence_id": fence.id,
            "fence_name": fence.name,
            "latitude": fence.latitude,
            "longitude": fence.longitude,
            "radius_m": fence.radius,
            "direction": fence.direction,
            "distance_m": distance_m,
        }
