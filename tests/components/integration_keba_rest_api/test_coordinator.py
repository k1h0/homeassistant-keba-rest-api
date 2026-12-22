"""Tests for KEBA coordinators."""

import logging
from unittest.mock import MagicMock

import pytest
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import (
    UpdateFailed,
    UpdateFailedUnreachable,
)

from custom_components.integration_keba_rest_api.api import (
    KebaRestIntegrationApiClientAuthenticationError,
    KebaRestIntegrationApiClientCommunicationError,
    KebaRestIntegrationApiClientError,
)
from custom_components.integration_keba_rest_api.coordinator import (
    UPDATE_CHECK_INTERVAL,
    UPDATE_LOCKED_INTERVAL,
    KebaDataUpdateCoordinator,
    KebaUpdateCoordinator,
    _extract_version,
    bounded_percentage,
)
from custom_components.integration_keba_rest_api.data import (
    KebaRestIntegrationData,
    KebaUpdateState,
)


def make_data(entry, client) -> None:
    """Attach runtime data to an entry."""
    entry.runtime_data = KebaRestIntegrationData(
        client=client,
        coordinator=None,
        update_coordinator=None,
        integration=MagicMock(),
    )


async def test_wallbox_coordinator_success(
    hass, mock_config_entry, mock_api, wallbox_detail, session_detail
):
    """Test wallbox detail aggregation including the latest session."""
    mock_config_entry.add_to_hass(hass)
    make_data(mock_config_entry, mock_api)
    coordinator = KebaDataUpdateCoordinator(
        hass=hass,
        logger=MagicMock(),
        name="keba",
        config_entry=mock_config_entry,
    )
    data = await coordinator._async_update_data()
    assert data == {"123456": {**wallbox_detail, "lastSession": session_detail}}
    mock_api.async_get_latest_session.assert_awaited_once_with("123456")


async def test_wallbox_coordinator_session_error_keeps_previous(
    hass, mock_config_entry, mock_api, session_detail
):
    """Test a failing session query keeps the previous session and the wallbox."""
    mock_config_entry.add_to_hass(hass)
    make_data(mock_config_entry, mock_api)
    coordinator = KebaDataUpdateCoordinator(
        hass=hass,
        logger=MagicMock(),
        name="keba",
        config_entry=mock_config_entry,
    )
    mock_api.async_get_latest_session.side_effect = KebaRestIntegrationApiClientError(
        "bad"
    )
    data = await coordinator._async_update_data()
    assert data["123456"]["lastSession"] is None
    assert data["123456"]["serialNumber"] == "123456"

    mock_api.async_get_latest_session.side_effect = None
    mock_api.async_get_latest_session.return_value = session_detail
    coordinator.data = await coordinator._async_update_data()
    assert coordinator.data["123456"]["lastSession"] == session_detail

    mock_api.async_get_latest_session.side_effect = KebaRestIntegrationApiClientError(
        "bad"
    )
    data = await coordinator._async_update_data()
    assert data["123456"]["lastSession"] == session_detail
    assert data["123456"]["serialNumber"] == "123456"


async def test_wallbox_coordinator_auth_error(hass, mock_config_entry, mock_api):
    """Test authentication errors are converted to ConfigEntryAuthFailed."""
    mock_config_entry.add_to_hass(hass)
    make_data(mock_config_entry, mock_api)
    mock_api.async_get_all_wallboxes.side_effect = (
        KebaRestIntegrationApiClientAuthenticationError("bad")
    )
    coordinator = KebaDataUpdateCoordinator(
        hass=hass,
        logger=MagicMock(),
        name="keba",
        config_entry=mock_config_entry,
    )
    with pytest.raises(ConfigEntryAuthFailed):
        await coordinator._async_update_data()


async def test_wallbox_coordinator_update_error(hass, mock_config_entry, mock_api):
    """Test communication errors are converted to UpdateFailed."""
    mock_config_entry.add_to_hass(hass)
    make_data(mock_config_entry, mock_api)
    mock_api.async_get_all_wallboxes.side_effect = KebaRestIntegrationApiClientError(
        "down"
    )
    coordinator = KebaDataUpdateCoordinator(
        hass=hass,
        logger=MagicMock(),
        name="keba",
        config_entry=mock_config_entry,
    )
    with pytest.raises(UpdateFailed):
        await coordinator._async_update_data()


