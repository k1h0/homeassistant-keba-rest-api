"""Tests for KEBA sensor, binary sensor, and button platforms."""

from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock

import pytest

from custom_components.integration_keba_rest_api.binary_sensor import (
    WallboxBinarySensor,
)
from custom_components.integration_keba_rest_api.binary_sensor import (
    async_setup_entry as async_setup_binary_sensors,
)
from custom_components.integration_keba_rest_api.button import (
    KebaBoostButton,
    WallboxActionButton,
)
from custom_components.integration_keba_rest_api.button import (
    async_setup_entry as async_setup_buttons,
)
from custom_components.integration_keba_rest_api.const import DOMAIN
from custom_components.integration_keba_rest_api.data import KebaUpdateState
from custom_components.integration_keba_rest_api.entity import (
    system_device_info,
    wallbox_device_info,
)
from custom_components.integration_keba_rest_api.sensor import (
    ERROR_CODE_OPTIONS,
    PV_STATUS_OPTIONS,
    SESSION_STATUS_OPTIONS,
    TERMINATION_REASON_OPTIONS,
    KebaPvSensor,
    KebaSystemInfoSensor,
    WallboxSensor,
    _definitions_for,
    _safe_mul,
)
from custom_components.integration_keba_rest_api.sensor import (
    async_setup_entry as async_setup_sensors,
)
from custom_components.integration_keba_rest_api.update import (
    async_setup_entry as async_setup_update,
)


def make_coordinator(hass, mock_config_entry, wallbox_detail) -> MagicMock:
    """Create a coordinator-like object for entity tests."""
    coordinator = MagicMock()
    coordinator.hass = hass
    coordinator.config_entry = mock_config_entry
    coordinator.data = {"123456": wallbox_detail}
    coordinator.async_request_refresh = AsyncMock()
    coordinator.pv_status = {"pvStatus": "PV_BOOST", "timeLeftSec": 900}
    return coordinator


def test_sensor_values(hass, mock_config_entry, wallbox_detail) -> None:
    """Test sensor scaling and metadata."""
    coordinator = make_coordinator(hass, mock_config_entry, wallbox_detail)
    for key, expected in (
        ("state", "Charging"),
        ("maxPhases", 3),
        ("maxCurrent", 16.0),
        ("phasesUsed", 3),
        ("meterValue", 125.0),
        ("totalActivePower", 7.4),
        ("currentOffered", 16.0),
        ("temperature", 35.0),
        ("firmware_version", "1.2.3"),
    ):
        sensor = WallboxSensor(coordinator, "123456", key, key)
        assert sensor.native_value == expected
    firmware_sensor = WallboxSensor(
        coordinator, "123456", "firmware_version", "Firmware version"
    )
    assert firmware_sensor.unique_id == "wallbox_123456_firmware_version"
    assert firmware_sensor._attr_entity_category == "diagnostic"
    assert firmware_sensor._attr_translation_key == "firmware_version"
    expected_device_info = wallbox_device_info(coordinator, "123456")
    assert firmware_sensor._attr_device_info == expected_device_info
    assert expected_device_info.sw_version == "1.2.3"
    assert WallboxSensor(coordinator, "missing", "state", "state").native_value is None
    sensor = WallboxSensor(coordinator, "123456", "state", "State")
    attrs = sensor.extra_state_attributes
    assert attrs["serialNumber"] == "123456"
    assert attrs["firmwareVersion"] == "1.2.3"
    assert (
        WallboxSensor(coordinator, "123456", "unknown", "Unknown").native_value is None
    )
    missing_sensor = WallboxSensor(coordinator, "missing", "state", "State")
    assert missing_sensor.extra_state_attributes == {}
    assert _safe_mul("bad", 0.1) is None
    assert _safe_mul(None, 0.1) is None


