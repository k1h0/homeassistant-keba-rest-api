"""DataUpdateCoordinator for integration_keba_rest_api."""

from __future__ import annotations

import re
from datetime import timedelta
from typing import TYPE_CHECKING, Any

from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import (
    DataUpdateCoordinator,
    UpdateFailed,
    UpdateFailedUnreachable,
)

from .api import (
    KebaRestIntegrationApiClientAuthenticationError,
    KebaRestIntegrationApiClientCommunicationError,
    KebaRestIntegrationApiClientError,
)
from .data import KebaUpdateState

_NO_UPDATE_STATUS = 202
UPDATE_CHECK_INTERVAL = timedelta(hours=1)
# Follow a running update closely, also one started outside Home Assistant.
UPDATE_LOCKED_INTERVAL = timedelta(minutes=1)

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from .data import KebaRestIntegrationConfigEntry


# https://developers.home-assistant.io/docs/integration_fetching_data#coordinated-single-api-poll-for-data-for-all-entities
class KebaDataUpdateCoordinator(DataUpdateCoordinator):
    """Class to manage fetching data from the API."""

    config_entry: KebaRestIntegrationConfigEntry
    # System-wide PV status; kept outside `data`, which maps serial -> wallbox.
    pv_status: dict | None = None
    max_current_profile: dict | None = None
    ocpp_host_status: dict | None = None
    ocpp_config: dict | None = None
    price_per_kwh: float | None = None

    async def _async_update_data(self) -> dict:
        """Return mapping serial -> wallbox payload dict."""
        data: dict[str, dict] = {}

        self.logger.debug(
            "Trying to update values. config_entry: %s", self.config_entry
        )

        self.logger.debug("Fetching wallbox data")
        try:
            resp = await self.config_entry.runtime_data.client.async_get_all_wallboxes()
        except KebaRestIntegrationApiClientAuthenticationError as exc:
            raise ConfigEntryAuthFailed(exc) from exc
        except KebaRestIntegrationApiClientCommunicationError as exc:
            raise UpdateFailedUnreachable(exc) from exc
        except KebaRestIntegrationApiClientError as exc:
            raise UpdateFailed(exc) from exc

        wallboxes = resp.get("wallboxes", []) if isinstance(resp, dict) else []

        for wb in wallboxes:
            serial = wb.get("serialNumber")
            if not serial:
                continue
            try:
                detail = await self.config_entry.runtime_data.client.async_get_wallbox(
                    serial
                )
                data[serial] = {
                    **detail,
                    "lastSession": await self._async_get_latest_session(serial),
                }
            except KebaRestIntegrationApiClientError as exc:
                self.logger.debug("Error fetching wallbox %s: %s", serial, exc)
            except Exception:  # pylint: disable=broad-except
                # Log exception with stack trace; avoid passing exception object
                self.logger.exception(
                    "Unexpected error fetching wallbox %s",
                    serial,
                )
        self.pv_status = await self._async_get_pv_status()
        self.max_current_profile = await self._async_get_max_current_profile()
        self.ocpp_host_status = await self._async_get_ocpp_status()
        self.ocpp_config = await self._async_get_ocpp_config()
        self.price_per_kwh = await self._async_get_price()
        self.logger.debug(
            "Received updated values. data: %s, pv_status: %s, "
            "max_current_profile: %s, ocpp_status: %s, ocpp_config: %s, "
            "price_per_kwh: %s",
            data,
            self.pv_status,
            self.max_current_profile,
            self.ocpp_host_status,
            self.ocpp_config,
            self.price_per_kwh,
        )

        # Persist the refresh token if it changed (e.g. after an automatic re-login)
        new_rt = self.config_entry.runtime_data.client.get_refresh_token()
        if new_rt and new_rt != self.config_entry.data.get("refreshToken"):
            self.hass.config_entries.async_update_entry(
                self.config_entry,
                data={**self.config_entry.data, "refreshToken": new_rt},
            )

        return data

    async def _async_get_pv_status(self) -> dict | None:
        """Return the PV status, or None if the station does not provide it."""
        try:
            return await self.config_entry.runtime_data.client.async_get_pv_status()
        except KebaRestIntegrationApiClientError as exc:
            self.logger.debug("Error fetching PV status: %s", exc)
            return None

    async def _async_get_max_current_profile(self) -> dict | None:
        """Return the station max current profile, or None if there is none."""
        client = self.config_entry.runtime_data.client
        try:
            return await client.async_get_max_current_profile()
        except KebaRestIntegrationApiClientError as exc:
            self.logger.debug("Error fetching max current profile: %s", exc)
            return None

    @property
    def ocpp_status(self) -> str | None:
        """Return the OCPP backend status (ONLINE, OFFLINE, STOPPED, PENDING)."""
        host = self.ocpp_host_status
        status = host.get("status") if isinstance(host, dict) else None
        return status if isinstance(status, str) else None

    async def _async_get_ocpp_status(self) -> dict | None:
        """Return the OCPP host status, or None if it cannot be read."""
        try:
            return await self.config_entry.runtime_data.client.async_get_ocpp_status()
        except KebaRestIntegrationApiClientError as exc:
            self.logger.debug("Error fetching OCPP status: %s", exc)
            return None

    async def _async_get_ocpp_config(self) -> dict | None:
        """Return the non-secret OCPP configuration, or None on errors."""
        try:
            return await self.config_entry.runtime_data.client.async_get_ocpp_config()
        except KebaRestIntegrationApiClientError as exc:
            self.logger.debug("Error fetching OCPP config: %s", exc)
            return None

    async def _async_get_price(self) -> float | None:
        """Return the price per kWh, or None if no price is configured."""
        try:
            return await self.config_entry.runtime_data.client.async_get_price()
        except KebaRestIntegrationApiClientError as exc:
            self.logger.debug("Error fetching price: %s", exc)
            return None

    async def _async_get_latest_session(self, serial: str) -> dict | None:
        """Return the latest session; keep the previous one if the query fails."""
        try:
            return await self.config_entry.runtime_data.client.async_get_latest_session(
                serial
            )
        except KebaRestIntegrationApiClientError as exc:
            self.logger.debug("Error fetching latest session of %s: %s", serial, exc)
        previous = (self.data or {}).get(serial) or {}
        return previous.get("lastSession")


