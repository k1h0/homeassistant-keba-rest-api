"""Tests for the KEBA firmware update entity."""

from unittest.mock import AsyncMock, MagicMock, patch

import aiohttp
import pytest
from homeassistant.components.update import UpdateEntityFeature
from homeassistant.exceptions import HomeAssistantError

from custom_components.integration_keba_rest_api.api import (
    KebaRestIntegrationApiClientCommunicationError,
    KebaRestIntegrationApiClientError,
)
from custom_components.integration_keba_rest_api.data import KebaUpdateState
from custom_components.integration_keba_rest_api.entity import system_device_info
from custom_components.integration_keba_rest_api.update import (
    KebaFirmwareUpdateEntity,
    _redact_logs,
    _safe_location,
)

_SLEEP = "custom_components.integration_keba_rest_api.update.asyncio.sleep"


@pytest.fixture(autouse=True)
def no_sleep():
    """Skip the real wait between status polls."""
    with patch(_SLEEP, AsyncMock()) as sleep:
        yield sleep


def status(value: str | None) -> dict:
    """Return a status response with the given update process status."""
    return {"updateProcessStatus": value, "firmwareDownloadPercent": 100}


def connection_lost() -> KebaRestIntegrationApiClientCommunicationError:
    """Return a communication error caused by a dropped connection."""
    exc = KebaRestIntegrationApiClientCommunicationError("disconnected")
    exc.__cause__ = aiohttp.ServerDisconnectedError()
    return exc


def http_error(code: int) -> KebaRestIntegrationApiClientCommunicationError:
    """Return a communication error caused by an HTTP error response."""
    exc = KebaRestIntegrationApiClientCommunicationError(f"HTTP {code}")
    exc.__cause__ = aiohttp.ClientResponseError(
        request_info=MagicMock(), history=(), status=code
    )
    return exc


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
    mock_api.async_get_update_request_status.side_effect = [
        status("DOWNLOADING"),
        status("INSTALLING"),
        status("INSTALLED"),
    ]
    await entity.async_install("1.3.0", False)
    mock_api.async_request_update.assert_awaited_once()
    assert mock_api.async_get_update_request_status.await_count == 3
    entity.coordinator.async_request_refresh.assert_awaited_once()


async def test_install_confirmed_by_version_change(
    hass, mock_config_entry, mock_api
) -> None:
    """A blocking request that already finished is confirmed by the new version."""
    entity = make_update_entity(hass, mock_config_entry, mock_api)
    mock_api.async_get_package_version.return_value = "1.3.0"
    await entity.async_install("1.3.0", False)
    assert mock_api.async_get_update_request_status.await_count == 1
    entity.coordinator.async_request_refresh.assert_awaited_once()


async def test_stale_installed_status_is_not_success(
    hass, mock_config_entry, mock_api
) -> None:
    """INSTALLED from a previous update without a version change must fail."""
    entity = make_update_entity(hass, mock_config_entry, mock_api)
    with pytest.raises(HomeAssistantError, match="stayed INSTALLED"):
        await entity.async_install("1.3.0", False)
    # Polls during the whole start grace period before giving up.
    assert mock_api.async_get_update_request_status.await_count == 25
    entity.coordinator.async_request_refresh.assert_not_awaited()


async def test_stale_installed_then_new_update(
    hass, mock_config_entry, mock_api
) -> None:
    """A stale INSTALLED is ignored until the new update runs and finishes."""
    entity = make_update_entity(hass, mock_config_entry, mock_api)
    mock_api.async_get_update_request_status.side_effect = [
        status("INSTALLED"),
        status("DOWNLOADING"),
        status("INSTALLED"),
    ]
    await entity.async_install("1.3.0", False)
    entity.coordinator.async_request_refresh.assert_awaited_once()


async def test_stale_failure_then_new_update(hass, mock_config_entry, mock_api) -> None:
    """A failure status from a previous update does not abort a new one."""
    entity = make_update_entity(hass, mock_config_entry, mock_api)
    mock_api.async_get_update_request_status.side_effect = [
        status("DOWNLOAD_FAILED"),
        status("DOWNLOADING"),
        status("INSTALLED"),
    ]
    await entity.async_install("1.3.0", False)
    entity.coordinator.async_request_refresh.assert_awaited_once()


async def test_persisting_failure_without_start(
    hass, mock_config_entry, mock_api
) -> None:
    """A failure status that never changes is reported after the grace period."""
    entity = make_update_entity(hass, mock_config_entry, mock_api)
    mock_api.async_get_update_request_status.return_value = status("DOWNLOAD_FAILED")
    with pytest.raises(HomeAssistantError, match="DOWNLOAD_FAILED"):
        await entity.async_install("1.3.0", False)
    assert mock_api.async_get_update_request_status.await_count == 25


async def test_idle_status_fails_after_grace(hass, mock_config_entry, mock_api) -> None:
    """IDLE without a version change ends polling instead of waiting an hour."""
    entity = make_update_entity(hass, mock_config_entry, mock_api)
    mock_api.async_get_update_request_status.return_value = status("IDLE")
    with pytest.raises(HomeAssistantError, match="stayed IDLE"):
        await entity.async_install("1.3.0", False)
    assert mock_api.async_get_update_request_status.await_count == 25


async def test_idle_after_reboot_with_new_version(
    hass, mock_config_entry, mock_api
) -> None:
    """IDLE after the update with a new version counts as success."""
    entity = make_update_entity(hass, mock_config_entry, mock_api)
    mock_api.async_get_update_request_status.side_effect = [
        status("INSTALLING"),
        status("IDLE"),
    ]
    mock_api.async_get_package_version.return_value = "1.3.0"
    await entity.async_install("1.3.0", False)
    entity.coordinator.async_request_refresh.assert_awaited_once()