def test_binary_sensor_values(hass, mock_config_entry, wallbox_detail) -> None:
    """Test binary sensor state and metadata."""
    coordinator = make_coordinator(hass, mock_config_entry, wallbox_detail)
    from custom_components.integration_keba_rest_api.binary_sensor import (
        BINARY_SENSOR_DEFINITIONS,
    )

    description = BINARY_SENSOR_DEFINITIONS["vehiclePlugged"]
    sensor = WallboxBinarySensor(coordinator, "123456", "vehiclePlugged", description)
    assert sensor.is_on is True
    assert sensor.extra_state_attributes["alias"] == "Garage"
    sensor = WallboxBinarySensor(coordinator, "missing", "sessionActive", description)
    assert sensor.is_on is False
    assert sensor.extra_state_attributes == {}


def test_entities_use_device_names(hass, mock_config_entry, wallbox_detail) -> None:
    """Test entity names describe the entity, not repeat the device name."""
    coordinator = make_coordinator(hass, mock_config_entry, wallbox_detail)
    sensor = WallboxSensor(coordinator, "123456", "state", "State")
    from custom_components.integration_keba_rest_api.binary_sensor import (
        BINARY_SENSOR_DEFINITIONS,
    )

    binary_sensor = WallboxBinarySensor(
        coordinator,
        "123456",
        "vehiclePlugged",
        BINARY_SENSOR_DEFINITIONS["vehiclePlugged"],
    )
    button = WallboxActionButton(coordinator, "123456", action="fetch_data")

    assert sensor.has_entity_name is True
    assert sensor.name == "State"
    assert binary_sensor.has_entity_name is True
    assert binary_sensor.name == "Vehicle Plugged In"
    assert button.has_entity_name is True


def test_wallboxes_have_distinct_device_identifiers(
    hass, mock_config_entry, wallbox_detail
) -> None:
    """Test each wallbox has only its own stable serial as device identifier."""
    coordinator = make_coordinator(hass, mock_config_entry, wallbox_detail)
    first = WallboxSensor(coordinator, "123456", "state", "State")
    second = WallboxSensor(coordinator, "654321", "state", "State")

    first_info = wallbox_device_info(coordinator, "123456")
    second_info = wallbox_device_info(coordinator, "654321")
    assert first._attr_device_info == first_info
    assert second._attr_device_info == second_info
    assert first_info.identifiers == {(DOMAIN, "123456")}
    assert first_info.manufacturer == "KEBA"
    assert first_info.model == "KC-P30"
    assert first_info.serial_number == "123456"
    assert first_info.sw_version == "1.2.3"


def test_system_info_sensors_share_system_device(hass, mock_config_entry) -> None:
    """Test endpoint information sensors share one named system device."""
    mock_config_entry.add_to_hass(hass)
    changelog = "## 2.5.1\n\n" + ("release note " * 40)
    coordinator = MagicMock()
    coordinator.hass = hass
    coordinator.config_entry = mock_config_entry
    coordinator.data = KebaUpdateState(
        api_version="2.5.0",
        api_device_serial_number="29547280",
        installed_version="2.1.0",
        api_changelog=changelog,
    )

    expected_values = {
        "api_version": "2.5.0",
        "package_version": "2.1.0",
        "serial_number": "29547280",
        "api_changelog": "2.5.1",
    }
    sensors = [KebaSystemInfoSensor(coordinator, key) for key in expected_values]
    expected_device_info = system_device_info(mock_config_entry, "29547280", "2.1.0")
    for sensor, (key, value) in zip(sensors, expected_values.items(), strict=True):
        assert sensor.unique_id == f"{mock_config_entry.entry_id}_{key}"
        assert sensor.native_value == value
        assert sensor._attr_entity_category == "diagnostic"
        assert sensor._attr_device_info == expected_device_info
    assert expected_device_info.identifiers == {(DOMAIN, mock_config_entry.entry_id)}
    assert expected_device_info.name == "KEBA System"

    changelog_sensor = sensors[-1]
    assert changelog_sensor.extra_state_attributes == {"changelog": changelog}
    assert sensors[0].extra_state_attributes == {}


