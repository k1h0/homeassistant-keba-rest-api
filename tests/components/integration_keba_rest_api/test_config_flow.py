"""Tests for the KEBA config flow."""

import json
from pathlib import Path
from unittest.mock import patch

import pytest
from homeassistant import config_entries
from homeassistant.const import CONF_PASSWORD, CONF_URL, CONF_USERNAME
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant.common import MockConfigEntry

from custom_components.integration_keba_rest_api.api import (
    KebaRestIntegrationApiClientAuthenticationError,
    KebaRestIntegrationApiClientCommunicationError,
    KebaRestIntegrationApiClientError,
)
from custom_components.integration_keba_rest_api.const import DOMAIN

WALLBOX_LIST = {
    "wallboxes": [{"serialNumber": "654321"}, {"serialNumber": "123456"}]
}
API_DEVICE_SERIAL = "19326885"


def test_config_flow_strings_cover_all_fields() -> None:
    """Test that config and options fields have labels and descriptions."""
    strings_path = (
        Path(__file__).parents[3]
        / "custom_components"
        / "integration_keba_rest_api"
        / "strings.json"
    )
    strings = json.loads(strings_path.read_text(encoding="utf-8"))

    user_step = strings["config"]["step"]["user"]
    assert set(user_step["data"]) == set(user_step["data_description"])
    assert set(user_step["data"]) == {"url", "username", "password"}

    reauth_step = strings["config"]["step"]["reauth_confirm"]
    assert set(reauth_step["data"]) == set(reauth_step["data_description"])
    assert set(reauth_step["data"]) == {"password"}

    options_step = strings["options"]["step"]["init"]
    assert set(options_step["data"]) == set(options_step["data_description"])
    assert set(options_step["data"]) == {"confirm_timeout"}
    assert "no_serial_number" in strings["config"]["error"]
    for language in ("en", "de"):
        translation_path = (
            Path(__file__).parents[3]
            / "custom_components"
            / "integration_keba_rest_api"
            / "translations"
            / f"{language}.json"
        )
        translations = json.loads(translation_path.read_text(encoding="utf-8"))
        assert "no_serial_number" in translations["config"]["error"]


