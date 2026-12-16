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
from custom_components.integration_keba_rest_api.sensor import (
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
    ):
        sensor = WallboxSensor(coordinator, "123456", key, key)
        assert sensor.native_value == expected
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

    assert first._attr_device_info.identifiers == {(DOMAIN, "123456")}
    assert second._attr_device_info.identifiers == {(DOMAIN, "654321")}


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
    mock_config_entry.runtime_data = MagicMock(coordinator=coordinator)

    add_sensors = MagicMock()
    await async_setup_sensors(hass, mock_config_entry, add_sensors)
    assert len(add_sensors.call_args.args[0]) == 8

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
