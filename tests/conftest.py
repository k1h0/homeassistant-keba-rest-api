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
def mock_api(wallbox_detail: dict) -> MagicMock:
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
    client.async_request_update = AsyncMock(return_value=None)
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