def test_system_info_sensors_handle_missing_changelog(hass, mock_config_entry) -> None:
    """Test missing or unrecognized changelogs remain explicit and safe."""
    coordinator = MagicMock()
    coordinator.hass = hass
    coordinator.config_entry = mock_config_entry
    coordinator.data = KebaUpdateState()
    sensor = KebaSystemInfoSensor(coordinator, "api_changelog")

    assert sensor.native_value is None
    assert sensor.extra_state_attributes == {}

    coordinator.data.api_changelog = "Changelog format not recognized"
    assert sensor.native_value is None
    assert sensor.extra_state_attributes == {
        "changelog": "Changelog format not recognized"
    }

    coordinator.data = None
    assert sensor.native_value is None
    assert sensor.extra_state_attributes == {}


async def test_buttons(hass, mock_config_entry, wallbox_detail, mock_api) -> None:
    """Test fetch, start, and stop button actions."""
    coordinator = make_coordinator(hass, mock_config_entry, wallbox_detail)
    mock_config_entry.runtime_data = MagicMock(client=mock_api)
    coordinator.config_entry = mock_config_entry
    coordinator.async_request_refresh = AsyncMock()

    fetch = WallboxActionButton(coordinator, "123456", action="fetch_data")
    await fetch.async_press()

    start = WallboxActionButton(coordinator, "123456", action="start")
    await start.async_press()
    mock_api.async_set_wallbox_start_charging.assert_awaited_once_with("123456")

    stop = WallboxActionButton(coordinator, "123456", action="stop")
    await stop.async_press()
    mock_api.async_set_wallbox_stop_charging.assert_awaited_once_with("123456")

    from custom_components.integration_keba_rest_api.api import (
        KebaRestIntegrationApiClientError,
    )

    mock_api.async_set_wallbox_stop_charging.side_effect = (
        KebaRestIntegrationApiClientError("down")
    )
    from homeassistant.exceptions import HomeAssistantError

    with pytest.raises(HomeAssistantError):
        await stop.async_press()


async def test_platform_setup_and_dynamic_entities(
    hass, mock_config_entry, wallbox_detail
) -> None:
    """Test platform setup and dynamic wallbox entity discovery."""
    mock_config_entry.add_to_hass(hass)
    coordinator = make_coordinator(hass, mock_config_entry, wallbox_detail)
    coordinator.async_config_entry_first_refresh = AsyncMock()
    coordinator.async_add_listener = MagicMock()
    update_coordinator = MagicMock()
    update_coordinator.hass = hass
    update_coordinator.config_entry = mock_config_entry
    update_coordinator.data = KebaUpdateState(installed_version="1.2.3")
    mock_config_entry.runtime_data = MagicMock(
        coordinator=coordinator,
        update_coordinator=update_coordinator,
    )

    add_sensors = MagicMock()
    await async_setup_sensors(hass, mock_config_entry, add_sensors)
    entities = add_sensors.call_args.args[0]
    assert len(entities) == 37
    system_entities = [
        entity for entity in entities if isinstance(entity, KebaSystemInfoSensor)
    ]
    assert len(system_entities) == 4
    expected_system_device_info = system_device_info(mock_config_entry, None, "1.2.3")
    assert all(
        entity._attr_device_info == expected_system_device_info
        for entity in system_entities
    )

    add_binary = MagicMock()
    await async_setup_binary_sensors(hass, mock_config_entry, add_binary)
    assert len(add_binary.call_args.args[0]) == 7

    add_buttons = MagicMock()
    await async_setup_buttons(hass, mock_config_entry, add_buttons)
    assert len(add_buttons.call_args.args[0]) == 6

    listeners = [call.args[0] for call in coordinator.async_add_listener.call_args_list]
    coordinator.data["654321"] = dict(wallbox_detail)
    for listener in listeners:
        listener()

    assert add_sensors.call_count == 2
    assert add_binary.call_count == 2
    assert len(add_binary.call_args.args[0]) == 5
    assert add_buttons.call_count == 2
    assert len(add_buttons.call_args.args[0]) == 4


