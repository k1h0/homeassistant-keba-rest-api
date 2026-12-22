"""
Custom integration to integrate integration_keba_rest_api with Home Assistant.

For more details about this integration, please refer to
https://github.com/k1h0/integration_keba_rest_api
"""

from __future__ import annotations

from datetime import timedelta
from typing import TYPE_CHECKING, NoReturn

from homeassistant.const import CONF_PASSWORD, CONF_URL, CONF_USERNAME, Platform
from homeassistant.exceptions import (
    ConfigEntryAuthFailed,
    ConfigEntryError,
    ConfigEntryNotReady,
)
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.loader import async_get_loaded_integration

from .api import (
    KebaRestIntegrationApiClient,
    KebaRestIntegrationApiClientAuthenticationError,
    KebaRestIntegrationApiClientCommunicationError,
    KebaRestIntegrationApiClientError,
)
from .const import DOMAIN, LOGGER
from .coordinator import (
    UPDATE_CHECK_INTERVAL,
    KebaDataUpdateCoordinator,
    KebaUpdateCoordinator,
)
from .data import KebaRestIntegrationData
from .services import (
    async_register_wallbox_services,
)

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

    from .data import KebaRestIntegrationConfigEntry

PLATFORMS: list[Platform] = [
    Platform.SENSOR,
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.NUMBER,
    Platform.SWITCH,
    Platform.UPDATE,
]

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


def _raise_setup_error(exc: KebaRestIntegrationApiClientError) -> NoReturn:
    """Map API errors to the appropriate config entry setup exception."""
    if isinstance(exc, KebaRestIntegrationApiClientAuthenticationError):
        raise ConfigEntryAuthFailed(exc) from exc
    if isinstance(exc, KebaRestIntegrationApiClientCommunicationError):
        raise ConfigEntryNotReady(exc) from exc
    raise ConfigEntryError(exc) from exc


async def _async_login_for_setup(
    hass: HomeAssistant,
    entry: KebaRestIntegrationConfigEntry,
    client: KebaRestIntegrationApiClient,
) -> dict:
    """Login during setup and persist a returned refresh token."""
    try:
        tokens = await client.async_login_jwt(
            username=entry.data[CONF_USERNAME],
            password=entry.data[CONF_PASSWORD],
        )
    except KebaRestIntegrationApiClientError as exc:
        _raise_setup_error(exc)

    if tokens.get("refreshToken"):
        hass.config_entries.async_update_entry(
            entry,
            data={**entry.data, "refreshToken": tokens["refreshToken"]},
        )
    return tokens


async def async_setup(hass: HomeAssistant, _config: dict) -> bool:
    """Set up integration domain and register services once."""
    async_register_wallbox_services(hass)
    return True


# https://developers.home-assistant.io/docs/config_entries_index/#setting-up-an-entry
async def async_setup_entry(
    hass: HomeAssistant,
    entry: KebaRestIntegrationConfigEntry,
) -> bool:
    """Set up this integration using UI."""
    coordinator = KebaDataUpdateCoordinator(
        hass=hass,
        logger=LOGGER,
        name=DOMAIN,
        config_entry=entry,
        update_interval=timedelta(seconds=60),
        always_update=True,
    )
    update_coordinator = KebaUpdateCoordinator(
        hass=hass,
        logger=LOGGER,
        name=f"{DOMAIN}_updates",
        config_entry=entry,
        update_interval=UPDATE_CHECK_INTERVAL,
        always_update=False,
    )
    entry.runtime_data = KebaRestIntegrationData(
        client=KebaRestIntegrationApiClient(
            url=entry.data[CONF_URL],
            username=entry.data[CONF_USERNAME],
            password=entry.data[CONF_PASSWORD],
            session=async_get_clientsession(hass),
        ),
        integration=async_get_loaded_integration(hass, entry.domain),
        coordinator=coordinator,
        update_coordinator=update_coordinator,
        options_at_setup=dict(entry.options),
    )

    # If we previously persisted a refresh token, use it and attempt to refresh
    rt = entry.data.get("refreshToken")
    if rt:
        entry.runtime_data.client.set_refresh_token(rt)
        try:
            await entry.runtime_data.client.async_refresh_jwt()
        except KebaRestIntegrationApiClientAuthenticationError:
            # Refresh token is expired; fall back to re-login with stored credentials
            LOGGER.debug(
                "Refresh token expired at startup; re-logging in with stored "
                "credentials"
            )
            await _async_login_for_setup(hass, entry, entry.runtime_data.client)
        except KebaRestIntegrationApiClientCommunicationError as exc:
            raise ConfigEntryNotReady(exc) from exc
        except KebaRestIntegrationApiClientError as exc:
            _raise_setup_error(exc)
    else:
        # No persisted refresh token; perform a fresh login and
        # persist the refresh token
        await _async_login_for_setup(hass, entry, entry.runtime_data.client)

    # https://developers.home-assistant.io/docs/integration_fetching_data#coordinated-single-api-poll-for-data-for-all-entities
    await coordinator.async_config_entry_first_refresh()
    await update_coordinator.async_refresh()
    try:
        await update_coordinator.async_check_for_updates()
    except KebaRestIntegrationApiClientError as exc:
        LOGGER.debug("Unable to check the KEBA update portal: %s", exc)

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(async_reload_entry))

    return True


async def async_unload_entry(
    hass: HomeAssistant,
    entry: KebaRestIntegrationConfigEntry,
) -> bool:
    """Handle removal of an entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_reload_entry(
    hass: HomeAssistant,
    entry: KebaRestIntegrationConfigEntry,
) -> None:
    """Reload config entry only when options that affect runtime behavior changed."""
    if entry.runtime_data.options_at_setup == dict(entry.options):
        return
    await hass.config_entries.async_reload(entry.entry_id)
