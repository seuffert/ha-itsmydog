"""Diagnostics support for the IT'S MY DOG integration."""

from dataclasses import asdict
from datetime import date, datetime
from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_ACCESS_TOKEN, CONF_EMAIL
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceEntry

from .const import CONF_USER_ID, DOMAIN
from .coordinator import (
    ItsMyDogBaseCoordinator,
    ItsMyDogConfigEntry,
    ItsMyDogDeviceCoordinators,
    ItsMyDogRuntimeData,
)

TO_REDACT: frozenset[str] = frozenset(
    {
        CONF_ACCESS_TOKEN,
        CONF_EMAIL,
        CONF_USER_ID,
        "serialnumber",
        "icon",
        "lat",
        "lng",
        "latitude",
        "longitude",
        "name",
        "fence_name",
    }
)


def _serialize_value(value: Any) -> Any:
    """Recursively convert datetime/date values into JSON-safe ISO strings."""
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, dict):
        return {key: _serialize_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_serialize_value(item) for item in value]
    return value


def _coordinator_meta(coordinator: ItsMyDogBaseCoordinator[Any]) -> dict[str, Any]:
    """Build non-PII diagnostic metadata for a coordinator."""
    interval = coordinator.update_interval
    return {
        "last_update_success": coordinator.last_update_success,
        "last_sync_at": (
            coordinator.last_sync_at.isoformat()
            if coordinator.last_sync_at is not None
            else None
        ),
        "base_update_interval_s": round(
            coordinator.base_update_interval.total_seconds()
        ),
        "current_update_interval_s": (
            round(interval.total_seconds()) if interval is not None else None
        ),
        "rate_limit_backoff_count": coordinator.rate_limit_backoff_count,
    }


def _device_diagnostics(
    device_coordinators: ItsMyDogDeviceCoordinators,
) -> dict[str, Any]:
    """Assemble redacted diagnostic state for one tracker."""
    details = device_coordinators.details.data
    status_data = device_coordinators.status.data

    device_dict = _serialize_value(asdict(details.device))
    status_dict = _serialize_value(asdict(status_data.status))
    position_dict = (
        _serialize_value(asdict(status_data.latest_position))
        if status_data.latest_position is not None
        else None
    )
    fences_list = [_serialize_value(asdict(fence)) for fence in details.fences]
    goal_dict = (
        _serialize_value(asdict(details.movement_goal))
        if details.movement_goal is not None
        else None
    )
    activity_dict = (
        _serialize_value(asdict(details.activity))
        if details.activity is not None
        else None
    )

    payload: dict[str, Any] = {
        "coordinators": {
            "status": _coordinator_meta(device_coordinators.status),
            "details": _coordinator_meta(device_coordinators.details),
        },
        "live_tracking_duration_option": (
            device_coordinators.live_tracking_duration_option
        ),
        "failed_parts": sorted(details.failed_parts),
        "device": device_dict,
        "status": status_dict,
        "latest_position": position_dict,
        "fences_count": len(fences_list),
        "fences": fences_list,
        "movement_goal": goal_dict,
        "activity": activity_dict,
        "recent_trips_count": len(details.trips),
    }
    return async_redact_data(payload, TO_REDACT)


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant,
    entry: ItsMyDogConfigEntry,
) -> dict[str, Any]:
    """Return diagnostics for an IT'S MY DOG config entry."""
    entry_info = {
        "state": entry.state.value,
        "error_reason": entry.error_reason_translation_key,
        "data": async_redact_data(dict(entry.data), TO_REDACT),
        "options": dict(entry.options),
    }
    # runtime_data only exists after a successful setup.
    runtime: ItsMyDogRuntimeData | None = getattr(entry, "runtime_data", None)
    if runtime is None:
        return {"entry": entry_info}
    return {
        "entry": entry_info,
        "client": {
            "rate_limit_remaining_s": round(runtime.client.rate_limit_remaining, 1),
        },
        "devices_count": len(runtime.devices),
        "devices": [
            _device_diagnostics(device_coordinators)
            for device_coordinators in runtime.devices.values()
        ],
    }


async def async_get_device_diagnostics(
    hass: HomeAssistant,
    entry: ItsMyDogConfigEntry,
    device: DeviceEntry,
) -> dict[str, Any]:
    """Return diagnostics for a single IT'S MY DOG tracker device."""
    runtime: ItsMyDogRuntimeData | None = getattr(entry, "runtime_data", None)
    if runtime is None:
        return {"device": None}
    for domain, identifier in device.identifiers:
        if domain == DOMAIN and identifier in runtime.devices:
            return {
                "client": {
                    "rate_limit_remaining_s": round(
                        runtime.client.rate_limit_remaining, 1
                    ),
                },
                "device": _device_diagnostics(runtime.devices[identifier]),
            }
    return {"device": None}
