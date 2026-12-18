"""Tests for the KEBA firmware update entity."""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.exceptions import HomeAssistantError

from custom_components.integration_keba_rest_api.api import (
    KebaRestIntegrationApiClientError,
)
from custom_components.integration_keba_rest_api.data import KebaUpdateState
from custom_components.integration_keba_rest_api.entity import system_device_info
from custom_components.integration_keba_rest_api.update import (
    KebaFirmwareUpdateEntity,
    _redact_logs,
    _safe_location,
)


def make_update_entity(hass, mock_config_entry, mock_api) -> KebaFirmwareUpdateEntity:
    """Create an update entity with a stateful coordinator."""
    mock_config_entry.add_to_hass(hass)
    mock_config_entry.runtime_data = MagicMock(client=mock_api)
    coordinator = MagicMock()
    coordinator.hass = hass
    coordinator.config_entry = mock_config_entry
    coordinator.data = KebaUpdateState(
        api_device_serial_number="29547280",
        installed_version="1.2.3",
        latest_version="1.3.0",
        location="https://wallbox.example/update.bin?token=secret",
        description="Nach der Installation: Softwareversion v1.3.0",
    )
    coordinator.async_set_updated_data = MagicMock(
        side_effect=lambda state: setattr(coordinator, "data", state)
    )
    coordinator.async_request_refresh = AsyncMock()
    return KebaFirmwareUpdateEntity(coordinator)


def test_update_properties(hass, mock_config_entry, mock_api) -> None:
    """Test update entity properties and features."""
    entity = make_update_entity(hass, mock_config_entry, mock_api)
    assert entity.has_entity_name is True
    assert entity.name is None
    assert entity.installed_version == "1.2.3"
    assert entity.latest_version == "1.3.0"
    assert entity.release_summary
    assert entity.supported_features
    assert entity.in_progress is False
    assert entity.update_percentage is None
    assert entity._attr_device_info == system_device_info(
        mock_config_entry, "29547280", "1.2.3"
    )


async def test_release_notes_and_async_update(
    hass, mock_config_entry, mock_api
) -> None:
    """Test release notes and refresh action."""
    entity = make_update_entity(hass, mock_config_entry, mock_api)
    assert await entity.async_release_notes()
    entity.coordinator.async_check_for_updates = AsyncMock()
    await entity.async_update()
    entity.coordinator.async_check_for_updates.assert_awaited_once()


async def test_install_success(hass, mock_config_entry, mock_api) -> None:
    """Test a successful firmware install request."""
    entity = make_update_entity(hass, mock_config_entry, mock_api)
    await entity.async_install("1.3.0", False)
    mock_api.async_request_update.assert_awaited_once()
    mock_api.async_get_update_request_status.assert_awaited()


@pytest.mark.parametrize(
    ("state", "version", "message"),
    [
        (KebaUpdateState(installed_version="1"), None, "did not provide"),
        (
            KebaUpdateState(
                installed_version="1",
                latest_version="1.3.0",
                location="https://example",
                status="DOWNLOADING",
            ),
            None,
            "already running",
        ),
        (
            KebaUpdateState(
                installed_version="1",
                latest_version="1.3.0",
                location="https://example",
            ),
            "1.2.0",
            "version is unavailable",
        ),
    ],
)
async def test_install_validation_errors(
    hass, mock_config_entry, mock_api, state, version, message
) -> None:
    """Test install validation error branches."""
    entity = make_update_entity(hass, mock_config_entry, mock_api)
    entity.coordinator.async_set_updated_data(state)
    with pytest.raises(HomeAssistantError, match=message):
        await entity.async_install(version, False)


async def test_install_request_error(hass, mock_config_entry, mock_api) -> None:
    """Test failed install requests load logs and raise."""
    entity = make_update_entity(hass, mock_config_entry, mock_api)
    mock_api.async_request_update.side_effect = KebaRestIntegrationApiClientError(
        "down"
    )
    with pytest.raises(HomeAssistantError, match="failed"):
        await entity.async_install("1.3.0", False)


async def test_status_failure_retries(hass, mock_config_entry, mock_api) -> None:
    """Test status polling retries communication failures."""
    entity = make_update_entity(hass, mock_config_entry, mock_api)
    mock_api.async_get_update_request_status.side_effect = (
        KebaRestIntegrationApiClientError("down")
    )
    with pytest.raises(KebaRestIntegrationApiClientError):
        await entity._poll_installation()


async def test_terminal_failure(hass, mock_config_entry, mock_api) -> None:
    """Test terminal failed status raises a Home Assistant error."""
    entity = make_update_entity(hass, mock_config_entry, mock_api)
    mock_api.async_get_update_request_status.return_value = {
        "updateProcessStatus": "INSTALLATION_FAILED",
        "firmwareDownloadPercent": 25,
    }
    with pytest.raises(HomeAssistantError, match="INSTALLATION_FAILED"):
        await entity._poll_installation()


def test_apply_status_and_helpers(hass, mock_config_entry, mock_api) -> None:
    """Test status application and log/location helpers."""
    entity = make_update_entity(hass, mock_config_entry, mock_api)
    entity._apply_status(
        {
            "updateProcessStatus": "DOWNLOADING",
            "firmwareDownloadPercent": 150,
            "length": 50,
            "size": 100,
        }
    )
    assert entity.update_percentage == 100
    assert entity.in_progress is True
    assert _safe_location("https://example/update.bin?token=x") == (
        "https://example/update.bin"
    )
    assert _safe_location(None) is None
    logs = _redact_logs("password=secret token abc Authorization: xyz")
    assert "secret" not in logs


async def test_diagnostic_log_error(hass, mock_config_entry, mock_api) -> None:
    """Test update log retrieval communication errors are ignored."""
    entity = make_update_entity(hass, mock_config_entry, mock_api)
    mock_api.async_get_update_log.side_effect = KebaRestIntegrationApiClientError(
        "down"
    )
    await entity._load_diagnostic_logs()


async def test_update_poll_timeout(hass, mock_config_entry, mock_api) -> None:
    """Test update polling reaches the timeout branch."""
    entity = make_update_entity(hass, mock_config_entry, mock_api)
    mock_api.async_get_update_request_status.return_value = {
        "updateProcessStatus": "DOWNLOADING",
        "firmwareDownloadPercent": 10,
    }
    with (
        patch(
            "custom_components.integration_keba_rest_api.update.asyncio.sleep",
            AsyncMock(),
        ),
        pytest.raises(HomeAssistantError, match="timed out"),
    ):
        await entity._poll_installation()


async def test_update_diagnostic_log_non_dict(
    hass, mock_config_entry, mock_api
) -> None:
    """Test non-dict and missing-message diagnostic logs are ignored."""
    entity = make_update_entity(hass, mock_config_entry, mock_api)
    mock_api.async_get_update_log.return_value = "plain"
    await entity._load_diagnostic_logs()
    mock_api.async_get_update_log.return_value = {}
    await entity._load_diagnostic_logs()


def test_apply_status_non_dict(hass, mock_config_entry, mock_api) -> None:
    """Test non-dict status responses are ignored."""
    entity = make_update_entity(hass, mock_config_entry, mock_api)
    entity._apply_status("status")