async def test_sensor_setup_without_system_coordinator(
    hass, mock_config_entry, wallbox_detail
) -> None:
    """Test wallbox sensors still set up when system information is unavailable."""
    mock_config_entry.add_to_hass(hass)
    coordinator = make_coordinator(hass, mock_config_entry, wallbox_detail)
    coordinator.async_config_entry_first_refresh = AsyncMock()
    coordinator.async_add_listener = MagicMock()
    mock_config_entry.runtime_data = MagicMock(
        coordinator=coordinator,
        update_coordinator=None,
    )
    add_entities = MagicMock()

    await async_setup_sensors(hass, mock_config_entry, add_entities)

    assert len(add_entities.call_args.args[0]) == 33


async def test_update_platform_setup(hass, mock_config_entry) -> None:
    """Test firmware update platform setup."""
    mock_config_entry.add_to_hass(hass)
    coordinator = MagicMock()
    mock_config_entry.runtime_data = MagicMock(update_coordinator=coordinator)
    add_entities = MagicMock()
    await async_setup_update(hass, mock_config_entry, add_entities)
    assert add_entities.call_count == 1

    mock_config_entry.runtime_data = MagicMock(update_coordinator=None)
    await async_setup_update(hass, mock_config_entry, add_entities)


def test_error_code_sensor_values(hass, mock_config_entry, wallbox_detail) -> None:
    """Test the error code is exposed as a translated enum state."""
    wallbox_detail["errorCode"] = "OVERHEAT"
    coordinator = make_coordinator(hass, mock_config_entry, wallbox_detail)
    sensor = WallboxSensor(coordinator, "123456", "errorCode", "Error code")
    assert sensor.native_value == "overheat"
    assert sensor.device_class == "enum"
    assert sensor.options == ERROR_CODE_OPTIONS
    assert "no_error" in ERROR_CODE_OPTIONS
    assert "unknown_state" in ERROR_CODE_OPTIONS
    assert sensor.translation_key == "error_code"
    assert sensor._attr_unique_id == "wallbox_123456_errorCode"


@pytest.mark.parametrize("value", [None, 0, ""])
def test_error_code_sensor_no_error_values(
    hass, mock_config_entry, wallbox_detail, value
) -> None:
    """Test empty error codes mean that no error is active."""
    wallbox_detail["errorCode"] = value
    coordinator = make_coordinator(hass, mock_config_entry, wallbox_detail)
    sensor = WallboxSensor(coordinator, "123456", "errorCode", "Error code")
    assert sensor.native_value == "no_error"
    del wallbox_detail["errorCode"]
    assert sensor.native_value == "no_error"


def test_error_code_sensor_unknown_value(
    hass, mock_config_entry, wallbox_detail
) -> None:
    """Test unknown firmware error codes do not produce invalid enum states."""
    wallbox_detail["errorCode"] = "SOMETHING_NEW"
    coordinator = make_coordinator(hass, mock_config_entry, wallbox_detail)
    sensor = WallboxSensor(coordinator, "123456", "errorCode", "Error code")
    assert sensor.native_value is None


def test_line_sensor_values(hass, mock_config_entry, wallbox_detail) -> None:
    """Test per-phase current (mA) and voltage (V) are scaled per the schema."""
    coordinator = make_coordinator(hass, mock_config_entry, wallbox_detail)
    for key, expected in (
        ("lineCurrent1", 15.8),
        ("lineCurrent2", 15.9),
        ("lineCurrent3", 16.0),
        ("lineVoltage1", 231),
        ("lineVoltage2", 229),
        ("lineVoltage3", 230),
        ("totalPowerFactor", 98.7),
    ):
        sensor = WallboxSensor(coordinator, "123456", key, key)
        assert sensor.native_value == pytest.approx(expected)


