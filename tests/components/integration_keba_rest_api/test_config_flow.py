"""Tests for the KEBA config flow."""

import json
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
from homeassistant import config_entries
from homeassistant.const import (
    CONF_HOST,
    CONF_PASSWORD,
    CONF_PORT,
    CONF_PROTOCOL,
    CONF_URL,
    CONF_USERNAME,
)
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType, InvalidData
from pytest_homeassistant.common import MockConfigEntry

from custom_components.integration_keba_rest_api.api import (
    KebaRestIntegrationApiClientAuthenticationError,
    KebaRestIntegrationApiClientCommunicationError,
    KebaRestIntegrationApiClientError,
)
from custom_components.integration_keba_rest_api.const import DOMAIN

WALLBOX_LIST = {"wallboxes": [{"serialNumber": "654321"}, {"serialNumber": "123456"}]}
API_DEVICE_SERIAL = "19326885"
SECTION = "expert_settings"
CLIENT = (
    "custom_components.integration_keba_rest_api.config_flow."
    "KebaRestIntegrationApiClient"
)


def _user_input(host: str, protocol: str = "https", port: int = 8443) -> dict[str, Any]:
    """Return the data submitted by the setup form."""
    return {
        CONF_HOST: host,
        CONF_USERNAME: "admin",
        CONF_PASSWORD: "secret",
        SECTION: {CONF_PROTOCOL: protocol, CONF_PORT: port},
    }


@contextmanager
def _working_wallbox() -> Iterator[None]:
    """Mock a wallbox API that accepts the connection."""
    with (
        patch(
            f"{CLIENT}.async_login_jwt",
            return_value={"accessToken": "access", "refreshToken": "refresh"},
        ),
        patch(
            f"{CLIENT}.async_get_device_serial_number",
            return_value=API_DEVICE_SERIAL,
        ),
        patch(f"{CLIENT}.async_get_all_wallboxes", return_value=WALLBOX_LIST),
        patch(
            "custom_components.integration_keba_rest_api.async_setup_entry",
            return_value=True,
        ),
    ):
        yield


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
    assert set(user_step["data"]) == {"host", "username", "password"}
    expert_section = user_step["sections"][SECTION]
    assert set(expert_section["data"]) == {"protocol", "port"}
    assert set(expert_section["data"]) == set(expert_section["data_description"])

    reauth_step = strings["config"]["step"]["reauth_confirm"]
    assert set(reauth_step["data"]) == set(reauth_step["data_description"])
    assert set(reauth_step["data"]) == {"password"}

    options_step = strings["options"]["step"]["init"]
    assert set(options_step["data"]) == set(options_step["data_description"])
    assert set(options_step["data"]) == {"confirm_timeout"}
    for language in ("en", "de"):
        translation_path = (
            Path(__file__).parents[3]
            / "custom_components"
            / "integration_keba_rest_api"
            / "translations"
            / f"{language}.json"
        )
        translations = json.loads(translation_path.read_text(encoding="utf-8"))
        assert set(translations["config"]["error"]) == set(strings["config"]["error"])
        translated_step = translations["config"]["step"]["user"]
        assert set(translated_step["data"]) == set(user_step["data"])
        assert set(translated_step["data_description"]) == set(user_step["data"])
        translated_section = translated_step["sections"][SECTION]
        assert set(translated_section) == set(expert_section)
        assert set(translated_section["data"]) == set(expert_section["data"])
        assert set(translated_section["data_description"]) == set(
            expert_section["data"]
        )
        assert "{url}" in translations["config"]["error"]["connection"]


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
            _user_input("https://wallbox.example:443"),
        )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "https://wallbox.example:443"
    assert result["result"].unique_id == "api_device_19326885"
    assert result["data"]["refreshToken"] == "refresh"