class KebaUpdateCoordinator(DataUpdateCoordinator[KebaUpdateState]):
    """Class to manage firmware update information."""

    config_entry: KebaRestIntegrationConfigEntry

    async def _async_update_data(self) -> KebaUpdateState:
        """Return system information and cached portal update information."""
        client = self.config_entry.runtime_data.client
        installed_version = await client.async_get_package_version()
        state = KebaUpdateState(
            api_version=await self._async_get_optional_info(
                "REST API version", client.async_get_api_version
            ),
            api_device_serial_number=await self._async_get_optional_info(
                "system serial number", client.async_get_device_serial_number
            ),
            installed_version=installed_version,
            api_changelog=await self._async_get_optional_info(
                "REST API changelog", client.async_get_version_changelog
            ),
        )
        await self._async_apply_running_update(state)

        try:
            portal, portal_status = await client.async_get_update_portal_with_status()
        except KebaRestIntegrationApiClientError as exc:
            self.logger.debug("No cached KEBA update information: %s", exc)
            return state

        if not isinstance(portal, dict):
            return state

        if portal_status == _NO_UPDATE_STATUS:
            state.check_date = portal.get("checkDate")
            state.latest_version = installed_version
            self.logger.debug("KEBA update portal reports no available update")
            return state

        description = portal.get("description")
        state.location = portal.get("location")
        state.retrieve_date = portal.get("retrieveDate")
        state.install_date = portal.get("installDate")
        state.check_date = portal.get("checkDate")
        state.retries = portal.get("retries")
        state.retry_interval = portal.get("retryInterval")
        state.signing_certificate = portal.get("signingCertificate")
        state.signature = portal.get("signature")
        state.description = description if isinstance(description, str) else None
        state.latest_version = (
            _extract_version(state.description, installed_version)
            or str(installed_version) + "+"
        )

        self.logger.debug(
            "KEBA update information: API=%s, package=%s, status=%s",
            state.api_version,
            state.installed_version,
            state.status,
        )
        return state

    async def _async_apply_running_update(self, state: KebaUpdateState) -> None:
        """Add lock and progress of a running update and adapt the interval."""
        client = self.config_entry.runtime_data.client
        try:
            state.update_locked = await client.async_is_update_locked()
        except KebaRestIntegrationApiClientError as exc:
            self.logger.debug("Unable to read the KEBA update lock: %s", exc)
            return

        interval = (
            UPDATE_LOCKED_INTERVAL if state.update_locked else UPDATE_CHECK_INTERVAL
        )
        if interval != self.update_interval:
            self.logger.debug(
                "KEBA update lock %s; checking updates every %s",
                "held" if state.update_locked else "released",
                interval,
            )
            self.update_interval = interval

        if not state.update_locked:
            return
        try:
            response = await client.async_get_update_request_status()
        except KebaRestIntegrationApiClientError as exc:
            self.logger.debug("Unable to read the running KEBA update: %s", exc)
            return
        if isinstance(response, dict):
            state.status = response.get("updateProcessStatus")
            state.update_percentage = bounded_percentage(
                response.get("firmwareDownloadPercent")
            )
            state.length = response.get("length")
            state.size = response.get("size")

    async def _async_get_optional_info(
        self,
        endpoint: str,
        getter: Callable[[], Awaitable[str | None]],
    ) -> str | None:
        """Fetch optional system information without failing other entities."""
        try:
            return await getter()
        except KebaRestIntegrationApiClientError as exc:
            self.logger.warning("Unable to retrieve KEBA %s: %s", endpoint, exc)
            return None

    async def async_check_for_updates(self) -> None:
        """Request a fresh portal check and refresh the cached update state."""
        await self.config_entry.runtime_data.client.async_check_update_portal()
        await self.async_request_refresh()


