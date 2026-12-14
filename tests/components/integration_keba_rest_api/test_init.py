"""Tests for integration setup and unloading."""

from datetime import timedelta
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.exceptions import (
    ConfigEntryAuthFailed,
    ConfigEntryError,
    ConfigEntryNotReady,
)

from custom_components.integration_keba_rest_api import (
    async_reload_entry,
    async_setup,
    async_setup_entry,
    async_unload_entry,
)
from custom_components.integration_keba_rest_api.api import (
    KebaRestIntegrationApiClientAuthenticationError,
    KebaRestIntegrationApiClientCommunicationError,
    KebaRestIntegrationApiClientError,
)


async def test_async_setup_registers_services(hass) -> None:
    """Test domain setup registers services."""
    assert await async_setup(hass, {}) is True
    assert hass.services.has_service("integration_keba_rest_api", "fetch_data")


async def test_setup_entry_login(hass, mock_config_entry, mock_api) -> None:
    """Test successful setup stores runtime data and forwards platforms."""
    mock_config_entry.add_to_hass(hass)
    wallbox_coordinator = MagicMock()
    wallbox_coordinator.async_config_entry_first_refresh = AsyncMock()
    wallbox_coordinator.async_add_listener = MagicMock()
    wallbox_coordinator.data = {"123456": {}}
    update_coordinator = MagicMock()
    update_coordinator.async_refresh = AsyncMock()
    update_coordinator.async_check_for_updates = AsyncMock()

    with (
        patch(
            "custom_components.integration_keba_rest_api.async_get_loaded_integration",
            return_value=MagicMock(),
        ),
        patch(
            "custom_components.integration_keba_rest_api.KebaRestIntegrationApiClient",
            return_value=mock_api,
        ),
        patch(
            "custom_components.integration_keba_rest_api.KebaDataUpdateCoordinator",
            return_value=wallbox_coordinator,
        ) as wallbox_coordinator_factory,
        patch(
            "custom_components.integration_keba_rest_api.KebaUpdateCoordinator",
            return_value=update_coordinator,
        ) as update_coordinator_factory,
        patch.object(
            hass.config_entries,
            "async_forward_entry_setups",
            AsyncMock(),
        ),
    ):
        assert await async_setup_entry(hass, mock_config_entry) is True

    assert mock_config_entry.runtime_data.client is mock_api
    assert mock_config_entry.runtime_data.coordinator is wallbox_coordinator
    assert (
        wallbox_coordinator_factory.call_args.kwargs["update_interval"]
        == timedelta(seconds=60)
    )
    assert (
        update_coordinator_factory.call_args.kwargs["update_interval"]
        == timedelta(hours=1)
    )
    wallbox_coordinator.async_config_entry_first_refresh.assert_awaited_once()
    update_coordinator.async_refresh.assert_awaited_once()


async def test_setup_entry_refresh_token_fallback(
    hass, mock_config_entry, mock_api
) -> None:
    """Test expired refresh token falls back to credentials."""
    mock_config_entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(
        mock_config_entry,
        data={**mock_config_entry.data, "refreshToken": "old-refresh"},
    )
    mock_api.async_refresh_jwt.side_effect = __import__(
        "custom_components.integration_keba_rest_api.api",
        fromlist=["KebaRestIntegrationApiClientAuthenticationError"],
    ).KebaRestIntegrationApiClientAuthenticationError("expired")
    wallbox_coordinator = MagicMock()
    wallbox_coordinator.async_config_entry_first_refresh = AsyncMock()
    update_coordinator = MagicMock()
    update_coordinator.async_refresh = AsyncMock()
    update_coordinator.async_check_for_updates = AsyncMock()
    with (
        patch(
            "custom_components.integration_keba_rest_api.async_get_loaded_integration",
            return_value=MagicMock(),
        ),
        patch(
            "custom_components.integration_keba_rest_api.KebaRestIntegrationApiClient",
            return_value=mock_api,
        ),
        patch(
            "custom_components.integration_keba_rest_api.KebaDataUpdateCoordinator",
            return_value=wallbox_coordinator,
        ),
        patch(
            "custom_components.integration_keba_rest_api.KebaUpdateCoordinator",
            return_value=update_coordinator,
        ),
        patch.object(
            hass.config_entries,
            "async_forward_entry_setups",
            AsyncMock(),
        ),
    ):
        assert await async_setup_entry(hass, mock_config_entry) is True
    mock_api.async_login_jwt.assert_awaited_once()