async def test_wallbox_coordinator_communication_error(
    hass, mock_config_entry, mock_api
):
    """Test communication errors use the coordinator unreachable handling."""
    mock_config_entry.add_to_hass(hass)
    make_data(mock_config_entry, mock_api)
    mock_api.async_get_all_wallboxes.side_effect = (
        KebaRestIntegrationApiClientCommunicationError("unreachable")
    )
    coordinator = KebaDataUpdateCoordinator(
        hass=hass,
        logger=MagicMock(),
        name="keba",
        config_entry=mock_config_entry,
    )
    with pytest.raises(UpdateFailedUnreachable):
        await coordinator._async_update_data()


async def test_wallbox_unavailable_and_recovery_logged_once(
    hass, mock_config_entry, mock_api, caplog
):
    """Test unreachable failures and recovery are logged once by Home Assistant."""
    mock_config_entry.add_to_hass(hass)
    make_data(mock_config_entry, mock_api)
    mock_api.async_get_all_wallboxes.side_effect = [
        {"wallboxes": [{"serialNumber": "123456"}]},
        KebaRestIntegrationApiClientCommunicationError("unreachable"),
        KebaRestIntegrationApiClientCommunicationError("still unreachable"),
        {"wallboxes": [{"serialNumber": "123456"}]},
    ]
    coordinator = KebaDataUpdateCoordinator(
        hass=hass,
        logger=logging.getLogger("test.keba_coordinator"),
        name="keba",
        config_entry=mock_config_entry,
    )

    with caplog.at_level(logging.INFO, logger="test.keba_coordinator"):
        await coordinator.async_refresh()
        await coordinator.async_refresh()
        await coordinator.async_refresh()
        await coordinator.async_refresh()

    assert caplog.text.count("keba is unavailable") == 1
    assert caplog.text.count("Fetching keba data recovered") == 1


async def test_wallbox_detail_error_is_skipped(hass, mock_config_entry, mock_api):
    """Test one wallbox detail failure does not prevent other data."""
    mock_config_entry.add_to_hass(hass)
    make_data(mock_config_entry, mock_api)
    mock_api.async_get_all_wallboxes.return_value = {
        "wallboxes": [{"serialNumber": "missing"}, {"serialNumber": ""}]
    }
    mock_api.async_get_wallbox.side_effect = KebaRestIntegrationApiClientError(
        "missing"
    )
    coordinator = KebaDataUpdateCoordinator(
        hass=hass,
        logger=MagicMock(),
        name="keba",
        config_entry=mock_config_entry,
    )
    assert await coordinator._async_update_data() == {}


async def test_update_coordinator(hass, mock_config_entry, mock_api):
    """Test update portal state aggregation."""
    mock_config_entry.add_to_hass(hass)
    make_data(mock_config_entry, mock_api)
    coordinator = KebaUpdateCoordinator(
        hass=hass,
        logger=MagicMock(),
        name="keba-updates",
        config_entry=mock_config_entry,
    )
    state = await coordinator._async_update_data()
    assert state.api_version == "2.5.0"
    assert state.api_device_serial_number == "123456"
    assert state.installed_version == "1.2.3"
    assert state.api_changelog == "## 2.5.0\n"
    assert state.latest_version == "1.3.0"
    assert state.location == "https://wallbox.example/update.bin"


async def test_update_coordinator_no_portal(hass, mock_config_entry, mock_api):
    """Test missing portal information preserves the installed version."""
    mock_config_entry.add_to_hass(hass)
    make_data(mock_config_entry, mock_api)
    mock_api.async_get_update_portal_with_status.side_effect = (
        KebaRestIntegrationApiClientError("missing")
    )
    coordinator = KebaUpdateCoordinator(
        hass=hass,
        logger=MagicMock(),
        name="keba-updates",
        config_entry=mock_config_entry,
    )
    state = await coordinator._async_update_data()
    assert state.installed_version == "1.2.3"
    assert state.latest_version is None