def test_line_sensor_missing_lines(hass, mock_config_entry, wallbox_detail) -> None:
    """Test missing or short line lists yield unknown values."""
    coordinator = make_coordinator(hass, mock_config_entry, wallbox_detail)
    sensor = WallboxSensor(coordinator, "123456", "lineCurrent3", "Current L3")
    wallbox_detail["meter"]["lines"] = [{"current": 1000, "voltage": 230}]
    assert sensor.native_value is None
    del wallbox_detail["meter"]["lines"]
    assert sensor.native_value is None
    wallbox_detail["meter"]["lines"] = None
    assert sensor.native_value is None
    wallbox_detail["meter"]["lines"] = ["bad", None, "bad"]
    assert sensor.native_value is None
    del wallbox_detail["meter"]
    assert sensor.native_value is None


def test_line_and_power_factor_invalid_values(
    hass, mock_config_entry, wallbox_detail
) -> None:
    """Test non-numeric line and power factor values yield unknown values."""
    wallbox_detail["meter"]["lines"][0] = {"current": "bad", "voltage": "bad"}
    wallbox_detail["meter"]["totalPowerFactor"] = "bad"
    coordinator = make_coordinator(hass, mock_config_entry, wallbox_detail)
    for key in ("lineCurrent1", "lineVoltage1", "totalPowerFactor"):
        assert WallboxSensor(coordinator, "123456", key, key).native_value is None


@pytest.mark.parametrize(
    ("phases", "expected_lines"),
    [(1, 1), (3, 3), (None, 3), (2, 3), ("bad", 3)],
)
def test_line_sensors_follow_phases_supported(
    wallbox_detail, phases, expected_lines
) -> None:
    """Test only the phases a wallbox supports get per-phase sensors."""
    wallbox_detail["meter"]["phasesSupported"] = phases
    keys = {descr.key for descr in _definitions_for(wallbox_detail)}
    for index in range(1, 4):
        present = index <= expected_lines
        assert (f"lineCurrent{index}" in keys) is present
        assert (f"lineVoltage{index}" in keys) is present
    assert {"state", "errorCode", "totalPowerFactor"} <= keys


def test_new_sensor_metadata(hass, mock_config_entry, wallbox_detail) -> None:
    """Test translation keys, placeholders, and default enablement."""
    coordinator = make_coordinator(hass, mock_config_entry, wallbox_detail)
    current = WallboxSensor(coordinator, "123456", "lineCurrent2", "Current L2")
    assert current.translation_key == "line_current"
    assert current.translation_placeholders == {"line": "L2"}
    assert current.device_class == "current"
    assert current.native_unit_of_measurement == "A"
    assert current.entity_registry_enabled_default is True
    voltage = WallboxSensor(coordinator, "123456", "lineVoltage3", "Voltage L3")
    assert voltage.translation_key == "line_voltage"
    assert voltage.translation_placeholders == {"line": "L3"}
    assert voltage.device_class == "voltage"
    assert voltage.native_unit_of_measurement == "V"
    assert voltage.entity_registry_enabled_default is False
    power_factor = WallboxSensor(
        coordinator, "123456", "totalPowerFactor", "Power factor"
    )
    assert power_factor.device_class == "power_factor"
    assert power_factor.native_unit_of_measurement == "%"
    assert power_factor.entity_registry_enabled_default is False
    # Translated entities must not carry a hardcoded English name.
    assert "_attr_name" not in vars(current)


