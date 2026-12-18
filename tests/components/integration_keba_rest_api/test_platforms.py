"""Tests for KEBA sensor, binary sensor, and button platforms."""

from unittest.mock import AsyncMock, MagicMock

import pytest

from custom_components.integration_keba_rest_api.binary_sensor import (
    WallboxBinarySensor,
)
from custom_components.integration_keba_rest_api.binary_sensor import (
    async_setup_entry as async_setup_binary_sensors,
)
from custom_components.integration_keba_rest_api.button import WallboxActionButton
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
    KebaSystemInfoSensor,
    WallboxSensor,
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


def test_system_info_sensors_share_system_device(
    hass, mock_config_entry
) -> None:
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
    sensors = [
        KebaSystemInfoSensor(coordinator, key) for key in expected_values
    ]
    expected_device_info = system_device_info(
        mock_config_entry, "29547280", "2.1.0"
    )
    for sensor, (key, value) in zip(sensors, expected_values.items(), strict=True):
        assert sensor.unique_id == f"{mock_config_entry.entry_id}_{key}"
        assert sensor.native_value == value
        assert sensor._attr_entity_category == "diagnostic"
        assert sensor._attr_device_info == expected_device_info
    assert expected_device_info.identifiers == {
        (DOMAIN, mock_config_entry.entry_id)
    }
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
    assert len(entities) == 13
    system_entities = [
        entity for entity in entities if isinstance(entity, KebaSystemInfoSensor)
    ]
    assert len(system_entities) == 4
    expected_system_device_info = system_device_info(
        mock_config_entry, None, "1.2.3"
    )
    assert all(
        entity._attr_device_info == expected_system_device_info
        for entity in system_entities
    )

    add_binary = MagicMock()
    await async_setup_binary_sensors(hass, mock_config_entry, add_binary)
    assert len(add_binary.call_args.args[0]) == 2

    add_buttons = MagicMock()
    await async_setup_buttons(hass, mock_config_entry, add_buttons)
    assert len(add_buttons.call_args.args[0]) == 3

    listeners = [call.args[0] for call in coordinator.async_add_listener.call_args_list]
    coordinator.data["654321"] = dict(wallbox_detail)
    for listener in listeners:
        listener()

    assert add_sensors.call_count == 2
    assert add_binary.call_count == 2
    assert add_buttons.call_count == 2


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

    assert len(add_entities.call_args.args[0]) == 9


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
