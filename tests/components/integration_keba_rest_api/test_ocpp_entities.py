"""Tests for the OCPP backend sensors on the KEBA System device."""

from datetime import UTC, datetime
from unittest.mock import MagicMock

import pytest
from homeassistant.components.binary_sensor import BinarySensorDeviceClass
from homeassistant.components.sensor import SensorDeviceClass
from homeassistant.const import EntityCategory

from custom_components.integration_keba_rest_api.binary_sensor import (
    KebaOcppBinarySensor,
)
from custom_components.integration_keba_rest_api.entity import system_device_info
from custom_components.integration_keba_rest_api.sensor import (
    OCPP_SENSOR_DEFINITIONS,
    OCPP_STATUS_OPTIONS,
    KebaOcppSensor,
)

CONFIG = {
    "ocpp_version": "OCPP_16_JSON",
    "ocpp_charge_point_id": "CP1",
    "ocpp_central_system_address": "cs.example",
    "ocpp_central_system_port": 443,
    "ocpp_security_profile": "2",
}


def make_coordinator(mock_config_entry, status=None, heartbeat=None, config=None):
    """Create a coordinator-like object with OCPP data."""
    coordinator = MagicMock()
    coordinator.config_entry = mock_config_entry
    coordinator.ocpp_host_status = (
        None if status is None else {"status": status, "lastHearbeat": heartbeat}
    )
    coordinator.ocpp_status = status
    coordinator.ocpp_config = config
    return coordinator


def test_ocpp_sensor_descriptions(mock_config_entry) -> None:
    """Test OCPP sensors are diagnostic on the KEBA System device."""
    coordinator = make_coordinator(mock_config_entry)
    assert OCPP_STATUS_OPTIONS == ["online", "offline", "stopped", "pending"]
    assert set(OCPP_SENSOR_DEFINITIONS) == {
        "ocpp_status",
        "ocpp_last_heartbeat",
        "ocpp_version",
        "ocpp_central_system",
        "ocpp_charge_point_id",
        "ocpp_security_profile",
    }
    for key, description in OCPP_SENSOR_DEFINITIONS.items():
        sensor = KebaOcppSensor(coordinator, key)
        assert sensor.translation_key == key
        assert sensor.entity_category == EntityCategory.DIAGNOSTIC
        assert sensor.unique_id == f"{mock_config_entry.entry_id}_{key}"
        assert sensor._attr_device_info == system_device_info(mock_config_entry)
        assert description.entity_registry_enabled_default is (
            key not in ("ocpp_charge_point_id", "ocpp_security_profile")
        )
    assert OCPP_SENSOR_DEFINITIONS["ocpp_status"].device_class == (
        SensorDeviceClass.ENUM
    )
    assert OCPP_SENSOR_DEFINITIONS["ocpp_last_heartbeat"].device_class == (
        SensorDeviceClass.TIMESTAMP
    )


def test_ocpp_sensors(mock_config_entry) -> None:
    """Test OCPP sensor values from status and allowlisted config."""
    coordinator = make_coordinator(
        mock_config_entry, "ONLINE", 1766390400000, dict(CONFIG)
    )

    def value(key: str) -> object:
        return KebaOcppSensor(coordinator, key).native_value

    assert value("ocpp_status") == "online"
    assert value("ocpp_last_heartbeat") == datetime(2025, 12, 22, 8, 0, tzinfo=UTC)
    assert value("ocpp_version") == "OCPP_16_JSON"
    assert value("ocpp_central_system") == "cs.example:443"
    assert value("ocpp_charge_point_id") == "CP1"
    assert value("ocpp_security_profile") == 2

    coordinator.ocpp_config = {**CONFIG, "ocpp_central_system_port": ""}
    assert value("ocpp_central_system") == "cs.example"


@pytest.mark.parametrize(
    ("status", "heartbeat", "config"),
    [
        (None, None, None),
        ("UNKNOWN", 0, {}),
        ("STOPPED", "x", {"ocpp_version": "", "ocpp_security_profile": "x"}),
        ("STOPPED", 10**20, {"ocpp_central_system_address": None}),
        ("STOPPED", True, {"ocpp_security_profile": True, "ocpp_version": 5}),
    ],
)
def test_ocpp_sensors_unknown(mock_config_entry, status, heartbeat, config) -> None:
    """Test missing, empty or invalid OCPP values yield None."""
    coordinator = make_coordinator(mock_config_entry, status, heartbeat, config)
    for key in OCPP_SENSOR_DEFINITIONS:
        if key == "ocpp_status" and status == "STOPPED":
            continue
        assert KebaOcppSensor(coordinator, key).native_value is None


@pytest.mark.parametrize(
    ("status", "configured", "connected"),
    [
        ("ONLINE", True, True),
        ("OFFLINE", True, False),
        ("PENDING", True, False),
        ("STOPPED", False, False),
        (None, None, None),
    ],
)
def test_ocpp_binary_sensors(mock_config_entry, status, configured, connected) -> None:
    """Test backend existence and connection state follow the OCPP status."""
    coordinator = make_coordinator(mock_config_entry, status)
    configured_sensor = KebaOcppBinarySensor(coordinator, "ocpp_backend_configured")
    connected_sensor = KebaOcppBinarySensor(coordinator, "ocpp_connected")
    assert configured_sensor.is_on is configured
    assert connected_sensor.is_on is connected
    assert connected_sensor.device_class == BinarySensorDeviceClass.CONNECTIVITY
    for sensor in (configured_sensor, connected_sensor):
        assert sensor.entity_category == EntityCategory.DIAGNOSTIC
        assert sensor._attr_device_info == system_device_info(mock_config_entry)
    assert configured_sensor.unique_id == (
        f"{mock_config_entry.entry_id}_ocpp_backend_configured"
    )