async def test_update_coordinator_optional_info_errors(
    hass, mock_config_entry, mock_api
):
    """Test optional system endpoint failures do not hide other update data."""
    mock_config_entry.add_to_hass(hass)
    make_data(mock_config_entry, mock_api)
    mock_api.async_get_api_version.side_effect = KebaRestIntegrationApiClientError(
        "unavailable"
    )
    mock_api.async_get_device_serial_number.side_effect = (
        KebaRestIntegrationApiClientError("unavailable")
    )
    mock_api.async_get_version_changelog.side_effect = (
        KebaRestIntegrationApiClientError("unavailable")
    )
    coordinator = KebaUpdateCoordinator(
        hass=hass,
        logger=MagicMock(),
        name="keba-updates",
        config_entry=mock_config_entry,
    )

    state = await coordinator._async_update_data()

    assert state.api_version is None
    assert state.api_device_serial_number is None
    assert state.api_changelog is None
    assert state.installed_version == "1.2.3"
    assert state.latest_version == "1.3.0"


async def test_update_coordinator_no_update_status(hass, mock_config_entry, mock_api):
    """Test a 202 portal response is reported as no update."""
    mock_config_entry.add_to_hass(hass)
    make_data(mock_config_entry, mock_api)
    mock_api.async_get_update_portal_with_status.return_value = (
        {"checkDate": 123},
        202,
    )
    coordinator = KebaUpdateCoordinator(
        hass=hass,
        logger=MagicMock(),
        name="keba-updates",
        config_entry=mock_config_entry,
    )
    state = await coordinator._async_update_data()
    assert state.check_date == 123
    assert state.latest_version == "1.2.3"


async def test_update_coordinator_non_dict_portal(hass, mock_config_entry, mock_api):
    """Test text portal payloads are ignored."""
    mock_config_entry.add_to_hass(hass)
    make_data(mock_config_entry, mock_api)
    mock_api.async_get_update_portal_with_status.return_value = ("text", 200)
    coordinator = KebaUpdateCoordinator(
        hass=hass,
        logger=MagicMock(),
        name="keba-updates",
        config_entry=mock_config_entry,
    )
    assert isinstance(await coordinator._async_update_data(), KebaUpdateState)


async def test_check_for_updates(hass, mock_config_entry, mock_api):
    """Test portal check triggers a refresh."""
    mock_config_entry.add_to_hass(hass)
    make_data(mock_config_entry, mock_api)
    coordinator = KebaUpdateCoordinator(
        hass=hass,
        logger=MagicMock(),
        name="keba-updates",
        config_entry=mock_config_entry,
    )
    await coordinator.async_check_for_updates()
    mock_api.async_check_update_portal.assert_awaited_once()


@pytest.mark.parametrize(
    ("description", "installed", "expected"),
    [
        ("Update auf v1.5.0", "1.2.3", "1.5.0"),
        ("Versions 1.2.4 and 1.2.5", "1.2.3", "1.2.5"),
        ("No version", "1.2.3", None),
        (None, "1.2.3", None),
        ("No version", None, None),
    ],
)
def test_extract_version(description, installed, expected):
    """Test strict firmware version extraction."""
    assert _extract_version(description, installed) == expected


async def test_wallbox_unexpected_detail_error(hass, mock_config_entry, mock_api):
    """Test unexpected wallbox detail errors are handled."""
    mock_config_entry.add_to_hass(hass)
    make_data(mock_config_entry, mock_api)
    mock_api.async_get_wallbox.side_effect = RuntimeError("broken")
    coordinator = KebaDataUpdateCoordinator(
        hass=hass,
        logger=MagicMock(),
        name="keba",
        config_entry=mock_config_entry,
    )
    assert await coordinator._async_update_data() == {}


async def test_wallbox_persists_changed_refresh_token(
    hass, mock_config_entry, mock_api
):
    """Test a changed refresh token is persisted."""
    mock_config_entry.add_to_hass(hass)
    make_data(mock_config_entry, mock_api)
    mock_api.get_refresh_token.return_value = "changed"
    coordinator = KebaDataUpdateCoordinator(
        hass=hass,
        logger=MagicMock(),
        name="keba",
        config_entry=mock_config_entry,
    )
    await coordinator._async_update_data()
    assert mock_config_entry.data["refreshToken"] == "changed"