@pytest.mark.parametrize(
    ("key", "expected", "category"),
    [
        ("authorizationEnabled", True, "diagnostic"),
        ("permanentlyLocked", False, "diagnostic"),
        ("reserved", False, None),
    ],
)
def test_new_binary_sensors(
    hass, mock_config_entry, wallbox_detail, key, expected, category
) -> None:
    """Test authorization, permanent lock and reservation binary sensors."""
    from custom_components.integration_keba_rest_api.binary_sensor import (
        BINARY_SENSOR_DEFINITIONS,
    )

    coordinator = make_coordinator(hass, mock_config_entry, wallbox_detail)
    description = BINARY_SENSOR_DEFINITIONS[key]
    sensor = WallboxBinarySensor(coordinator, "123456", key, description)
    assert sensor.is_on is expected
    assert sensor.entity_category == category
    assert sensor.translation_key is not None
    assert sensor.device_class is None
    assert "_attr_name" not in vars(sensor)
    assert sensor.unique_id == f"wallbox_123456_{key}"
    wallbox_detail[key] = not expected
    assert sensor.is_on is (not expected)


SESSION_KEYS = (
    "sessionEnergy",
    "sessionDuration",
    "sessionStart",
    "sessionEnd",
    "sessionStatus",
    "sessionTerminationReason",
    "sessionTokenId",
    "sessionTotalPrice",
)


def make_session_coordinator(hass, mock_config_entry, wallbox_detail, session):
    """Create a coordinator whose wallbox carries the given latest session."""
    return make_coordinator(
        hass, mock_config_entry, {**wallbox_detail, "lastSession": session}
    )


def test_session_sensor_values(
    hass, mock_config_entry, wallbox_detail, session_detail
) -> None:
    """Test session values are scaled per the v2Session schema."""
    coordinator = make_session_coordinator(
        hass, mock_config_entry, wallbox_detail, session_detail
    )
    expected = {
        "sessionEnergy": pytest.approx(12345.678),
        "sessionDuration": pytest.approx(5400),
        "sessionStart": datetime(2025, 12, 22, 8, 0, tzinfo=UTC),
        "sessionEnd": datetime(2025, 12, 22, 9, 30, tzinfo=UTC),
        "sessionStatus": "closed",
        "sessionTerminationReason": "unplug_ev",
        "sessionTokenId": "04A1B2C3",
        "sessionTotalPrice": pytest.approx(3.7),
    }
    for key, value in expected.items():
        sensor = WallboxSensor(coordinator, "123456", key, key)
        assert sensor.native_value == value, key
        assert sensor.unique_id == f"wallbox_123456_{key}"
        assert sensor.translation_key is not None
        assert "_attr_name" not in vars(sensor)

    energy = WallboxSensor(coordinator, "123456", "sessionEnergy", "")
    assert energy.device_class == "energy"
    assert energy.native_unit_of_measurement == "Wh"
    assert energy.state_class == "total_increasing"
    duration = WallboxSensor(coordinator, "123456", "sessionDuration", "")
    assert duration.device_class == "duration"
    assert duration.native_unit_of_measurement == "s"
    assert duration.suggested_unit_of_measurement == "h"
    start = WallboxSensor(coordinator, "123456", "sessionStart", "")
    assert start.device_class == "timestamp"
    status = WallboxSensor(coordinator, "123456", "sessionStatus", "")
    assert status.options == SESSION_STATUS_OPTIONS
    assert status.options == ["initiated", "pwm_charging", "blocked", "closed"]
    reason = WallboxSensor(coordinator, "123456", "sessionTerminationReason", "")
    assert reason.options == TERMINATION_REASON_OPTIONS
    assert len(TERMINATION_REASON_OPTIONS) == 16
    price = WallboxSensor(coordinator, "123456", "sessionTotalPrice", "")
    assert price.device_class == "monetary"
    assert price.native_unit_of_measurement == hass.config.currency