_VERSION_PATTERN = re.compile(
    r"(?<![A-Za-z0-9])v?(\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.-]+)?)(?![A-Za-z0-9])"
)
_TARGET_VERSION_PATTERN = re.compile(
    r"(?:nach\s+der\s+installation.*?softwareversion|"
    r"(?:aktualisiert|aktualisierung|update).*?auf)\s+v?"
    r"(\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.-]+)?)",
    re.IGNORECASE | re.DOTALL,
)


def _extract_version(
    description: str | None, installed_version: str | None = None
) -> str | None:
    """Extract the target version from a strictly delimited description."""
    if not description:
        return None

    target_matches = _TARGET_VERSION_PATTERN.findall(description)
    candidates = target_matches or _VERSION_PATTERN.findall(description)
    if not candidates:
        return None

    if installed_version:
        installed_key = _version_key(installed_version)
        newer = [
            version for version in candidates if _version_key(version) > installed_key
        ]
        if newer:
            return max(newer, key=_version_key)

    return candidates[-1]


def bounded_percentage(value: Any) -> int | None:
    """Return a download percentage clamped to 0..100, or None if invalid."""
    if isinstance(value, int) and not isinstance(value, bool):
        return max(0, min(value, 100))
    return None


def _version_key(version: str) -> tuple[int, int, int]:
    """Return the numeric part used to compare firmware versions."""
    major, minor, patch = version.lstrip("v").split(".", maxsplit=2)
    patch_match = re.match(r"\d+", patch)
    return int(major), int(minor), int(patch_match.group()) if patch_match else 0
