"""Adds config flow for Keba."""

from __future__ import annotations

from typing import Any

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.const import (
    CONF_HOST,
    CONF_PASSWORD,
    CONF_PORT,
    CONF_PROTOCOL,
    CONF_URL,
    CONF_USERNAME,
)
from homeassistant.data_entry_flow import section
from homeassistant.helpers import selector
from homeassistant.helpers.aiohttp_client import async_create_clientsession
from homeassistant.util.network import is_host_valid, is_ipv6_address
from yarl import URL

from .api import (
    KebaRestIntegrationApiClient,
    KebaRestIntegrationApiClientAuthenticationError,
    KebaRestIntegrationApiClientCommunicationError,
    KebaRestIntegrationApiClientError,
)  # type: ignore[arg-type]
from .const import (
    CONF_EXPERT_SETTINGS,
    DEFAULT_PORT,
    DEFAULT_PROTOCOL,
    DOMAIN,
    LOGGER,
)

PROTOCOLS = ["https", "http"]
EXAMPLE_URL = f"{DEFAULT_PROTOCOL}://192.168.1.50:{DEFAULT_PORT}"


def _build_url(address: str, default_protocol: str, default_port: int) -> str:
    """
    Build the base URL, preferring the protocol and port given in the address.

    Raises ValueError if the address is not a plain host with an optional
    protocol and port.
    """
    address = address.strip()
    if is_ipv6_address(address):
        address = f"[{address}]"
    if "://" not in address:
        address = f"{default_protocol}://{address}"

    url = URL(address)
    host = url.raw_host or ""
    if (
        url.scheme not in PROTOCOLS
        # Underscores are not valid in hostnames, but some local names use them
        or not is_host_valid(host.replace("_", "x"))
        or url.explicit_port == 0
        or url.raw_user is not None
        or url.raw_path not in ("", "/")
        or url.raw_query_string
        or url.raw_fragment
    ):
        msg = "Invalid wallbox address"
        raise ValueError(msg)
    port = url.explicit_port or default_port
    return f"{url.scheme}://{url.host_subcomponent}:{port}"


def _is_same_address(first: str, second: str) -> bool:
    """Return whether two URLs address the same protocol, host, and port."""
    url, other = URL(first), URL(second)
    return (url.scheme, url.host, url.port) == (other.scheme, other.host, other.port)


class KebaFlowHandler(config_entries.ConfigFlow, domain=DOMAIN):
    """Config flow for Keba."""

    VERSION = 1

    async def async_step_user(
        self,
        user_input: dict | None = None,
    ) -> config_entries.ConfigFlowResult:
        """Handle a flow initialized by the user."""
        errors: dict[str, str] = {}
        placeholders = {"example_url": EXAMPLE_URL}
        if user_input is not None:
            expert_settings = user_input[CONF_EXPERT_SETTINGS]
            try:
                url = _build_url(
                    user_input[CONF_HOST],
                    expert_settings[CONF_PROTOCOL],
                    int(expert_settings[CONF_PORT]),
                )
            except ValueError:
                errors[CONF_HOST] = "invalid_host"
            else:
                placeholders["url"] = url
                result = await self._async_try_create_entry(
                    url, user_input[CONF_USERNAME], user_input[CONF_PASSWORD], errors
                )
                if result is not None:
                    return result

        return self.async_show_form(
            step_id="user",
            data_schema=self._user_schema(user_input or {}),  # type: ignore[arg-type]
            errors=errors,
            description_placeholders=placeholders,
        )

    async def _async_try_create_entry(
        self, url: str, username: str, password: str, errors: dict[str, str]
    ) -> config_entries.ConfigFlowResult | None:
        """Create the entry, or fill errors and return None if that is impossible."""
        try:
            (
                tokens,
                api_device_serial,
                wallbox_serials,
            ) = await self._test_credentials(
                url=url,
                username=username,
                password=password,
                identify_api_device=True,
            )
        except KebaRestIntegrationApiClientAuthenticationError as exception:
            LOGGER.warning(exception)
            errors["base"] = "auth"
            return None
        except KebaRestIntegrationApiClientCommunicationError as exception:
            LOGGER.error(exception)
            errors["base"] = "connection"
            return None
        except KebaRestIntegrationApiClientError as exception:
            LOGGER.exception(exception)
            errors["base"] = "unknown"
            return None
        if api_device_serial is None:
            errors["base"] = "no_serial_number"
            return None

        # Entries from older versions have a URL- or wallbox-based unique ID
        legacy_unique_ids = {f"wallbox_{serial}" for serial in wallbox_serials}
        if any(
            entry.unique_id in legacy_unique_ids
            or _is_same_address(entry.data.get(CONF_URL, ""), url)
            for entry in self._async_current_entries()
        ):
            return self.async_abort(reason="already_configured")

        await self.async_set_unique_id(unique_id=f"api_device_{api_device_serial}")
        self._abort_if_unique_id_configured()

        return self.async_create_entry(
            title=url,
            data={
                CONF_URL: url,
                CONF_USERNAME: username,
                CONF_PASSWORD: password,
                "refreshToken": tokens.get("refreshToken"),
            },
        )

    @staticmethod
    def _user_schema(user_input: dict[str, Any]) -> vol.Schema:
        """Return the setup form, prefilled with the previous input."""
        expert_settings = user_input.get(CONF_EXPERT_SETTINGS, {})
        return vol.Schema(
            {
                vol.Required(
                    CONF_HOST, default=user_input.get(CONF_HOST, vol.UNDEFINED)
                ): selector.TextSelector(
                    selector.TextSelectorConfig(
                        type=selector.TextSelectorType.TEXT,
                    ),
                ),
                vol.Required(
                    CONF_USERNAME,
                    default=user_input.get(CONF_USERNAME, "admin"),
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
                vol.Required(CONF_EXPERT_SETTINGS): section(
                    vol.Schema(  # type: ignore[arg-type]
                        {
                            vol.Required(
                                CONF_PROTOCOL,
                                default=expert_settings.get(
                                    CONF_PROTOCOL, DEFAULT_PROTOCOL
                                ),
                            ): selector.SelectSelector(
                                selector.SelectSelectorConfig(
                                    options=PROTOCOLS,
                                    mode=selector.SelectSelectorMode.DROPDOWN,
                                )
                            ),
                            vol.Required(
                                CONF_PORT,
                                default=expert_settings.get(CONF_PORT, DEFAULT_PORT),
                            ): selector.NumberSelector(
                                selector.NumberSelectorConfig(
                                    min=1,
                                    max=65535,
                                    mode=selector.NumberSelectorMode.BOX,
                                )
                            ),
                        }
                    ),
                    {"collapsed": True},
                ),
            },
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
            description_placeholders={"url": self._reauth_entry[CONF_URL]},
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
