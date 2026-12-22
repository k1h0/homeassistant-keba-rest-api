"""Tests for the station price sensor and the wallbox availability switch."""

from unittest.mock import AsyncMock, MagicMock

import pytest
from homeassistant.exceptions import HomeAssistantError

from custom_components.integration_keba_rest_api.api import (
    KebaRestIntegrationApiClientError,
)
from custom_components.integration_keba_rest_api.entity import (
    system_device_info,
    wallbox_device_info,
)
from custom_components.integration_keba_rest_api.sensor import KebaPriceSensor
from custom_components.integration_keba_rest_api.switch import (
    KebaAvailabilitySwitch,
)
from custom_components.integration_keba_rest_api.switch import (
    async_setup_entry as async_setup_switches,
)


def make_coordinator(hass, mock_config_entry, wallbox_detail, mock_api):
    """Create a coordinator-like object with a mocked client."""
    coordinator = MagicMock()
    coordinator.hass = hass
    coordinator.config_entry = mock_config_entry
    coordinator.data = {"123456": dict(wallbox_detail)}
    coordinator.async_request_refresh = AsyncMock()
    coordinator.async_add_listener = MagicMock()
    coordinator.ocpp_status = "STOPPED"
    coordinator.price_per_kwh = 0.234
    mock_config_entry.runtime_data = MagicMock(client=mock_api, coordinator=coordinator)
    return coordinator


async def test_price_sensor(hass, mock_config_entry, wallbox_detail, mock_api) -> None:
    """Test the price sensor shows the price in the HA currency per kWh."""
    hass.config.currency = "EUR"
    coordinator = make_coordinator(hass, mock_config_entry, wallbox_detail, mock_api)
    sensor = KebaPriceSensor(coordinator)
    assert sensor.translation_key == "price_per_kwh"
    assert sensor.unique_id == f"{mock_config_entry.entry_id}_price_per_kwh"
    assert sensor.native_unit_of_measurement == "EUR/kWh"
    assert sensor._attr_device_info == system_device_info(mock_config_entry)
    assert sensor.native_value == 0.234
    coordinator.price_per_kwh = None
    assert sensor.native_value is None


async def test_availability_switch_setup(
    hass, mock_config_entry, wallbox_detail, mock_api
) -> None:
    """Test one switch per wallbox, also for wallboxes discovered later."""
    coordinator = make_coordinator(hass, mock_config_entry, wallbox_detail, mock_api)
    add = MagicMock()
    await async_setup_switches(hass, mock_config_entry, add)
    entities = add.call_args.args[0]
    assert len(entities) == 1
    switch = entities[0]
    assert switch.translation_key == "available"
    assert switch.unique_id == "wallbox_123456_availability"
    assert switch._attr_device_info == wallbox_device_info(coordinator, "123456")

    listener = coordinator.async_add_listener.call_args.args[0]
    listener()
    assert add.call_count == 1
    coordinator.data["654321"] = dict(wallbox_detail)
    listener()
    assert add.call_count == 2
    assert [e.unique_id for e in add.call_args.args[0]] == [
        "wallbox_654321_availability"
    ]


@pytest.mark.parametrize(
    ("state", "expected"),
    [
        ("IDLE", True),
        ("CHARGING", True),
        ("OFFLINE", True),
        ("UNAVAILABLE", False),
        (None, None),
        (5, None),
    ],
)
async def test_availability_switch_state(
    hass, mock_config_entry, wallbox_detail, mock_api, state, expected
) -> None:
    """Test the switch is off only while the wallbox is UNAVAILABLE."""
    coordinator = make_coordinator(hass, mock_config_entry, wallbox_detail, mock_api)
    coordinator.data["123456"]["state"] = state
    assert KebaAvailabilitySwitch(coordinator, "123456").is_on is expected
    coordinator.data = {}
    assert KebaAvailabilitySwitch(coordinator, "123456").is_on is None


async def test_availability_switch_turn(
    hass, mock_config_entry, wallbox_detail, mock_api
) -> None:
    """Test turning on and off changes availability and refreshes."""
    coordinator = make_coordinator(hass, mock_config_entry, wallbox_detail, mock_api)
    switch = KebaAvailabilitySwitch(coordinator, "123456")
    await switch.async_turn_off()
    mock_api.async_set_availability.assert_awaited_once_with("123456", available=False)
    await switch.async_turn_on()
    mock_api.async_set_availability.assert_awaited_with("123456", available=True)
    assert coordinator.async_request_refresh.await_count == 2


@pytest.mark.parametrize(
    ("ocpp_status", "match"), [("ONLINE", "OCPP backend"), (None, "OCPP status")]
)
async def test_availability_switch_blocked(
    hass, mock_config_entry, wallbox_detail, mock_api, ocpp_status, match
) -> None:
    """Test an OCPP backend or an unknown OCPP status blocks switching."""
    coordinator = make_coordinator(hass, mock_config_entry, wallbox_detail, mock_api)
    coordinator.ocpp_status = ocpp_status
    switch = KebaAvailabilitySwitch(coordinator, "123456")
    for action in (switch.async_turn_on, switch.async_turn_off):
        with pytest.raises(HomeAssistantError, match=match):
            await action()
    mock_api.async_set_availability.assert_not_awaited()
    coordinator.async_request_refresh.assert_not_awaited()


async def test_availability_switch_api_error(
    hass, mock_config_entry, wallbox_detail, mock_api
) -> None:
    """Test a rejected change surfaces as a Home Assistant error."""
    coordinator = make_coordinator(hass, mock_config_entry, wallbox_detail, mock_api)
    mock_api.async_set_availability.side_effect = KebaRestIntegrationApiClientError(
        "Request REJECTED: Session active"
    )
    switch = KebaAvailabilitySwitch(coordinator, "123456")
    with pytest.raises(HomeAssistantError, match="Session active"):
        await switch.async_turn_off()
    coordinator.async_request_refresh.assert_not_awaited()