async def test_wallbox_coordinator_pv_status(hass, mock_config_entry, mock_api):
    """Test the PV status is stored next to, not inside, the wallbox data."""
    mock_config_entry.add_to_hass(hass)
    make_data(mock_config_entry, mock_api)
    coordinator = KebaDataUpdateCoordinator(
        hass=hass,
        logger=MagicMock(),
        name="keba",
        config_entry=mock_config_entry,
    )
    assert coordinator.pv_status is None
    data = await coordinator._async_update_data()
    assert set(data) == {"123456"}
    assert coordinator.pv_status == {"pvStatus": "PV_BOOST", "timeLeftSec": 900}


async def test_wallbox_coordinator_pv_status_error(hass, mock_config_entry, mock_api):
    """Test a failing PV status query does not fail the wallbox update."""
    mock_config_entry.add_to_hass(hass)
    make_data(mock_config_entry, mock_api)
    coordinator = KebaDataUpdateCoordinator(
        hass=hass,
        logger=MagicMock(),
        name="keba",
        config_entry=mock_config_entry,
    )
    await coordinator._async_update_data()
    mock_api.async_get_pv_status.side_effect = KebaRestIntegrationApiClientError("400")
    data = await coordinator._async_update_data()
    assert "123456" in data
    assert coordinator.pv_status is None


async def test_wallbox_coordinator_max_current_profile(
    hass, mock_config_entry, mock_api
):
    """Test the max current profile is stored next to the wallbox data."""
    mock_config_entry.add_to_hass(hass)
    make_data(mock_config_entry, mock_api)
    coordinator = KebaDataUpdateCoordinator(
        hass=hass,
        logger=MagicMock(),
        name="keba",
        config_entry=mock_config_entry,
    )
    assert coordinator.max_current_profile is None
    data = await coordinator._async_update_data()
    assert set(data) == {"123456"}
    assert coordinator.max_current_profile["items"][0]["maxCurrentOffered"] == 16000


async def test_wallbox_coordinator_max_current_profile_error(
    hass, mock_config_entry, mock_api
):
    """Test a missing profile (404) does not fail the wallbox update."""
    mock_config_entry.add_to_hass(hass)
    make_data(mock_config_entry, mock_api)
    coordinator = KebaDataUpdateCoordinator(
        hass=hass,
        logger=MagicMock(),
        name="keba",
        config_entry=mock_config_entry,
    )
    await coordinator._async_update_data()
    mock_api.async_get_max_current_profile.side_effect = (
        KebaRestIntegrationApiClientError("404")
    )
    data = await coordinator._async_update_data()
    assert "123456" in data
    assert coordinator.max_current_profile is None


async def test_wallbox_coordinator_ocpp(hass, mock_config_entry, mock_api):
    """Test OCPP status and config are stored and reset to None on errors."""
    mock_config_entry.add_to_hass(hass)
    make_data(mock_config_entry, mock_api)
    coordinator = KebaDataUpdateCoordinator(
        hass=hass,
        logger=MagicMock(),
        name="keba",
        config_entry=mock_config_entry,
    )
    assert coordinator.ocpp_status is None
    assert coordinator.ocpp_config is None
    await coordinator._async_update_data()
    assert coordinator.ocpp_status == "STOPPED"
    assert coordinator.ocpp_host_status == {"status": "STOPPED", "lastHearbeat": 0}
    assert coordinator.ocpp_config == {"ocpp_version": "OCPP_16_JSON"}

    coordinator.ocpp_host_status = {"status": 1}
    assert coordinator.ocpp_status is None

    mock_api.async_get_ocpp_status.side_effect = KebaRestIntegrationApiClientError(
        "500"
    )
    mock_api.async_get_ocpp_config.side_effect = KebaRestIntegrationApiClientError(
        "500"
    )
    data = await coordinator._async_update_data()
    assert "123456" in data
    assert coordinator.ocpp_status is None
    assert coordinator.ocpp_host_status is None
    assert coordinator.ocpp_config is None


async def test_wallbox_coordinator_price(hass, mock_config_entry, mock_api):
    """Test the price is stored and reset to None when not configured."""
    mock_config_entry.add_to_hass(hass)
    make_data(mock_config_entry, mock_api)
    coordinator = KebaDataUpdateCoordinator(
        hass=hass,
        logger=MagicMock(),
        name="keba",
        config_entry=mock_config_entry,
    )
    assert coordinator.price_per_kwh is None
    await coordinator._async_update_data()
    assert coordinator.price_per_kwh == 0.234
    mock_api.async_get_price.side_effect = KebaRestIntegrationApiClientError("400")
    data = await coordinator._async_update_data()
    assert "123456" in data
    assert coordinator.price_per_kwh is None