async def test_user_flow(hass: HomeAssistant) -> None:
    """Test creating an entry from the user flow."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"

    with (
        patch(
            "custom_components.integration_keba_rest_api.config_flow."
            "KebaRestIntegrationApiClient.async_login_jwt",
            return_value={"accessToken": "access", "refreshToken": "refresh"},
        ),
        patch(
            "custom_components.integration_keba_rest_api.config_flow."
            "KebaRestIntegrationApiClient.async_get_device_serial_number",
            return_value=API_DEVICE_SERIAL,
        ),
        patch(
            "custom_components.integration_keba_rest_api.config_flow."
            "KebaRestIntegrationApiClient.async_get_all_wallboxes",
            return_value=WALLBOX_LIST,
        ),
    ):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                CONF_URL: "https://wallbox.example",
                CONF_USERNAME: "admin",
                CONF_PASSWORD: "secret",
            },
        )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "https://wallbox.example"
    assert result["result"].unique_id == "api_device_19326885"
    assert result["data"]["refreshToken"] == "refresh"


@pytest.mark.parametrize(
    ("exception", "error"),
    [
        (KebaRestIntegrationApiClientAuthenticationError("bad"), "auth"),
        (KebaRestIntegrationApiClientCommunicationError("down"), "connection"),
        (KebaRestIntegrationApiClientError("unknown"), "unknown"),
    ],
)
async def test_user_flow_errors_and_recovery(
    hass: HomeAssistant, exception: Exception, error: str
) -> None:
    """Test config flow errors and recovery."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    user_input = {
        CONF_URL: "https://wallbox.example",
        CONF_USERNAME: "admin",
        CONF_PASSWORD: "secret",
    }

    with patch(
        "custom_components.integration_keba_rest_api.config_flow."
        "KebaRestIntegrationApiClient.async_login_jwt",
        side_effect=exception,
    ):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], user_input
        )

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": error}

    with (
        patch(
            "custom_components.integration_keba_rest_api.config_flow."
            "KebaRestIntegrationApiClient.async_login_jwt",
            return_value={"accessToken": "access", "refreshToken": "refresh"},
        ),
        patch(
            "custom_components.integration_keba_rest_api.config_flow."
            "KebaRestIntegrationApiClient.async_get_device_serial_number",
            return_value=API_DEVICE_SERIAL,
        ),
        patch(
            "custom_components.integration_keba_rest_api.config_flow."
            "KebaRestIntegrationApiClient.async_get_all_wallboxes",
            return_value=WALLBOX_LIST,
        ),
    ):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], user_input
        )
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_duplicate_entry(hass: HomeAssistant) -> None:
    """Test duplicate wallbox entries are aborted if the URL has changed."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id="api_device_19326885",
        data={
            CONF_URL: "https://wallbox.example",
            CONF_USERNAME: "admin",
            CONF_PASSWORD: "secret",
        },
    )
    entry.add_to_hass(hass)

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    with (
        patch(
            "custom_components.integration_keba_rest_api.config_flow."
            "KebaRestIntegrationApiClient.async_login_jwt",
            return_value={"accessToken": "access", "refreshToken": "refresh"},
        ),
        patch(
            "custom_components.integration_keba_rest_api.config_flow."
            "KebaRestIntegrationApiClient.async_get_device_serial_number",
            return_value=API_DEVICE_SERIAL,
        ),
        patch(
            "custom_components.integration_keba_rest_api.config_flow."
            "KebaRestIntegrationApiClient.async_get_all_wallboxes",
            return_value=WALLBOX_LIST,
        ),
    ):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                CONF_URL: "https://new-wallbox.example",
                CONF_USERNAME: "admin",
                CONF_PASSWORD: "secret",
            },
        )

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_duplicate_legacy_url_entry(hass: HomeAssistant) -> None:
    """Test entries with the previous URL-based unique ID remain protected."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id="https-wallbox-example",
        data={
            CONF_URL: "https://wallbox.example",
            CONF_USERNAME: "admin",
            CONF_PASSWORD: "secret",
        },
    )
    entry.add_to_hass(hass)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )

    with (
        patch(
            "custom_components.integration_keba_rest_api.config_flow."
            "KebaRestIntegrationApiClient.async_login_jwt",
            return_value={"accessToken": "access", "refreshToken": "refresh"},
        ),
        patch(
            "custom_components.integration_keba_rest_api.config_flow."
            "KebaRestIntegrationApiClient.async_get_device_serial_number",
            return_value=API_DEVICE_SERIAL,
        ),
        patch(
            "custom_components.integration_keba_rest_api.config_flow."
            "KebaRestIntegrationApiClient.async_get_all_wallboxes",
            return_value=WALLBOX_LIST,
        ),
    ):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                CONF_URL: "https://wallbox.example",
                CONF_USERNAME: "admin",
                CONF_PASSWORD: "secret",
            },
        )

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_duplicate_legacy_wallbox_serial_entry(hass: HomeAssistant) -> None:
    """Test previous wallbox-serial config IDs remain protected."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id="wallbox_123456",
        data={
            CONF_URL: "https://old-wallbox.example",
            CONF_USERNAME: "admin",
            CONF_PASSWORD: "secret",
        },
    )
    entry.add_to_hass(hass)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )

    with (
        patch(
            "custom_components.integration_keba_rest_api.config_flow."
            "KebaRestIntegrationApiClient.async_login_jwt",
            return_value={"accessToken": "access", "refreshToken": "refresh"},
        ),
        patch(
            "custom_components.integration_keba_rest_api.config_flow."
            "KebaRestIntegrationApiClient.async_get_device_serial_number",
            return_value=API_DEVICE_SERIAL,
        ),
        patch(
            "custom_components.integration_keba_rest_api.config_flow."
            "KebaRestIntegrationApiClient.async_get_all_wallboxes",
            return_value=WALLBOX_LIST,
        ),
    ):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                CONF_URL: "https://new-wallbox.example",
                CONF_USERNAME: "admin",
                CONF_PASSWORD: "secret",
            },
        )

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_user_flow_requires_api_device_serial(hass: HomeAssistant) -> None:
    """Test the flow does not create an entry without the API device serial."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )

    with (
        patch(
            "custom_components.integration_keba_rest_api.config_flow."
            "KebaRestIntegrationApiClient.async_login_jwt",
            return_value={"accessToken": "access", "refreshToken": "refresh"},
        ),
        patch(
            "custom_components.integration_keba_rest_api.config_flow."
            "KebaRestIntegrationApiClient.async_get_device_serial_number",
            return_value=None,
        ),
    ):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                CONF_URL: "https://wallbox.example",
                CONF_USERNAME: "admin",
                CONF_PASSWORD: "secret",
            },
        )

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "no_serial_number"}