def test_session_energy_fallback_kwh(
    hass, mock_config_entry, wallbox_detail, session_detail
) -> None:
    """Test energyConsumedInKwh is used when energyConsumed is missing."""
    del session_detail["energyConsumed"]
    session_detail["energyConsumedInKwh"] = 1.5
    coordinator = make_session_coordinator(
        hass, mock_config_entry, wallbox_detail, session_detail
    )
    sensor = WallboxSensor(coordinator, "123456", "sessionEnergy", "")
    assert sensor.native_value == pytest.approx(1500)
    del session_detail["energyConsumedInKwh"]
    assert sensor.native_value is None


def test_session_sensors_ongoing(
    hass, mock_config_entry, wallbox_detail, session_detail
) -> None:
    """Test an ongoing session has no end date or termination reason yet."""
    session_detail.update(status="PWM_CHARGING", endDate=None, endingMeterValue=None)
    del session_detail["terminationReason"]
    coordinator = make_session_coordinator(
        hass, mock_config_entry, wallbox_detail, session_detail
    )
    values = {
        key: WallboxSensor(coordinator, "123456", key, key).native_value
        for key in SESSION_KEYS
    }
    assert values["sessionEnd"] is None
    assert values["sessionTerminationReason"] is None
    assert values["sessionStatus"] == "pwm_charging"
    assert values["sessionEnergy"] == pytest.approx(12345.678)
    assert values["sessionDuration"] == pytest.approx(5400)


@pytest.mark.parametrize("session", [None, {}, "bad"])
def test_session_sensors_without_session(
    hass, mock_config_entry, wallbox_detail, session
) -> None:
    """Test wallboxes without a (valid) session report unknown values."""
    coordinator = make_session_coordinator(
        hass, mock_config_entry, wallbox_detail, session
    )
    for key in SESSION_KEYS:
        assert WallboxSensor(coordinator, "123456", key, key).native_value is None
    plain = make_coordinator(hass, mock_config_entry, wallbox_detail)
    assert WallboxSensor(plain, "123456", "sessionStart", "").native_value is None


def test_session_enum_unknown_values(
    hass, mock_config_entry, wallbox_detail, session_detail
) -> None:
    """Test unknown enum values and invalid numbers yield unknown states."""
    session_detail.update(
        status="SOMETHING_NEW",
        terminationReason="SOMETHING_NEW",
        startDate="bad",
        duration="bad",
        totalPrice="bad",
        tokenId=None,
    )
    coordinator = make_session_coordinator(
        hass, mock_config_entry, wallbox_detail, session_detail
    )
    for key in (
        "sessionStatus",
        "sessionTerminationReason",
        "sessionStart",
        "sessionDuration",
        "sessionTotalPrice",
        "sessionTokenId",
    ):
        assert WallboxSensor(coordinator, "123456", key, key).native_value is None


def test_session_timestamp_out_of_range(
    hass, mock_config_entry, wallbox_detail, session_detail
) -> None:
    """Test absurd timestamps do not raise but yield unknown values."""
    session_detail["endDate"] = 10**20
    coordinator = make_session_coordinator(
        hass, mock_config_entry, wallbox_detail, session_detail
    )
    assert WallboxSensor(coordinator, "123456", "sessionEnd", "").native_value is None


def test_pv_sensor_values(hass, mock_config_entry, wallbox_detail) -> None:
    """Test PV status and time left sensors on the system device."""
    coordinator = make_coordinator(hass, mock_config_entry, wallbox_detail)
    status = KebaPvSensor(coordinator, "pv_status")
    assert status.native_value == "boost"
    assert status.options == PV_STATUS_OPTIONS
    assert PV_STATUS_OPTIONS == [
        "none",
        "pre_charging",
        "optimizing",
        "x1_active",
        "boost",
    ]
    assert status.device_class == "enum"
    assert status.translation_key == "pv_status"
    assert status.unique_id == f"{mock_config_entry.entry_id}_pv_status"
    assert status._attr_device_info == system_device_info(mock_config_entry)
    time_left = KebaPvSensor(coordinator, "pv_time_left")
    assert time_left.native_value == 900
    assert time_left.device_class == "duration"
    assert time_left.native_unit_of_measurement == "s"
    assert time_left.suggested_unit_of_measurement == "min"
    assert time_left.unique_id == f"{mock_config_entry.entry_id}_pv_time_left"


