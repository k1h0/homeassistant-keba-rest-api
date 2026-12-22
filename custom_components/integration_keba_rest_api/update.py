"""KEBA firmware update entity."""

from __future__ import annotations

import asyncio
import logging
import re
from dataclasses import replace
from typing import TYPE_CHECKING, Any

import aiohttp
from homeassistant.components.update import (
    UpdateDeviceClass,
    UpdateEntity,
    UpdateEntityFeature,
)
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .api import (
    KebaRestIntegrationApiClientCommunicationError,
    KebaRestIntegrationApiClientError,
)
from .const import LOGGER
from .coordinator import KebaUpdateCoordinator, bounded_percentage
from .data import KebaUpdateState
from .entity import system_device_info

PARALLEL_UPDATES = 1

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant
    from homeassistant.helpers.entity_platform import AddEntitiesCallback

_INSTALL_RETRIES = 30
_INSTALL_RETRY_INTERVAL = 10
_POLL_INTERVAL = 5
_MAX_INSTALL_SECONDS = 3600
_LOG_COUNT = 50
# Tolerate failing status requests this long, e.g. while the station reboots.
_STATUS_ERROR_TOLERANCE = 600
# Terminal or idle statuses seen this early may still stem from a previous update.
_START_GRACE_SECONDS = 120
_MAX_LOG_LENGTH = 8000
_ERR_NO_UPDATE = "KEBA did not provide an installable update"
_ERR_UPDATE_RUNNING = "A KEBA firmware update is already running"
_ERR_LOCK_UNKNOWN = "Unable to check whether a KEBA firmware update is running"
_ERR_VERSION_UNAVAILABLE = "The requested KEBA firmware version is unavailable"
_ERR_UPDATE_FAILED = "KEBA firmware update failed"
_ERR_UPDATE_TIMEOUT = "KEBA firmware update timed out"
_ERR_UPDATE_NOT_CONFIRMED = (
    "KEBA did not confirm the firmware update: status stayed {status} and the "
    "installed version did not change"
)
_IDLE = "IDLE"
_INSTALLED = "INSTALLED"
_ACTIVE_STATUSES = {
    "DOWNLOADING",
    "DOWNLOADED",
    "DOWNLOAD_SCHEDULED",
    "INSTALL_SCHEDULED",
    "INSTALLING",
    "PREPARING",
    "SIGNATURE_VERIFIED",
}
_TERMINAL_STATUSES = {
    "CANCELLED",
    "DOWNLOAD_FAILED",
    "INSTALLATION_FAILED",
    "INSTALLED",
    "INVALID_SIGNATURE",
}
_FAILED_STATUSES = _TERMINAL_STATUSES - {_INSTALLED}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the KEBA firmware update entity."""
    del hass
    coordinator = entry.runtime_data.update_coordinator
    if coordinator is not None:
        async_add_entities([KebaFirmwareUpdateEntity(coordinator)])


class KebaFirmwareUpdateEntity(CoordinatorEntity[KebaUpdateCoordinator], UpdateEntity):
    """Represent the KEBA system package update."""

    _attr_device_class = UpdateDeviceClass.FIRMWARE
    _attr_has_entity_name = True
    _attr_name = None

    def __init__(self, coordinator: KebaUpdateCoordinator) -> None:
        """Initialize the firmware update entity."""
        super().__init__(coordinator)
        entry = coordinator.config_entry
        self._entry = entry
        self._attr_unique_id = f"{entry.entry_id}_firmware_update"
        self._attr_device_info = system_device_info(
            entry,
            self._state.api_device_serial_number,
            self._state.installed_version,
        )

    @property
    def _state(self) -> KebaUpdateState:
        """Return the coordinator state."""
        state = self.coordinator.data or KebaUpdateState()
        LOGGER.debug(
            "KEBA system update state requested: installed=%s latest=%s status=%s",
            state.installed_version,
            state.latest_version,
            state.status,
        )
        return state

    @property
    def installed_version(self) -> str | None:
        """Return the installed package version."""
        LOGGER.debug(
            "KEBA firmware installed version requested: %s",
            self._state.installed_version,
        )
        return self._state.installed_version

    @property
    def latest_version(self) -> str | None:
        """Return the strictly recognized portal version."""
        return self._state.latest_version

    @property
    def release_summary(self) -> str | None:
        """Return a short release summary."""
        description = self._state.description
        return description[:255] if description else None

    @property
    def supported_features(self) -> UpdateEntityFeature:
        """Return features supported by the current update payload."""
        features = UpdateEntityFeature(0)
        if self._state.description:
            features |= UpdateEntityFeature.RELEASE_NOTES
        if self._state.location and self._state.latest_version:
            features |= UpdateEntityFeature.INSTALL
        if (
            self._state.status
            or self._state.update_percentage is not None
            or self._state.update_locked
        ):
            features |= UpdateEntityFeature.PROGRESS
        return features

    @property
    def in_progress(self) -> bool:
        """Return whether an update is running, also one started elsewhere."""
        return bool(self._state.update_locked) or self._state.status in (
            _ACTIVE_STATUSES
        )

    @property
    def update_percentage(self) -> int | None:
        """Return the bounded download percentage."""
        return self._state.update_percentage

    async def async_release_notes(self) -> str | None:
        """Return the full portal description as release notes."""
        return self._state.description

    async def async_update(self) -> None:
        """Request a fresh portal check when the entity is refreshed."""
        await self.coordinator.async_check_for_updates()

    async def async_install(
        self,
        version: str | None,
        backup: bool,  # noqa: FBT001
        **kwargs: Any,
    ) -> None:
        """Install the currently offered portal update and monitor it."""
        del backup, kwargs
        state = self._state
        if not state.location or not state.latest_version:
            raise HomeAssistantError(_ERR_NO_UPDATE)
        if self.in_progress:
            raise HomeAssistantError(_ERR_UPDATE_RUNNING)
        if version and version != state.latest_version:
            raise HomeAssistantError(_ERR_VERSION_UNAVAILABLE)
        await self._ensure_not_locked()

        payload = {
            key: value
            for key, value in {
                "location": state.location,
                "retries": _INSTALL_RETRIES,
                "retryInterval": _INSTALL_RETRY_INTERVAL,
            }.items()
            if value is not None
        }
        LOGGER.info(
            "Starting KEBA firmware update: installed=%s, target=%s, "
            "location=%s, payload_fields=%s; waiting for update request "
            "response while the wallbox processes the update",
            state.installed_version,
            state.latest_version,
            _safe_location(state.location),
            payload,
        )
        client = self._entry.runtime_data.client
        try:
            try:
                await client.async_request_update(payload)
            except KebaRestIntegrationApiClientCommunicationError as exc:
                if not _is_connection_loss(exc):
                    raise
                LOGGER.warning(
                    "Connection to KEBA lost while waiting for the update request "
                    "response; following the update status instead: %s",
                    exc,
                )
            else:
                LOGGER.info("KEBA firmware update request accepted")
            await self._poll_installation(state.installed_version)
        except HomeAssistantError:
            raise
        except KebaRestIntegrationApiClientError as exc:
            await self._load_diagnostic_logs()
            message = f"{_ERR_UPDATE_FAILED}: {exc}"
            LOGGER.error("%s", message)
            raise HomeAssistantError(message) from exc

    async def _ensure_not_locked(self) -> None:
        """Refuse to start while the station holds the update lock."""
        client = self._entry.runtime_data.client
        try:
            locked = await client.async_is_update_locked()
        except KebaRestIntegrationApiClientError as exc:
            message = f"{_ERR_LOCK_UNKNOWN}: {exc}"
            raise HomeAssistantError(message) from exc
        if locked:
            raise HomeAssistantError(_ERR_UPDATE_RUNNING)

    async def _poll_installation(self, previous_version: str | None = None) -> None:
        """Poll the KEBA request status until the update is confirmed or failed."""
        client = self._entry.runtime_data.client
        elapsed = 0
        error_seconds = 0
        seen_active = False
        previous_status: str | None = None
        while elapsed < _MAX_INSTALL_SECONDS:
            try:
                response = await client.async_get_update_request_status()
            except KebaRestIntegrationApiClientError as exc:
                LOGGER.warning(
                    "KEBA firmware status request failed for %s s "
                    "(tolerating %s s): %s",
                    error_seconds,
                    _STATUS_ERROR_TOLERANCE,
                    exc,
                )
                if error_seconds >= _STATUS_ERROR_TOLERANCE:
                    await self._load_diagnostic_logs()
                    raise
                await asyncio.sleep(_POLL_INTERVAL)
                elapsed += _POLL_INTERVAL
                error_seconds += _POLL_INTERVAL
                continue

            error_seconds = 0
            self._apply_status(response)
            status = (
                response.get("updateProcessStatus")
                if isinstance(response, dict)
                else None
            )
            self._log_status(status, changed=status != previous_status)
            previous_status = status
            seen_active = seen_active or status in _ACTIVE_STATUSES
            if await self._is_finished(
                status,
                seen_active=seen_active,
                elapsed=elapsed,
                previous_version=previous_version,
            ):
                return
            await asyncio.sleep(_POLL_INTERVAL)
            elapsed += _POLL_INTERVAL

        await self._load_diagnostic_logs()
        LOGGER.error("%s after %s seconds", _ERR_UPDATE_TIMEOUT, elapsed)
        raise HomeAssistantError(_ERR_UPDATE_TIMEOUT)

    async def _is_finished(
        self,
        status: str | None,
        *,
        seen_active: bool,
        elapsed: int,
        previous_version: str | None,
    ) -> bool:
        """
        Return True once the update is confirmed; raise once it has failed.

        The status endpoint keeps reporting the result of the previous update
        until a new one starts, so a terminal or idle status only counts after
        an active status was seen, after the installed version changed, or once
        the start grace period is over.
        """
        if status in _FAILED_STATUSES:
            if not seen_active and elapsed < _START_GRACE_SECONDS:
                LOGGER.debug("Ignoring %s, it may stem from a previous update", status)
                return False
            await self._load_diagnostic_logs()
            message = f"KEBA update ended with {status}"
            LOGGER.error("%s", message)
            raise HomeAssistantError(message)

        if status not in (_INSTALLED, _IDLE):
            return False

        if (status == _INSTALLED and seen_active) or await self._version_changed(
            previous_version
        ):
            await self._load_diagnostic_logs()
            await self.coordinator.async_request_refresh()
            LOGGER.info("KEBA firmware update installed successfully")
            return True

        if elapsed < _START_GRACE_SECONDS:
            LOGGER.debug(
                "KEBA reports %s without a version change yet; waiting", status
            )
            return False

        await self._load_diagnostic_logs()
        message = _ERR_UPDATE_NOT_CONFIRMED.format(status=status)
        LOGGER.error("%s", message)
        raise HomeAssistantError(message)

    async def _version_changed(self, previous_version: str | None) -> bool:
        """Return whether the installed package version differs from before."""
        if not previous_version:
            return False
        try:
            current = await self._entry.runtime_data.client.async_get_package_version()
        except KebaRestIntegrationApiClientError as exc:
            LOGGER.debug("Unable to read the KEBA package version: %s", exc)
            return False
        return bool(current) and current != previous_version

    def _log_status(self, status: str | None, *, changed: bool) -> None:
        """Log status transitions at info level and repeats at debug level."""
        LOGGER.log(
            logging.INFO if changed else logging.DEBUG,
            "KEBA firmware update status: status=%s, percentage=%s, "
            "downloaded=%s, total=%s",
            status,
            self._state.update_percentage,
            self._state.length,
            self._state.size,
        )

    def _apply_status(self, response: Any) -> None:
        """Apply a status response to the coordinator state."""
        if not isinstance(response, dict):
            return
        self.coordinator.async_set_updated_data(
            replace(
                self._state,
                status=response.get("updateProcessStatus"),
                update_percentage=bounded_percentage(
                    response.get("firmwareDownloadPercent")
                ),
                length=response.get("length"),
                size=response.get("size"),
            )
        )

    async def _load_diagnostic_logs(self) -> None:
        """Load bounded update logs without exposing them in the UI."""
        try:
            response = await self._entry.runtime_data.client.async_get_update_log(
                _LOG_COUNT
            )
        except KebaRestIntegrationApiClientError:
            LOGGER.warning("Unable to retrieve KEBA firmware diagnostic logs")
            return
        if isinstance(response, dict) and isinstance(response.get("msg"), str):
            logs = _redact_logs(response["msg"])
            self.coordinator.async_set_updated_data(replace(self._state, logs=logs))
            LOGGER.debug("KEBA firmware diagnostic logs:\n%s", logs)


def _is_connection_loss(exc: KebaRestIntegrationApiClientCommunicationError) -> bool:
    """Return True unless the station answered with an HTTP error status."""
    return not isinstance(exc.__cause__, aiohttp.ClientResponseError)


def _safe_location(location: str | None) -> str | None:
    """Return a location suitable for logs without query credentials."""
    if not location:
        return None
    return location.split("?", maxsplit=1)[0]


def _redact_logs(logs: str) -> str:
    """Redact common secret-bearing fields from KEBA diagnostic logs."""
    bounded_logs = logs[:_MAX_LOG_LENGTH]
    return re.sub(
        r"(?i)(authorization|password|token|signature|certificate)\s*[:=]\s*[^\s,;]+",
        r"\1=<redacted>",
        bounded_logs,
    )