async def test_setup_entry_update_check_error(
    hass, mock_config_entry, mock_api
) -> None:
    """Test update portal check errors are non-fatal."""
    mock_config_entry.add_to_hass(hass)
    wallbox_coordinator = MagicMock()
    wallbox_coordinator.async_config_entry_first_refresh = AsyncMock()
    update_coordinator = MagicMock()
    update_coordinator.async_refresh = AsyncMock()
    update_coordinator.async_check_for_updates = AsyncMock(
        side_effect=KebaRestIntegrationApiClientError("portal")
    )
    with (
        patch(
            "custom_components.integration_keba_rest_api.async_get_loaded_integration",
            return_value=MagicMock(),
        ),
        patch(
            "custom_components.integration_keba_rest_api.KebaRestIntegrationApiClient",
            return_value=mock_api,
        ),
        patch(
            "custom_components.integration_keba_rest_api.KebaDataUpdateCoordinator",
            return_value=wallbox_coordinator,
        ),
        patch(
            "custom_components.integration_keba_rest_api.KebaUpdateCoordinator",
            return_value=update_coordinator,
        ),
        patch.object(
            hass.config_entries,
            "async_forward_entry_setups",
            AsyncMock(),
        ),
    ):
        assert await async_setup_entry(hass, mock_config_entry) is True


async def test_unload_entry(hass, mock_config_entry) -> None:
    """Test platform unloading."""
    mock_config_entry.add_to_hass(hass)
    mock_config_entry.runtime_data = MagicMock()
    with patch.object(
        hass.config_entries,
        "async_unload_platforms",
        AsyncMock(return_value=True),
    ) as unload:
        assert await async_unload_entry(hass, mock_config_entry) is True
    unload.assert_awaited_once()


async def test_reload_entry(hass, mock_config_entry) -> None:
    """Test reload listener only reloads changed options."""
    mock_config_entry.add_to_hass(hass)
    mock_config_entry.runtime_data = MagicMock(
        options_at_setup={"coordinator_poll_interval": 60}
    )
    await async_reload_entry(hass, mock_config_entry)

    mock_config_entry.runtime_data.options_at_setup = {}
    with patch.object(hass.config_entries, "async_reload", AsyncMock()) as reload:
        await async_reload_entry(hass, mock_config_entry)
    reload.assert_awaited_once()


async def test_setup_entry_login_auth_failed(hass, mock_config_entry, mock_api) -> None:
    """Test fresh login authentication failure raises reauth."""
    mock_config_entry.add_to_hass(hass)
    mock_api.async_login_jwt.side_effect = (
        KebaRestIntegrationApiClientAuthenticationError("bad")
    )
    wallbox_coordinator = MagicMock()
    update_coordinator = MagicMock()
    with (
        patch(
            "custom_components.integration_keba_rest_api.async_get_loaded_integration",
            return_value=MagicMock(),
        ),
        patch(
            "custom_components.integration_keba_rest_api.KebaRestIntegrationApiClient",
            return_value=mock_api,
        ),
        patch(
            "custom_components.integration_keba_rest_api.KebaDataUpdateCoordinator",
            return_value=wallbox_coordinator,
        ),
        patch(
            "custom_components.integration_keba_rest_api.KebaUpdateCoordinator",
            return_value=update_coordinator,
        ),
        pytest.raises(ConfigEntryAuthFailed),
    ):
        await async_setup_entry(hass, mock_config_entry)


async def test_setup_entry_login_error(hass, mock_config_entry, mock_api) -> None:
    """Test communication login failures trigger setup retry."""
    mock_config_entry.add_to_hass(hass)
    mock_api.async_login_jwt.side_effect = (
        KebaRestIntegrationApiClientCommunicationError("down")
    )
    wallbox_coordinator = MagicMock()
    update_coordinator = MagicMock()
    with (
        patch(
            "custom_components.integration_keba_rest_api.async_get_loaded_integration",
            return_value=MagicMock(),
        ),
        patch(
            "custom_components.integration_keba_rest_api.KebaRestIntegrationApiClient",
            return_value=mock_api,
        ),
        patch(
            "custom_components.integration_keba_rest_api.KebaDataUpdateCoordinator",
            return_value=wallbox_coordinator,
        ),
        patch(
            "custom_components.integration_keba_rest_api.KebaUpdateCoordinator",
            return_value=update_coordinator,
        ),
        pytest.raises(ConfigEntryNotReady),
    ):
        await async_setup_entry(hass, mock_config_entry)


async def test_setup_entry_login_general_error(
    hass, mock_config_entry, mock_api
) -> None:
    """Test unknown login failures are non-retrying setup errors."""
    mock_config_entry.add_to_hass(hass)
    mock_api.async_login_jwt.side_effect = KebaRestIntegrationApiClientError("failed")
    with (
        patch(
            "custom_components.integration_keba_rest_api.async_get_loaded_integration",
            return_value=MagicMock(),
        ),
        patch(
            "custom_components.integration_keba_rest_api.KebaRestIntegrationApiClient",
            return_value=mock_api,
        ),
        patch(
            "custom_components.integration_keba_rest_api.KebaDataUpdateCoordinator",
            return_value=MagicMock(),
        ),
        patch(
            "custom_components.integration_keba_rest_api.KebaUpdateCoordinator",
            return_value=MagicMock(),
        ),
        pytest.raises(ConfigEntryError),
    ):
        await async_setup_entry(hass, mock_config_entry)