async def test_version_check_errors_are_tolerated(
    hass, mock_config_entry, mock_api
) -> None:
    """A failing version read counts as unchanged until it succeeds."""
    entity = make_update_entity(hass, mock_config_entry, mock_api)
    mock_api.async_get_update_request_status.return_value = status("IDLE")
    mock_api.async_get_package_version.side_effect = [
        KebaRestIntegrationApiClientError("rebooting"),
        "1.3.0",
    ]
    await entity.async_install("1.3.0", False)
    assert mock_api.async_get_update_request_status.await_count == 2


async def test_version_unknown_before_update(hass, mock_config_entry, mock_api) -> None:
    """Without a previous version the change cannot be detected."""
    entity = make_update_entity(hass, mock_config_entry, mock_api)
    assert await entity._version_changed(None) is False
    mock_api.async_get_package_version.assert_not_awaited()


async def test_unknown_status_keeps_polling(hass, mock_config_entry, mock_api) -> None:
    """Responses without a status do not end the update."""
    entity = make_update_entity(hass, mock_config_entry, mock_api)
    mock_api.async_get_update_request_status.side_effect = [
        "not json",
        {"updateProcessStatus": "DOWNLOADING"},
        status("INSTALLED"),
    ]
    await entity.async_install("1.3.0", False)
    assert mock_api.async_get_update_request_status.await_count == 3


async def test_connection_loss_during_request_follows_status(
    hass, mock_config_entry, mock_api
) -> None:
    """A dropped request connection (e.g. reboot) continues with polling."""
    entity = make_update_entity(hass, mock_config_entry, mock_api)
    mock_api.async_request_update.side_effect = connection_lost()
    mock_api.async_get_update_request_status.side_effect = [
        connection_lost(),
        status("INSTALLING"),
        status("INSTALLED"),
    ]
    await entity.async_install("1.3.0", False)
    entity.coordinator.async_request_refresh.assert_awaited_once()


async def test_http_error_during_request_fails(
    hass, mock_config_entry, mock_api
) -> None:
    """An HTTP error answer to the request fails without polling."""
    entity = make_update_entity(hass, mock_config_entry, mock_api)
    mock_api.async_request_update.side_effect = http_error(400)
    with pytest.raises(HomeAssistantError, match="failed"):
        await entity.async_install("1.3.0", False)
    mock_api.async_get_update_request_status.assert_not_awaited()


async def test_status_errors_tolerated_during_reboot(
    hass, mock_config_entry, mock_api
) -> None:
    """Status errors for several minutes do not abort the update."""
    entity = make_update_entity(hass, mock_config_entry, mock_api)
    errors = [connection_lost() for _ in range(60)]  # five minutes
    mock_api.async_get_update_request_status.side_effect = [
        status("INSTALLING"),
        *errors,
        status("INSTALLED"),
    ]
    await entity.async_install("1.3.0", False)
    entity.coordinator.async_request_refresh.assert_awaited_once()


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
    """Test status polling gives up after the error tolerance."""
    entity = make_update_entity(hass, mock_config_entry, mock_api)
    mock_api.async_get_update_request_status.side_effect = (
        KebaRestIntegrationApiClientError("down")
    )
    with pytest.raises(KebaRestIntegrationApiClientError):
        await entity._poll_installation()
    # 600 s tolerance at 5 s intervals, plus the request that exceeds it.
    assert mock_api.async_get_update_request_status.await_count == 121
    mock_api.async_get_update_log.assert_awaited_once()


async def test_terminal_failure(hass, mock_config_entry, mock_api) -> None:
    """Test a failure after the update started raises immediately."""
    entity = make_update_entity(hass, mock_config_entry, mock_api)
    mock_api.async_get_update_request_status.side_effect = [
        status("DOWNLOADING"),
        {"updateProcessStatus": "INSTALLATION_FAILED", "firmwareDownloadPercent": 25},
    ]
    with pytest.raises(HomeAssistantError, match="INSTALLATION_FAILED"):
        await entity._poll_installation()
    assert mock_api.async_get_update_request_status.await_count == 2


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
    with pytest.raises(HomeAssistantError, match="timed out"):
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


def test_lock_marks_update_in_progress(hass, mock_config_entry, mock_api) -> None:
    """A held lock shows a running update, also one started elsewhere."""
    entity = make_update_entity(hass, mock_config_entry, mock_api)
    entity.coordinator.async_set_updated_data(
        KebaUpdateState(installed_version="1.2.3", update_locked=True)
    )
    assert entity.in_progress is True
    assert entity.supported_features & UpdateEntityFeature.PROGRESS


async def test_install_refused_while_locked(hass, mock_config_entry, mock_api) -> None:
    """No update request is sent while the station holds the update lock."""
    entity = make_update_entity(hass, mock_config_entry, mock_api)
    mock_api.async_is_update_locked.return_value = True
    with pytest.raises(HomeAssistantError, match="already running"):
        await entity.async_install("1.3.0", False)
    mock_api.async_request_update.assert_not_awaited()


async def test_install_refused_when_lock_unknown(
    hass, mock_config_entry, mock_api
) -> None:
    """No update request is sent when the lock cannot be checked."""
    entity = make_update_entity(hass, mock_config_entry, mock_api)
    mock_api.async_is_update_locked.side_effect = KebaRestIntegrationApiClientError(
        "down"
    )
    with pytest.raises(HomeAssistantError, match="Unable to check"):
        await entity.async_install("1.3.0", False)
    mock_api.async_request_update.assert_not_awaited()