@pytest.mark.parametrize(
    "pv_status",
    [None, "bad", {}, {"pvStatus": "PV_SOMETHING_NEW", "timeLeftSec": "bad"}],
)
def test_pv_sensors_unknown_values(
    hass, mock_config_entry, wallbox_detail, pv_status
) -> None:
    """Test missing, invalid or unknown PV data yields unknown states."""
    coordinator = make_coordinator(hass, mock_config_entry, wallbox_detail)
    coordinator.pv_status = pv_status
    assert KebaPvSensor(coordinator, "pv_status").native_value is None
    assert KebaPvSensor(coordinator, "pv_time_left").native_value is None


async def test_stop_boost_button(hass, mock_config_entry, wallbox_detail) -> None:
    """Test the stop boost button cancels the boost and refreshes."""
    from homeassistant.exceptions import HomeAssistantError

    from custom_components.integration_keba_rest_api.api import (
        KebaRestIntegrationApiClientError,
    )

    coordinator = make_coordinator(hass, mock_config_entry, wallbox_detail)
    client = MagicMock()
    client.async_stop_boost = AsyncMock()
    mock_config_entry.runtime_data = MagicMock(client=client)
    button = KebaBoostButton(coordinator)
    assert button.translation_key == "stop_boost"
    assert button.unique_id == f"{mock_config_entry.entry_id}_stop_boost_button"
    assert button._attr_device_info == system_device_info(mock_config_entry)
    await button.async_press()
    client.async_stop_boost.assert_awaited_once()
    coordinator.async_request_refresh.assert_awaited_once()

    client.async_stop_boost.side_effect = KebaRestIntegrationApiClientError("no")
    with pytest.raises(HomeAssistantError, match="Unable to stop the boost"):
        await button.async_press()


async def test_unlock_button(hass, mock_config_entry, wallbox_detail, mock_api) -> None:
    """Test the unlock button unlocks the cable of its wallbox and refreshes."""
    coordinator = make_coordinator(hass, mock_config_entry, wallbox_detail)
    mock_config_entry.runtime_data = MagicMock(client=mock_api)
    coordinator.config_entry = mock_config_entry
    coordinator.async_request_refresh = AsyncMock()

    button = WallboxActionButton(coordinator, "123456", action="unlock")
    assert button.translation_key == "unlock_cable"
    assert button.icon == "mdi:ev-plug-type2"
    assert button.unique_id == "wallbox_123456_unlock_button"
    await button.async_press()
    mock_api.async_unlock_wallbox.assert_awaited_once_with("123456")
    coordinator.async_request_refresh.assert_awaited_once()


async def test_unlock_button_error(
    hass, mock_config_entry, wallbox_detail, mock_api
) -> None:
    """Test a rejected unlock surfaces as a Home Assistant error."""
    from homeassistant.exceptions import HomeAssistantError

    from custom_components.integration_keba_rest_api.api import (
        KebaRestIntegrationApiClientError,
    )

    coordinator = make_coordinator(hass, mock_config_entry, wallbox_detail)
    mock_config_entry.runtime_data = MagicMock(client=mock_api)
    coordinator.config_entry = mock_config_entry
    coordinator.async_request_refresh = AsyncMock()
    mock_api.async_unlock_wallbox.side_effect = KebaRestIntegrationApiClientError(
        "Request REJECTED: Charging in progress"
    )
    button = WallboxActionButton(coordinator, "123456", action="unlock")
    with pytest.raises(HomeAssistantError, match="Unable to unlock the cable"):
        await button.async_press()
    coordinator.async_request_refresh.assert_not_awaited()
