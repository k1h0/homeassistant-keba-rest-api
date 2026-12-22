"""Tests for the station max charging current number and clear button."""

from unittest.mock import AsyncMock, MagicMock

import pytest
from homeassistant.exceptions import HomeAssistantError

from custom_components.integration_keba_rest_api.api import (
    KebaRestIntegrationApiClientError,
)
from custom_components.integration_keba_rest_api.button import (
    KebaClearCurrentLimitButton,
)
from custom_components.integration_keba_rest_api.entity import system_device_info
from custom_components.integration_keba_rest_api.number import (
    KebaMaxCurrentNumber,
)
from custom_components.integration_keba_rest_api.number import (
    async_setup_entry as async_setup_numbers,
)

ALL_DAY_PROFILE = {
    "name": "CPMP0",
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


def make_coordinator(hass, mock_config_entry, wallbox_detail, mock_api):
    """Create a coordinator-like object with a mocked client."""
    coordinator = MagicMock()
    coordinator.hass = hass
    coordinator.config_entry = mock_config_entry
    coordinator.data = {"123456": wallbox_detail}
    coordinator.async_request_refresh = AsyncMock()
    coordinator.max_current_profile = dict(ALL_DAY_PROFILE)
    coordinator.ocpp_status = "STOPPED"
    mock_config_entry.runtime_data = MagicMock(client=mock_api, coordinator=coordinator)
    return coordinator


async def test_number_setup(hass, mock_config_entry, wallbox_detail, mock_api) -> None:
    """Test one number entity is created on the KEBA System device."""
    make_coordinator(hass, mock_config_entry, wallbox_detail, mock_api)
    add = MagicMock()
    await async_setup_numbers(hass, mock_config_entry, add)
    entities = add.call_args.args[0]
    assert len(entities) == 1
    number = entities[0]
    assert isinstance(number, KebaMaxCurrentNumber)
    assert number.translation_key == "max_charging_current"
    assert number.unique_id == f"{mock_config_entry.entry_id}_max_charging_current"
    assert number._attr_device_info == system_device_info(mock_config_entry)


async def test_number_value_and_set(
    hass, mock_config_entry, wallbox_detail, mock_api
) -> None:
    """Test the number shows the limit in A, sets whole A and refreshes."""
    coordinator = make_coordinator(hass, mock_config_entry, wallbox_detail, mock_api)
    number = KebaMaxCurrentNumber(coordinator)
    assert number.native_value == 16.0
    assert number.native_min_value == 6
    assert number.native_max_value == 16
    assert number.native_step == 1
    assert number.native_unit_of_measurement == "A"

    await number.async_set_native_value(10.0)
    mock_api.async_set_max_current.assert_awaited_once_with(10)
    coordinator.async_request_refresh.assert_awaited_once()

    coordinator.max_current_profile = None
    assert number.native_value is None
    await number.async_set_native_value(12.0)
    mock_api.async_set_max_current.assert_awaited_with(12)


@pytest.mark.parametrize(
    ("ocpp_status", "profile", "match"),
    [
        ("ONLINE", ALL_DAY_PROFILE, "OCPP backend"),
        (None, None, "OCPP status"),
        ("STOPPED", {**ALL_DAY_PROFILE, "ocppId": "7"}, "set by"),
        (
            "STOPPED",
            {"name": "CPMP0", "items": ALL_DAY_PROFILE["items"] * 2},
            "time schedule",
        ),
    ],
)
async def test_number_set_blocked(
    hass, mock_config_entry, wallbox_detail, mock_api, ocpp_status, profile, match
) -> None:
    """Test OCPP management and schedules block writing without a request."""
    coordinator = make_coordinator(hass, mock_config_entry, wallbox_detail, mock_api)
    coordinator.ocpp_status = ocpp_status
    coordinator.max_current_profile = profile
    number = KebaMaxCurrentNumber(coordinator)
    with pytest.raises(HomeAssistantError, match=match):
        await number.async_set_native_value(10.0)
    mock_api.async_set_max_current.assert_not_awaited()
    coordinator.async_request_refresh.assert_not_awaited()


async def test_number_set_api_error(
    hass, mock_config_entry, wallbox_detail, mock_api
) -> None:
    """Test a rejected write surfaces as a Home Assistant error."""
    coordinator = make_coordinator(hass, mock_config_entry, wallbox_detail, mock_api)
    mock_api.async_set_max_current.side_effect = KebaRestIntegrationApiClientError(
        "Request REJECTED: Invalid profile"
    )
    number = KebaMaxCurrentNumber(coordinator)
    with pytest.raises(HomeAssistantError, match="Invalid profile"):
        await number.async_set_native_value(10.0)
    coordinator.async_request_refresh.assert_not_awaited()


async def test_clear_button(hass, mock_config_entry, wallbox_detail, mock_api) -> None:
    """Test the clear button deletes the profile by name and refreshes."""
    coordinator = make_coordinator(hass, mock_config_entry, wallbox_detail, mock_api)
    button = KebaClearCurrentLimitButton(coordinator)
    assert button.translation_key == "clear_current_limit"
    assert button.unique_id == (
        f"{mock_config_entry.entry_id}_clear_current_limit_button"
    )
    assert button._attr_device_info == system_device_info(mock_config_entry)
    await button.async_press()
    mock_api.async_delete_profile.assert_awaited_once_with("CPMP0")
    coordinator.async_request_refresh.assert_awaited_once()

    coordinator.max_current_profile = None
    await button.async_press()
    mock_api.async_delete_profile.assert_awaited_once()
    assert coordinator.async_request_refresh.await_count == 2


@pytest.mark.parametrize(
    ("ocpp_status", "profile", "match"),
    [
        ("PENDING", ALL_DAY_PROFILE, "OCPP backend"),
        ("STOPPED", {**ALL_DAY_PROFILE, "ocppId": "7"}, "set by"),
        ("STOPPED", {**ALL_DAY_PROFILE, "name": None}, "no name"),
    ],
)
async def test_clear_button_blocked(
    hass, mock_config_entry, wallbox_detail, mock_api, ocpp_status, profile, match
) -> None:
    """Test clearing is refused under OCPP management or without a name."""
    coordinator = make_coordinator(hass, mock_config_entry, wallbox_detail, mock_api)
    coordinator.ocpp_status = ocpp_status
    coordinator.max_current_profile = profile
    button = KebaClearCurrentLimitButton(coordinator)
    with pytest.raises(HomeAssistantError, match=match):
        await button.async_press()
    mock_api.async_delete_profile.assert_not_awaited()


async def test_clear_button_api_error(
    hass, mock_config_entry, wallbox_detail, mock_api
) -> None:
    """Test a failed delete surfaces as a Home Assistant error."""
    coordinator = make_coordinator(hass, mock_config_entry, wallbox_detail, mock_api)
    mock_api.async_delete_profile.side_effect = KebaRestIntegrationApiClientError("404")
    button = KebaClearCurrentLimitButton(coordinator)
    with pytest.raises(HomeAssistantError, match="Unable to clear"):
        await button.async_press()
