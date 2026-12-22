"""Fixtures for the KEBA integration tests."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.integration_keba_rest_api.const import DOMAIN


@pytest.fixture
def mock_config_entry() -> MockConfigEntry:
    """Return a mock KEBA config entry."""
    return MockConfigEntry(
        domain=DOMAIN,
        title="https://wallbox.example",
        unique_id="https-wallbox-example",
        data={
            "url": "https://wallbox.example",
            "username": "admin",
            "password": "secret",
        },
        options={"coordinator_poll_interval": 60, "confirm_timeout": 60},
    )


@pytest.fixture
def wallbox_detail() -> dict:
    """Return a representative wallbox detail payload."""
    return {
        "serialNumber": "123456",
        "alias": "Garage",
        "model": "KC-P30",
        "firmwareVersion": "1.2.3",
        "macAddress": "00:11:22:33:44:55",
        "ipAddress": "192.168.1.50",
        "state": "Charging",
        "vehiclePlugged": True,
        "sessionActive": True,
        "maxPhases": 3,
        "maxCurrent": 16000,
        "phasesUsed": 3,
        "meter": {
            "meterValue": 125000,
            "totalActivePower": 7400,
            "currentOffered": 16000,
            "temperature": 3500,
            "totalPowerFactor": 987,
            "phasesSupported": 3,
            "lines": [
                {"socketPhase": "L1", "current": 15800, "voltage": 231},
                {"socketPhase": "L2", "current": 15900, "voltage": 229},
                {"socketPhase": "L3", "current": 16000, "voltage": 230},
            ],
        },
        "errorCode": None,
        "authorizationEnabled": True,
        "permanentlyLocked": False,
        "reserved": False,
    }


@pytest.fixture
def session_detail() -> dict:
    """Return a representative v2Session payload for a finished session."""
    return {
        "id": 42,
        "wallboxNumber": 1,
        "wallboxSerialNumber": "123456",
        "status": "CLOSED",
        "startingMeterValue": 1000000000,
        "startDate": 1766390400000,
        "energyConsumed": 12345678,
        "energyConsumedInKwh": 12.345678,
        "duration": 5400000,
        "tokenId": "04A1B2C3",
        "endingMeterValue": 1012345678,
        "endDate": 1766395800000,
        "terminationReason": "UNPLUG_EV",
        "price": 0.3,
        "totalPrice": 3.7,
    }


@pytest.fixture
def mock_api(wallbox_detail: dict, session_detail: dict) -> MagicMock:
    """Return an AsyncMock API client."""
    client = MagicMock()
    client.async_login_jwt = AsyncMock(
        return_value={
            "accessToken": "access",
            "refreshToken": "refresh",
        }
    )
    client.async_refresh_jwt = AsyncMock(return_value="access")
    client.get_refresh_token = MagicMock(return_value="refresh")
    client.async_get_all_wallboxes = AsyncMock(
        return_value={"wallboxes": [{"serialNumber": "123456"}]}
    )
    client.async_get_wallbox = AsyncMock(return_value=wallbox_detail)
    client.async_get_latest_session = AsyncMock(return_value=session_detail)
    client.async_get_pv_status = AsyncMock(
        return_value={"pvStatus": "PV_BOOST", "timeLeftSec": 900}
    )
    client.async_get_max_current_profile = AsyncMock(
        return_value={
            "name": "CPMP0",
            "profilePurpose": "CHARGE_POINT_MAX_PROFILE",
            "socketNumber": 0,
            "stackLevel": 0,
            "items": [
                {
                    "startTime": "00:00:00",
                    "stopTime": "24:00:00",
                    "maxCurrentOffered": 16000,
                    "daysOfWeek": [
                        "MONDAY",
                        "TUESDAY",
                        "WEDNESDAY",
                        "THURSDAY",
                        "FRIDAY",
                        "SATURDAY",
                        "SUNDAY",
                    ],
                }
            ],
        }
    )
    client.async_get_ocpp_status = AsyncMock(
        return_value={"status": "STOPPED", "lastHearbeat": 0}
    )
    client.async_get_ocpp_config = AsyncMock(
        return_value={"ocpp_version": "OCPP_16_JSON"}
    )
    client.async_set_max_current = AsyncMock(return_value={"name": "CPMP0"})
    client.async_delete_profile = AsyncMock(return_value={"acceptStatus": "ACCEPTED"})
    client.async_get_price = AsyncMock(return_value=0.234)
    client.async_set_availability = AsyncMock(return_value={"acceptStatus": "ACCEPTED"})
    client.async_start_boost = AsyncMock(return_value={"acceptStatus": "ACCEPTED"})
    client.async_stop_boost = AsyncMock(return_value={"acceptStatus": "ACCEPTED"})
    client.async_get_api_version = AsyncMock(return_value="2.5.0")
    client.async_get_package_version = AsyncMock(return_value="1.2.3")
    client.async_get_device_serial_number = AsyncMock(return_value="123456")
    client.async_get_version_changelog = AsyncMock(return_value="## 2.5.0\n")
    client.async_get_update_portal_with_status = AsyncMock(
        return_value=(
            {
                "description": "Nach der Installation: Softwareversion v1.3.0",
                "location": "https://wallbox.example/update.bin",
                "checkDate": 1,
            },
            200,
        )
    )
    client.async_check_update_portal = AsyncMock(return_value=None)
    client.async_set_wallbox_start_charging = AsyncMock(return_value=None)
    client.async_set_wallbox_stop_charging = AsyncMock(return_value=None)
    client.async_set_phases = AsyncMock(return_value=None)
    client.async_unlock_wallbox = AsyncMock(return_value={"acceptStatus": "ACCEPTED"})
    client.async_request_update = AsyncMock(return_value=None)
    client.async_is_update_locked = AsyncMock(return_value=False)
    client.async_get_update_request_status = AsyncMock(
        return_value={
            "updateProcessStatus": "INSTALLED",
            "firmwareDownloadPercent": 100,
            "length": 100,
            "size": 100,
        }
    )
    client.async_get_update_log = AsyncMock(
        return_value={"msg": "password=secret token=abc"}
    )
    return client
