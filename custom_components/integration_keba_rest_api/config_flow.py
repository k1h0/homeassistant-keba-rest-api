"""Adds config flow for Keba."""

from __future__ import annotations

from typing import Any

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.const import CONF_PASSWORD, CONF_URL, CONF_USERNAME
from homeassistant.helpers import selector
from homeassistant.helpers.aiohttp_client import async_create_clientsession
from slugify import slugify

from .api import (
    KebaRestIntegrationApiClient,
    KebaRestIntegrationApiClientAuthenticationError,
    KebaRestIntegrationApiClientCommunicationError,
    KebaRestIntegrationApiClientError,
)  # type: ignore[arg-type]
from .const import DOMAIN, LOGGER


class KebaFlowHandler(config_entries.ConfigFlow, domain=DOMAIN):
    """Config flow for Keba."""

    VERSION = 1

    async def async_step_user(
        self,
        user_input: dict | None = None,
    ) -> config_entries.ConfigFlowResult:
        """Handle a flow initialized by the user."""
        _errors = {}
        if user_input is not None:
            try:
                (
                    tokens,
                    api_device_serial,
                    wallbox_serials,
                ) = await self._test_credentials(
                    url=user_input[CONF_URL],
                    username=user_input[CONF_USERNAME],
                    password=user_input[CONF_PASSWORD],
                    identify_api_device=True,
                )
            except KebaRestIntegrationApiClientAuthenticationError as exception:
                LOGGER.warning(exception)
                _errors["base"] = "auth"
            except KebaRestIntegrationApiClientCommunicationError as exception:
                LOGGER.error(exception)
                _errors["base"] = "connection"
            except KebaRestIntegrationApiClientError as exception:
                LOGGER.exception(exception)
                _errors["base"] = "unknown"
            else:
                if api_device_serial is None:
                    _errors["base"] = "no_serial_number"
                else:
                    self._async_abort_entries_match({CONF_URL: user_input[CONF_URL]})
                    legacy_unique_ids = {slugify(user_input[CONF_URL])} | {
                        f"wallbox_{serial}" for serial in wallbox_serials
                    }
                    if any(
                        entry.unique_id in legacy_unique_ids
                        for entry in self._async_current_entries()
                    ):
                        return self.async_abort(reason="already_configured")

                    await self.async_set_unique_id(
                        unique_id=f"api_device_{api_device_serial}"
                    )
                    self._abort_if_unique_id_configured()

                    entry_data = {
                        CONF_URL: user_input[CONF_URL],
                        CONF_USERNAME: user_input[CONF_USERNAME],
                        CONF_PASSWORD: user_input[CONF_PASSWORD],
                        "refreshToken": tokens.get("refreshToken"),
                    }

                    return self.async_create_entry(
                        title=user_input[CONF_URL],
                        data=entry_data,
                    )

        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(  # type: ignore[arg-type]
                {
                    vol.Required(
                        CONF_URL,
                        default=(user_input or {}).get(
                            CONF_URL, "https://[URL or IP address of wallbox]:8443"
                        ),
                    ): selector.TextSelector(
                        selector.TextSelectorConfig(
                            type=selector.TextSelectorType.TEXT,
                        ),
                    ),
                    vol.Required(
                        CONF_USERNAME,
                        default=(user_input or {}).get(CONF_USERNAME, "admin"),
                    ): selector.TextSelector(
                        selector.TextSelectorConfig(
                            type=selector.TextSelectorType.TEXT,
                        ),
                    ),
                    vol.Required(CONF_PASSWORD): selector.TextSelector(
                        selector.TextSelectorConfig(
                            type=selector.TextSelectorType.PASSWORD,
                        ),
                    ),
                },
            ),
            errors=_errors,
        )

    async def async_step_reauth(self, data: dict) -> config_entries.ConfigFlowResult:
        """Handle re-authentication."""
        # Store the data for use in the confirm step
        self._reauth_entry = data
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self,
        user_input: dict | None = None,
    ) -> config_entries.ConfigFlowResult:
        """Confirm re-authentication with credentials provided by the user."""
        errors = {}
        if user_input is not None:
            try:
                (
                    tokens,
                    _api_device_serial,
                    _wallbox_serials,
                ) = await self._test_credentials(
                    url=self._reauth_entry[CONF_URL],
                    username=self._reauth_entry[CONF_USERNAME],
                    password=user_input[CONF_PASSWORD],
                )
            except KebaRestIntegrationApiClientAuthenticationError as exception:
                LOGGER.warning(exception)
                errors["base"] = "auth"
            except KebaRestIntegrationApiClientCommunicationError as exception:
                LOGGER.error(exception)
                errors["base"] = "connection"
            except KebaRestIntegrationApiClientError as exception:
                LOGGER.exception(exception)
                errors["base"] = "unknown"
            else:
                # Update the existing config entry with the new password
                # and refresh token
                for entry in self._async_current_entries():
                    if entry.data.get(CONF_URL) == self._reauth_entry[CONF_URL]:
                        new_data = {
                            **entry.data,
                            CONF_PASSWORD: user_input[CONF_PASSWORD],
                            "refreshToken": tokens.get("refreshToken"),
                        }
                        self.hass.config_entries.async_update_entry(
                            entry, data=new_data
                        )
                        return self.async_abort(reason="reauth_successful")

        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema(  # type: ignore[arg-type]
                {
                    vol.Required(CONF_PASSWORD): selector.TextSelector(
                        selector.TextSelectorConfig(
                            type=selector.TextSelectorType.PASSWORD,
                        ),
                    ),
                }
            ),
            errors=errors,
        )

    async def _test_credentials(
        self,
        url: str,
        username: str,
        password: str,
        *,
        identify_api_device: bool = False,
    ) -> tuple[dict[str, Any], str | None, set[str]]:
        """Validate credentials and optionally return the API device identity."""
        client = KebaRestIntegrationApiClient(
            url=url,
            username=username,
            password=password,
            session=async_create_clientsession(self.hass),
        )
        tokens = await client.async_login_jwt(username=username, password=password)
        if not identify_api_device:
            return tokens, None, set()

        api_device_serial = await client.async_get_device_serial_number()
        if api_device_serial is None:
            return tokens, None, set()

        response = await client.async_get_all_wallboxes()
        wallboxes = response.get("wallboxes") if isinstance(response, dict) else None
        if not isinstance(wallboxes, list):
            return tokens, api_device_serial, set()

        serials = {
            serial.strip()
            for wallbox in wallboxes
            if isinstance(wallbox, dict)
            and isinstance((serial := wallbox.get("serialNumber")), str)
            and serial.strip()
        }
        return tokens, api_device_serial, serials

    @staticmethod
    def async_get_options_flow(
        config_entry: config_entries.ConfigEntry,
    ) -> config_entries.OptionsFlow:
        """Return options flow handler for this integration."""
        del config_entry
        return OptionsFlowHandler()


class OptionsFlowHandler(config_entries.OptionsFlow):
    """Handle options for the integration."""

    async def async_step_init(
        self, user_input: dict | None = None
    ) -> config_entries.ConfigFlowResult:
        """Manage the options."""
        if user_input is not None:
            return self.async_create_entry(title="", data=user_input)

        current = dict(self.config_entry.options or {})
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(  # type: ignore[arg-type]
                {
                    vol.Optional(
                        "confirm_timeout",
                        default=current.get("confirm_timeout", 60),
                    ): selector.NumberSelector(
                        selector.NumberSelectorConfig(
                            min=5,
                            max=600,
                            mode=selector.NumberSelectorMode.BOX,
                        )
                    ),
                }
            ),
        )