async def test_setup_entry_refresh_and_relogin_auth_failed(
    hass, mock_config_entry, mock_api
) -> None:
    """Test expired refresh and failed credential fallback raise reauth."""
    mock_config_entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(
        mock_config_entry,
        data={**mock_config_entry.data, "refreshToken": "expired"},
    )
    mock_api.async_refresh_jwt.side_effect = (
        KebaRestIntegrationApiClientAuthenticationError("expired")
    )
    mock_api.async_login_jwt.side_effect = (
        KebaRestIntegrationApiClientAuthenticationError("bad")
    )
    wallbox_coordinator = MagicMock()
    update_coordinator = MagicMock()
    with (
        patch(
            "custom_components.integration_keba_rest_api.async_get_loaded_integration",
            return_value=MagicMock(),
        ),
        patch(
            "custom_components.integration_keba_rest_api.KebaRestIntegrationApiClient",
            return_value=mock_api,
        ),
        patch(
            "custom_components.integration_keba_rest_api.KebaDataUpdateCoordinator",
            return_value=wallbox_coordinator,
        ),
        patch(
            "custom_components.integration_keba_rest_api.KebaUpdateCoordinator",
            return_value=update_coordinator,
        ),
        pytest.raises(ConfigEntryAuthFailed),
    ):
        await async_setup_entry(hass, mock_config_entry)


async def test_setup_entry_refresh_error(hass, mock_config_entry, mock_api) -> None:
    """Test a communication refresh error triggers setup retry."""
    mock_config_entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(
        mock_config_entry,
        data={**mock_config_entry.data, "refreshToken": "expired"},
    )
    mock_api.async_refresh_jwt.side_effect = (
        KebaRestIntegrationApiClientCommunicationError("down")
    )
    with (
        patch(
            "custom_components.integration_keba_rest_api.async_get_loaded_integration",
            return_value=MagicMock(),
        ),
        patch(
            "custom_components.integration_keba_rest_api.KebaRestIntegrationApiClient",
            return_value=mock_api,
        ),
        patch(
            "custom_components.integration_keba_rest_api.KebaDataUpdateCoordinator",
            return_value=MagicMock(),
        ),
        patch(
            "custom_components.integration_keba_rest_api.KebaUpdateCoordinator",
            return_value=MagicMock(),
        ),
        pytest.raises(ConfigEntryNotReady),
    ):
        await async_setup_entry(hass, mock_config_entry)


async def test_setup_entry_fallback_login_error(
    hass, mock_config_entry, mock_api
) -> None:
    """Test refresh fallback communication error triggers setup retry."""
    mock_config_entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(
        mock_config_entry,
        data={**mock_config_entry.data, "refreshToken": "expired"},
    )
    mock_api.async_refresh_jwt.side_effect = (
        KebaRestIntegrationApiClientAuthenticationError("expired")
    )
    mock_api.async_login_jwt.side_effect = (
        KebaRestIntegrationApiClientCommunicationError("down")
    )
    with (
        patch(
            "custom_components.integration_keba_rest_api.async_get_loaded_integration",
            return_value=MagicMock(),
        ),
        patch(
            "custom_components.integration_keba_rest_api.KebaRestIntegrationApiClient",
            return_value=mock_api,
        ),
        patch(
            "custom_components.integration_keba_rest_api.KebaDataUpdateCoordinator",
            return_value=MagicMock(),
        ),
        patch(
            "custom_components.integration_keba_rest_api.KebaUpdateCoordinator",
            return_value=MagicMock(),
        ),
        pytest.raises(ConfigEntryNotReady),
    ):
        await async_setup_entry(hass, mock_config_entry)


async def test_setup_entry_login_without_refresh_token(
    hass, mock_config_entry, mock_api
) -> None:
    """Test fresh login succeeds even if no refresh token is returned."""
    mock_config_entry.add_to_hass(hass)
    mock_api.async_login_jwt.return_value = {"accessToken": "access"}
    wallbox_coordinator = MagicMock()
    wallbox_coordinator.async_config_entry_first_refresh = AsyncMock()
    update_coordinator = MagicMock()
    update_coordinator.async_refresh = AsyncMock()
    update_coordinator.async_check_for_updates = AsyncMock()
    with (
        patch(
            "custom_components.integration_keba_rest_api.async_get_loaded_integration",
            return_value=MagicMock(),
        ),
        patch(
            "custom_components.integration_keba_rest_api.KebaRestIntegrationApiClient",
            return_value=mock_api,
        ),
        patch(
            "custom_components.integration_keba_rest_api.KebaDataUpdateCoordinator",
            return_value=wallbox_coordinator,
        ),
        patch(
            "custom_components.integration_keba_rest_api.KebaUpdateCoordinator",
            return_value=update_coordinator,
        ),
        patch.object(
            hass.config_entries,
            "async_forward_entry_setups",
            AsyncMock(),
        ),
    ):
        assert await async_setup_entry(hass, mock_config_entry) is True
