"""Number platform for the IT'S MY DOG integration."""

from typing import override

from homeassistant.components.number import NumberDeviceClass, NumberEntity, NumberMode
from homeassistant.const import EntityCategory, UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .api import (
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
)
from .entity import ItsMyDogEntity

PARALLEL_UPDATES = 1


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ItsMyDogConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up IT'S MY DOG number entities from a config entry."""
    entities: list[NumberEntity] = []
    for device_coordinators in entry.runtime_data.devices.values():
        details_data = device_coordinators.details.data
        if (
            details_data.device.features.pet_activity
            and details_data.movement_goal is not None
        ):
            entities.append(ItsMyDogMovementGoalNumber(device_coordinators))
    async_add_entities(entities)


class ItsMyDogMovementGoalNumber(
    ItsMyDogEntity[ItsMyDogDetailsCoordinator],
    NumberEntity,
):
    """Number entity to view and adjust the dog's daily movement goal."""

    _attr_entity_category = EntityCategory.CONFIG
    _attr_translation_key = "movement_goal"
    _attr_device_class = NumberDeviceClass.DURATION
    _attr_native_unit_of_measurement = UnitOfTime.MINUTES
    _attr_mode = NumberMode.SLIDER

    def __init__(self, device_coordinators: ItsMyDogDeviceCoordinators) -> None:
        """Initialize the movement goal number entity."""
        super().__init__(
            device_coordinators.details,
            device_coordinators,
            "movement_goal",
        )

    @property
    @override
    def available(self) -> bool:
        """Return True while details and movement goal data are available."""
        return super().available and self.coordinator.data.movement_goal is not None

    @property
    @override
    def native_min_value(self) -> float:
        """Return the minimum allowed movement goal in minutes."""
        goal = self.coordinator.data.movement_goal
        return float(goal.limits.min) if goal is not None else 15.0

    @property
    @override
    def native_max_value(self) -> float:
        """Return the maximum allowed movement goal in minutes."""
        goal = self.coordinator.data.movement_goal
        return float(goal.limits.max) if goal is not None else 180.0

    @property
    @override
    def native_step(self) -> float:
        """Return the allowed step increment in minutes."""
        goal = self.coordinator.data.movement_goal
        return float(goal.limits.step) if goal is not None else 5.0

    @property
    @override
    def native_value(self) -> float | None:
        """Return the current daily movement goal in minutes."""
        goal = self.coordinator.data.movement_goal
        return float(goal.minutes) if goal is not None else None

    @override
    async def async_set_native_value(self, value: float) -> None:
        """Persist a new daily movement goal via the API."""
        minutes = round(value)
        time_zone = self.hass.config.time_zone or "UTC"
        try:
            await self.coordinator.client.async_set_movement_goal(
                self.coordinator.serialnumber,
                minutes,
                time_zone=time_zone,
            )
        except ItsMyDogAuthError as err:
            self.coordinator.config_entry.async_start_reauth(self.hass)
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="invalid_auth",
            ) from err
        except ItsMyDogPaymentRequiredError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="payment_required",
            ) from err
        except ItsMyDogRateLimitError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="rate_limited",
            ) from err
        except ItsMyDogConnectionError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="cannot_connect",
            ) from err
        except ItsMyDogError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="action_failed",
            ) from err

        await self.coordinator.async_request_refresh()