async def test_reauth_flow(hass: HomeAssistant) -> None:
    """Test reauthentication updates the existing entry."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id="api_device_19326885",
        data={
            CONF_URL: "https://wallbox.example",
            CONF_USERNAME: "admin",
            CONF_PASSWORD: "old",
        },
    )
    entry.add_to_hass(hass)

    result = await entry.start_reauth_flow(hass)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "reauth_confirm"

    with patch(
        "custom_components.integration_keba_rest_api.config_flow."
        "KebaRestIntegrationApiClient.async_login_jwt",
        return_value={"accessToken": "access", "refreshToken": "new-refresh"},
    ):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_PASSWORD: "new"}
        )

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    assert entry.data[CONF_PASSWORD] == "new"
    assert entry.data["refreshToken"] == "new-refresh"


async def test_reauth_flow_errors_and_recovery(hass: HomeAssistant) -> None:
    """Test reauth error branches and recovery."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id="api_device_19326885",
        data={
            CONF_URL: "https://wallbox.example",
            CONF_USERNAME: "admin",
            CONF_PASSWORD: "old",
        },
    )
    entry.add_to_hass(hass)
    result = await entry.start_reauth_flow(hass)

    for exception, error in (
        (KebaRestIntegrationApiClientAuthenticationError("bad"), "auth"),
        (KebaRestIntegrationApiClientCommunicationError("down"), "connection"),
        (KebaRestIntegrationApiClientError("unknown"), "unknown"),
    ):
        with patch(
            "custom_components.integration_keba_rest_api.config_flow."
            "KebaRestIntegrationApiClient.async_login_jwt",
            side_effect=exception,
        ):
            result = await hass.config_entries.flow.async_configure(
                result["flow_id"], {CONF_PASSWORD: "bad"}
            )
        assert result["errors"] == {"base": error}

    with patch(
        "custom_components.integration_keba_rest_api.config_flow."
        "KebaRestIntegrationApiClient.async_login_jwt",
        return_value={"accessToken": "access", "refreshToken": "refresh"},
    ):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_PASSWORD: "good"}
        )
    assert result["reason"] == "reauth_successful"


async def test_options_flow(hass: HomeAssistant) -> None:
    """Test options flow creation and defaults."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            CONF_URL: "https://wallbox.example",
            CONF_USERNAME: "admin",
            CONF_PASSWORD: "secret",
        },
        options={"coordinator_poll_interval": 30, "confirm_timeout": 45},
    )
    entry.add_to_hass(hass)

    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    assert {key.schema for key in result["data_schema"].schema} == {"confirm_timeout"}

    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {"confirm_timeout": 30},
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options == {"confirm_timeout": 30}
