"""Service handlers for the KEBA REST API integration."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

import voluptuous as vol
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import device_registry as dr

from .api import KebaRestIntegrationApiClientError
from .const import DOMAIN

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant, ServiceCall

    from .data import KebaRestIntegrationConfigEntry

_LOGGER = logging.getLogger(__name__)

SERVICE_FETCH_DATA = "fetch_data"
SERVICE_START_CHARGING = "start_charging"
SERVICE_STOP_CHARGING = "stop_charging"
SERVICE_START_BOOST = "start_boost"
SERVICE_STOP_BOOST = "stop_boost"
SERVICE_SET_PHASES = "set_phases"
_PHASE_CHOICES = {"1": 1, "3": 3}
GLOBAL_SERVICE_SCHEMA = vol.Schema({}, extra=vol.ALLOW_EXTRA)


def _as_list(value: Any) -> list[str]:
    """Normalize service target values to a list of strings."""
    if value is None:
        return []
    if isinstance(value, list):
        return [str(v) for v in value]
    return [str(value)]


def _resolve_target(
    hass: HomeAssistant,
    call: ServiceCall,
) -> tuple[KebaRestIntegrationConfigEntry, dr.AnyDeviceEntry]:
    """Resolve the selected device to its loaded integration entry."""
    device_ids = _as_list(call.data.get("device_id"))
    if not device_ids and isinstance(call.data.get("target"), dict):
        device_ids = _as_list(call.data["target"].get("device_id"))

    if not device_ids:
        msg = "No wallbox selected. Please select a device."
        raise ServiceValidationError(msg)

    device_registry = dr.async_get(hass)
    device_entry = device_registry.async_get(device_ids[0])
    if device_entry is None:
        msg = "Selected wallbox device was not found."
        raise ServiceValidationError(msg)

    entries_by_id: dict[str, KebaRestIntegrationConfigEntry] = {
        e.entry_id: e
        for e in hass.config_entries.async_entries(DOMAIN)
        if getattr(e, "runtime_data", None) is not None
    }

    if not entries_by_id:
        msg = "No loaded config entry available for this integration."
        raise ServiceValidationError(msg)

    config_entry_ids = (
        [device_entry.config_entry_id]
        if device_entry.config_entry_id is not None
        else list(device_entry.config_entries)
    )
    for entry_id in config_entry_ids:
        if entry_id in entries_by_id:
            return entries_by_id[entry_id], device_entry

    msg = "Selected device is not linked to a loaded entry."
    raise ServiceValidationError(msg)


def _resolve_entry_target(
    hass: HomeAssistant,
    call: ServiceCall,
) -> KebaRestIntegrationConfigEntry:
    """
    Resolve any device of this integration to its config entry.

    Used by station-wide actions, which accept the KEBA System device as well
    as any wallbox device of the same entry.
    """
    entry, _device_entry = _resolve_target(hass, call)
    return entry


def _resolve_device_target(
    hass: HomeAssistant,
    call: ServiceCall,
) -> tuple[KebaRestIntegrationConfigEntry, str]:
    """
    Resolve selected device target to integration entry and wallbox serial.

    The selected device must belong to this integration and expose a
    `(DOMAIN, serial)` device identifier.
    """
    target_entry, device_entry = _resolve_target(hass, call)
    serial_candidates = [
        value
        for (identifier_domain, value) in device_entry.identifiers
        if identifier_domain == DOMAIN and value != target_entry.entry_id
    ]
    if not serial_candidates:
        msg = "Unable to determine wallbox serial number."
        raise ServiceValidationError(msg)

    return target_entry, str(serial_candidates[0])


def _boost_duration_seconds(call: ServiceCall) -> int:
    """Return the requested boost duration in whole seconds (> 0)."""
    raw = call.data.get("duration")
    try:
        duration = cv.time_period(raw) if raw is not None else None
    except vol.Invalid:
        duration = None
    seconds = int(duration.total_seconds()) if duration is not None else 0
    if seconds <= 0:
        msg = "Please enter a boost duration greater than zero."
        raise ServiceValidationError(msg)
    return seconds


async def _refresh_after_action(
    entry: KebaRestIntegrationConfigEntry, action: str
) -> None:
    """Refresh wallbox data after an action and report a failed refresh."""
    await entry.runtime_data.coordinator.async_request_refresh()
    if not entry.runtime_data.coordinator.last_update_success:
        msg = f"Unable to refresh wallbox data after {action}."
        raise HomeAssistantError(msg)


async def _handle_start_boost(hass: HomeAssistant, call: ServiceCall) -> None:
    """Handle start_boost: POST /v2/configs/lmgmt/boost."""
    entry = _resolve_entry_target(hass, call)
    seconds = _boost_duration_seconds(call)
    try:
        await entry.runtime_data.client.async_start_boost(seconds)
    except KebaRestIntegrationApiClientError as exc:
        msg = f"Unable to start the boost: {exc}"
        raise HomeAssistantError(msg) from exc
    await _refresh_after_action(entry, "starting the boost")


async def _handle_stop_boost(hass: HomeAssistant, call: ServiceCall) -> None:
    """Handle stop_boost: DELETE /v2/configs/lmgmt/boost."""
    entry = _resolve_entry_target(hass, call)
    try:
        await entry.runtime_data.client.async_stop_boost()
    except KebaRestIntegrationApiClientError as exc:
        msg = f"Unable to stop the boost: {exc}"
        raise HomeAssistantError(msg) from exc
    await _refresh_after_action(entry, "stopping the boost")


async def _handle_fetch_data(hass: HomeAssistant, call: ServiceCall) -> None:
    """Handle global fetch_data service call."""
    entry, _serial = _resolve_device_target(hass, call)
    await entry.runtime_data.coordinator.async_request_refresh()
    if not entry.runtime_data.coordinator.last_update_success:
        msg = "Unable to fetch wallbox data."
        raise HomeAssistantError(msg)


def _token_id(call: ServiceCall) -> str | None:
    """Return the trimmed RFID token id of a call, or None if not given."""
    raw = call.data.get("token_id")
    token = str(raw).strip() if raw is not None else ""
    return token or None


def _number_of_phases(call: ServiceCall) -> int:
    """Return the requested number of phases (1 or 3)."""
    raw = call.data.get("phases")
    key = str(raw).strip() if isinstance(raw, (str, int)) else ""
    if isinstance(raw, bool) or key not in _PHASE_CHOICES:
        msg = "Please choose 1 or 3 phases."
        raise ServiceValidationError(msg)
    return _PHASE_CHOICES[key]


async def _handle_start_charging(hass: HomeAssistant, call: ServiceCall) -> None:
    """Handle start_charging, optionally authorized by an RFID token id."""
    entry, serial = _resolve_device_target(hass, call)
    try:
        await entry.runtime_data.client.async_set_wallbox_start_charging(
            serial, token_id=_token_id(call)
        )
    except KebaRestIntegrationApiClientError as exc:
        msg = f"Unable to start charging wallbox {serial}: {exc}"
        raise HomeAssistantError(msg) from exc
    await _refresh_after_action(entry, "starting charging")


async def _handle_stop_charging(hass: HomeAssistant, call: ServiceCall) -> None:
    """Handle global stop_charging service call."""
    entry, serial = _resolve_device_target(hass, call)
    try:
        await entry.runtime_data.client.async_set_wallbox_stop_charging(serial)
    except KebaRestIntegrationApiClientError as exc:
        msg = f"Unable to stop charging wallbox {serial}: {exc}"
        raise HomeAssistantError(msg) from exc
    await _refresh_after_action(entry, "stopping charging")


async def _handle_set_phases(hass: HomeAssistant, call: ServiceCall) -> None:
    """Handle set_phases: POST /v2/wallboxes/{sn}/phase-toggle."""
    entry, serial = _resolve_device_target(hass, call)
    phases = _number_of_phases(call)
    try:
        await entry.runtime_data.client.async_set_phases(serial, phases)
    except KebaRestIntegrationApiClientError as exc:
        msg = f"Unable to switch wallbox {serial} to {phases} phase(s): {exc}"
        raise HomeAssistantError(msg) from exc
    await _refresh_after_action(entry, "switching phases")


def _build_service_handlers(
    hass: HomeAssistant,
) -> dict[str, Any]:
    """Return service handlers bound to the Home Assistant instance."""

    async def _fetch_data_handler(call: ServiceCall) -> None:
        await _handle_fetch_data(hass, call)

    async def _start_charging_handler(call: ServiceCall) -> None:
        await _handle_start_charging(hass, call)

    async def _stop_charging_handler(call: ServiceCall) -> None:
        await _handle_stop_charging(hass, call)

    async def _start_boost_handler(call: ServiceCall) -> None:
        await _handle_start_boost(hass, call)

    async def _stop_boost_handler(call: ServiceCall) -> None:
        await _handle_stop_boost(hass, call)

    async def _set_phases_handler(call: ServiceCall) -> None:
        await _handle_set_phases(hass, call)

    return {
        SERVICE_FETCH_DATA: _fetch_data_handler,
        SERVICE_START_CHARGING: _start_charging_handler,
        SERVICE_STOP_CHARGING: _stop_charging_handler,
        SERVICE_START_BOOST: _start_boost_handler,
        SERVICE_STOP_BOOST: _stop_boost_handler,
        SERVICE_SET_PHASES: _set_phases_handler,
    }


def async_register_wallbox_services(
    hass: HomeAssistant,
) -> None:
    """
    Register integration-wide target-based services.

    The services are registered once per Home Assistant instance and reused
    for all loaded config entries.
    """
    handlers = _build_service_handlers(hass)
    for service_name, handler in handlers.items():
        if hass.services.has_service(DOMAIN, service_name):
            continue

        hass.services.async_register(
            DOMAIN,
            service_name,
            handler,
            schema=GLOBAL_SERVICE_SCHEMA,  # type: ignore[arg-type]
        )
        _LOGGER.debug("Registered service %s.%s", DOMAIN, service_name)