def make_update_coordinator(hass, mock_config_entry, mock_api) -> KebaUpdateCoordinator:
    """Create an update coordinator with the hourly default interval."""
    mock_config_entry.add_to_hass(hass)
    make_data(mock_config_entry, mock_api)
    return KebaUpdateCoordinator(
        hass=hass,
        logger=MagicMock(),
        name="keba-updates",
        config_entry=mock_config_entry,
        update_interval=UPDATE_CHECK_INTERVAL,
    )


async def test_update_coordinator_running_update(hass, mock_config_entry, mock_api):
    """A held lock adds the running update's progress and polls every minute."""
    coordinator = make_update_coordinator(hass, mock_config_entry, mock_api)
    mock_api.async_is_update_locked.return_value = True
    mock_api.async_get_update_request_status.return_value = {
        "updateProcessStatus": "DOWNLOADING",
        "firmwareDownloadPercent": 140,
        "length": 50,
        "size": 100,
    }

    state = await coordinator._async_update_data()

    assert state.update_locked is True
    assert state.status == "DOWNLOADING"
    assert state.update_percentage == 100
    assert (state.length, state.size) == (50, 100)
    assert coordinator.update_interval == UPDATE_LOCKED_INTERVAL

    mock_api.async_is_update_locked.return_value = False
    state = await coordinator._async_update_data()

    assert state.update_locked is False
    assert state.status is None
    assert coordinator.update_interval == UPDATE_CHECK_INTERVAL


async def test_update_coordinator_no_lock_skips_status(
    hass, mock_config_entry, mock_api
):
    """Without a lock the possibly stale request status is not read."""
    coordinator = make_update_coordinator(hass, mock_config_entry, mock_api)
    state = await coordinator._async_update_data()
    assert state.update_locked is False
    assert state.status is None
    mock_api.async_get_update_request_status.assert_not_awaited()
    assert coordinator.update_interval == UPDATE_CHECK_INTERVAL


async def test_update_coordinator_lock_with_portal_error(
    hass, mock_config_entry, mock_api
):
    """The lock is reported even when no portal information is cached."""
    coordinator = make_update_coordinator(hass, mock_config_entry, mock_api)
    mock_api.async_is_update_locked.return_value = True
    mock_api.async_get_update_portal_with_status.side_effect = (
        KebaRestIntegrationApiClientError("missing")
    )
    state = await coordinator._async_update_data()
    assert state.update_locked is True
    assert state.status == "INSTALLED"


async def test_update_coordinator_lock_error(hass, mock_config_entry, mock_api):
    """A failing lock query leaves the lock unknown and the interval unchanged."""
    coordinator = make_update_coordinator(hass, mock_config_entry, mock_api)
    coordinator.update_interval = UPDATE_LOCKED_INTERVAL
    mock_api.async_is_update_locked.side_effect = KebaRestIntegrationApiClientError(
        "down"
    )
    state = await coordinator._async_update_data()
    assert state.update_locked is None
    assert state.installed_version == "1.2.3"
    assert coordinator.update_interval == UPDATE_LOCKED_INTERVAL


@pytest.mark.parametrize(
    "status_result",
    [KebaRestIntegrationApiClientError("down"), "not json"],
)
async def test_update_coordinator_lock_without_status(
    hass, mock_config_entry, mock_api, status_result
):
    """A held lock without a readable status still counts as running."""
    coordinator = make_update_coordinator(hass, mock_config_entry, mock_api)
    mock_api.async_is_update_locked.return_value = True
    if isinstance(status_result, Exception):
        mock_api.async_get_update_request_status.side_effect = status_result
    else:
        mock_api.async_get_update_request_status.return_value = status_result
    state = await coordinator._async_update_data()
    assert state.update_locked is True
    assert state.status is None
    assert coordinator.update_interval == UPDATE_LOCKED_INTERVAL


@pytest.mark.parametrize(
    ("value", "expected"),
    [(50, 50), (-5, 0), (150, 100), (None, None), ("50", None), (True, None)],
)
def test_bounded_percentage(value, expected):
    """Download percentages are clamped and invalid values dropped."""
    assert bounded_percentage(value) == expected