@pytest.mark.parametrize(
    ("host", "protocol", "port", "expected_url"),
    [
        ("192.168.1.50", "https", 8443, "https://192.168.1.50:8443"),
        ("  wallbox.local  ", "https", 8443, "https://wallbox.local:8443"),
        ("wallbox_1.local", "https", 8443, "https://wallbox_1.local:8443"),
        ("192.168.1.50:9000", "https", 8443, "https://192.168.1.50:9000"),
        ("http://192.168.1.50", "https", 8443, "http://192.168.1.50:8443"),
        ("HTTP://192.168.1.50/", "https", 8443, "http://192.168.1.50:8443"),
        ("192.168.1.50", "http", 8080, "http://192.168.1.50:8080"),
        ("https://192.168.1.50", "http", 8080, "https://192.168.1.50:8080"),
        ("192.168.1.50:9000", "http", 8080, "http://192.168.1.50:9000"),
        ("https://192.168.1.50:8443", "http", 8080, "https://192.168.1.50:8443"),
        ("https://192.168.1.50:443", "http", 8080, "https://192.168.1.50:443"),
        ("fd00::1", "https", 8443, "https://[fd00::1]:8443"),
        ("[fd00::1]:9000", "https", 8443, "https://[fd00::1]:9000"),
    ],
)
async def test_user_flow_builds_url(
    hass: HomeAssistant, host: str, protocol: str, port: int, expected_url: str
) -> None:
    """Test protocol and port in the address take priority over the defaults."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    with _working_wallbox():
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], _user_input(host, protocol, port)
        )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == expected_url
    assert result["data"] == {
        CONF_URL: expected_url,
        CONF_USERNAME: "admin",
        CONF_PASSWORD: "secret",
        "refreshToken": "refresh",
    }


async def test_user_flow_expert_settings_are_collapsed_with_defaults(
    hass: HomeAssistant,
) -> None:
    """Test the expert fields are hidden at first and default to https and 8443."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    expert_section = result["data_schema"].schema[SECTION]
    assert expert_section.options["collapsed"] is True

    user_input = _user_input("192.168.1.50")
    user_input[SECTION] = {}
    with _working_wallbox():
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], user_input
        )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_URL] == "https://192.168.1.50:8443"


@pytest.mark.parametrize(
    "host",
    [
        "",
        "https://",
        "ftp://wallbox.local",
        "wallbox local",
        "999.1.1.1",
        "wallbox.local:0",
        "wallbox.local:99999",
        "wallbox.local:port",
        "https://wallbox.local:8443/docs",
        "wallbox.local?page=1",
        "wallbox.local#top",
        "admin:secret@wallbox.local",
    ],
)
async def test_user_flow_invalid_host_and_recovery(
    hass: HomeAssistant, host: str
) -> None:
    """Test an invalid address is rejected, keeps the input, and can be fixed."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    with patch(f"{CLIENT}.async_login_jwt") as login:
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], _user_input(host, "http", 8080)
        )

    login.assert_not_called()
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {CONF_HOST: "invalid_host"}
    fields = {key.schema: key for key in result["data_schema"].schema}
    assert fields[CONF_HOST].default() == host
    expert_fields = {
        key.schema: key.default()
        for key in result["data_schema"].schema[SECTION].schema.schema
    }
    assert expert_fields == {CONF_PROTOCOL: "http", CONF_PORT: 8080}

    with _working_wallbox():
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], _user_input("wallbox.local")
        )
    assert result["type"] is FlowResultType.CREATE_ENTRY


@pytest.mark.parametrize(("protocol", "port"), [("ftp", 8443), ("https", 65536)])
async def test_user_flow_rejects_invalid_expert_settings(
    hass: HomeAssistant, protocol: str, port: int
) -> None:
    """Test the expert fields only accept supported protocols and ports."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    with pytest.raises(InvalidData):
        await hass.config_entries.flow.async_configure(
            result["flow_id"], _user_input("wallbox.local", protocol, port)
        )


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
    user_input = _user_input("wallbox.example")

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
    assert result["description_placeholders"]["url"] == "https://wallbox.example:8443"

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
            _user_input("new-wallbox.example"),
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
            _user_input("https://wallbox.example:443"),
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
            _user_input("new-wallbox.example"),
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
            _user_input("https://wallbox.example:443"),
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
        assert result["description_placeholders"]["url"] == "https://wallbox.example"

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
