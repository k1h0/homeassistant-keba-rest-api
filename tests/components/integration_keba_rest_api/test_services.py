"""Tests for KEBA wallbox services."""

from unittest.mock import AsyncMock, MagicMock

import pytest
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import device_registry as dr
from pytest_homeassistant.common import MockConfigEntry

from custom_components.integration_keba_rest_api import async_setup
from custom_components.integration_keba_rest_api.api import (
    KebaRestIntegrationApiClientError,
)
from custom_components.integration_keba_rest_api.const import DOMAIN
from custom_components.integration_keba_rest_api.services import (
    _as_list,
    _resolve_device_target,
    _resolve_entry_target,
)


def make_device(hass, mock_config_entry) -> str:
    """Create a wallbox device linked to a config entry."""
    mock_config_entry.add_to_hass(hass)
    registry = dr.async_get(hass)
    device = registry.async_get_or_create(
        config_entry_id=mock_config_entry.entry_id,
        identifiers={(DOMAIN, "123456")},
        name="Wallbox 123456",
    )
    mock_config_entry.runtime_data = MagicMock()
    mock_config_entry.runtime_data.coordinator = MagicMock()
    mock_config_entry.runtime_data.client = MagicMock()
    return device.id


def test_as_list() -> None:
    """Test service target list normalization."""
    assert _as_list(None) == []
    assert _as_list("123") == ["123"]
    assert _as_list(["1", 2]) == ["1", "2"]


async def test_resolve_device_target(hass, mock_config_entry) -> None:
    """Test target resolution from a device registry entry."""
    device_id = make_device(hass, mock_config_entry)
    call = MagicMock()
    call.data = {"device_id": device_id}
    entry, serial = _resolve_device_target(hass, call)
    assert entry is mock_config_entry
    assert serial == "123456"


@pytest.mark.parametrize(
    ("data", "message"),
    [
        ({}, "No wallbox selected"),
        ({"target": {"device_id": []}}, "No wallbox selected"),
        ({"device_id": "missing"}, "Selected wallbox device was not found"),
    ],
)
async def test_resolve_device_errors(hass, data, message) -> None:
    """Test target resolution error paths."""
    call = MagicMock()
    call.data = data
    with pytest.raises(ServiceValidationError, match=message):
        _resolve_device_target(hass, call)


async def test_service_calls(hass, mock_config_entry, mock_api) -> None:
    """Test registered services execute against the selected wallbox."""
    await async_setup(hass, {})
    await async_setup(hass, {})
    device_id = make_device(hass, mock_config_entry)
    mock_config_entry.runtime_data.client = mock_api
    mock_config_entry.runtime_data.coordinator.async_request_refresh = AsyncMock()

    await hass.services.async_call(
        DOMAIN,
        "fetch_data",
        {"device_id": device_id},
        blocking=True,
    )
    await hass.services.async_call(
        DOMAIN,
        "start_charging",
        {"device_id": device_id},
        blocking=True,
    )
    await hass.services.async_call(
        DOMAIN,
        "stop_charging",
        {"device_id": device_id},
        blocking=True,
    )
    mock_api.async_set_wallbox_start_charging.assert_awaited_once_with(
        "123456", token_id=None
    )
    mock_api.async_set_wallbox_stop_charging.assert_awaited_once_with("123456")


async def test_resolve_device_no_loaded_entry(hass) -> None:
    """Test device resolution rejects devices without loaded entries."""
    other_entry = MockConfigEntry(domain="other", data={})
    other_entry.add_to_hass(hass)
    registry = dr.async_get(hass)
    device = registry.async_get_or_create(
        config_entry_id=other_entry.entry_id,
        identifiers={(DOMAIN, "123456")},
        name="Wallbox",
    )
    call = MagicMock()
    call.data = {"device_id": device.id}
    with pytest.raises(ServiceValidationError, match="No loaded config entry"):
        _resolve_device_target(hass, call)


async def test_resolve_device_not_linked(hass, mock_config_entry) -> None:
    """Test device resolution rejects devices outside loaded integration entries."""
    mock_config_entry.add_to_hass(hass)
    mock_config_entry.runtime_data = MagicMock()
    other_entry = MockConfigEntry(domain=DOMAIN, data={})
    other_entry.add_to_hass(hass)
    registry = dr.async_get(hass)
    device = registry.async_get_or_create(
        config_entry_id=other_entry.entry_id,
        identifiers={(DOMAIN, "123456")},
        name="Wallbox",
    )
    call = MagicMock()
    call.data = {"device_id": device.id}
    with pytest.raises(ServiceValidationError, match="not linked"):
        _resolve_device_target(hass, call)


async def test_resolve_device_missing_serial(hass, mock_config_entry) -> None:
    """Test device resolution rejects devices without wallbox identifiers."""
    mock_config_entry.add_to_hass(hass)
    mock_config_entry.runtime_data = MagicMock()
    registry = dr.async_get(hass)
    device = registry.async_get_or_create(
        config_entry_id=mock_config_entry.entry_id,
        identifiers={("other", "123")},
        name="Other device",
    )
    call = MagicMock()
    call.data = {"device_id": device.id}
    with pytest.raises(ServiceValidationError, match="serial number"):
        _resolve_device_target(hass, call)


@pytest.mark.parametrize(
    ("service", "method"),
    [
        ("start_charging", "async_set_wallbox_start_charging"),
        ("stop_charging", "async_set_wallbox_stop_charging"),
    ],
)
async def test_service_api_errors(
    hass,
    mock_config_entry,
    mock_api,
    service,
    method,
) -> None:
    """Test charging services raise Home Assistant errors for API failures."""
    await async_setup(hass, {})
    device_id = make_device(hass, mock_config_entry)
    mock_config_entry.runtime_data.client = mock_api
    getattr(mock_api, method).side_effect = KebaRestIntegrationApiClientError("down")

    with pytest.raises(HomeAssistantError, match="Unable to"):
        await hass.services.async_call(
            DOMAIN,
            service,
            {"device_id": device_id},
            blocking=True,
        )


@pytest.mark.parametrize(
    ("service", "message"),
    [
        ("fetch_data", "Unable to fetch"),
        ("start_charging", "Unable to refresh.*starting"),
        ("stop_charging", "Unable to refresh.*stopping"),
    ],
)
async def test_service_refresh_error(
    hass,
    mock_config_entry,
    mock_api,
    service,
    message,
) -> None:
    """Test services report a failed coordinator refresh."""
    await async_setup(hass, {})
    device_id = make_device(hass, mock_config_entry)
    mock_config_entry.runtime_data.client = mock_api
    mock_config_entry.runtime_data.coordinator.async_request_refresh = AsyncMock()
    mock_config_entry.runtime_data.coordinator.last_update_success = False

    with pytest.raises(HomeAssistantError, match=message):
        await hass.services.async_call(
            DOMAIN,
            service,
            {"device_id": device_id},
            blocking=True,
        )


def make_system_device(hass, mock_config_entry) -> str:
    """Create the KEBA System device (identified by the entry ID)."""
    mock_config_entry.add_to_hass(hass)
    registry = dr.async_get(hass)
    device = registry.async_get_or_create(
        config_entry_id=mock_config_entry.entry_id,
        identifiers={(DOMAIN, mock_config_entry.entry_id)},
        name="KEBA System",
    )
    mock_config_entry.runtime_data = MagicMock()
    mock_config_entry.runtime_data.coordinator = MagicMock()
    mock_config_entry.runtime_data.coordinator.async_request_refresh = AsyncMock()
    return device.id


async def test_resolve_entry_target_system_device(hass, mock_config_entry) -> None:
    """Test station-wide actions accept the system device, charging ones not."""
    device_id = make_system_device(hass, mock_config_entry)
    call = MagicMock()
    call.data = {"device_id": device_id}
    assert _resolve_entry_target(hass, call) is mock_config_entry
    with pytest.raises(ServiceValidationError, match="serial number"):
        _resolve_device_target(hass, call)


async def test_boost_services(hass, mock_config_entry, mock_api) -> None:
    """Test start_boost sends seconds and stop_boost cancels, both refresh."""
    await async_setup(hass, {})
    device_id = make_system_device(hass, mock_config_entry)
    mock_config_entry.runtime_data.client = mock_api

    await hass.services.async_call(
        DOMAIN,
        "start_boost",
        {"device_id": device_id, "duration": {"hours": 1, "minutes": 30}},
        blocking=True,
    )
    mock_api.async_start_boost.assert_awaited_once_with(5400)
    await hass.services.async_call(
        DOMAIN,
        "start_boost",
        {"device_id": device_id, "duration": "00:10:00"},
        blocking=True,
    )
    mock_api.async_start_boost.assert_awaited_with(600)
    await hass.services.async_call(
        DOMAIN, "stop_boost", {"device_id": device_id}, blocking=True
    )
    mock_api.async_stop_boost.assert_awaited_once()
    refresh = mock_config_entry.runtime_data.coordinator.async_request_refresh
    assert refresh.await_count == 3


@pytest.mark.parametrize("duration", [None, 0, "00:00:00", {"minutes": -5}, "bad"])
async def test_start_boost_service_invalid_duration(
    hass, mock_config_entry, mock_api, duration
) -> None:
    """Test a missing, zero, negative or invalid duration sends no request."""
    await async_setup(hass, {})
    device_id = make_system_device(hass, mock_config_entry)
    mock_config_entry.runtime_data.client = mock_api
    data = {"device_id": device_id}
    if duration is not None:
        data["duration"] = duration
    with pytest.raises(ServiceValidationError, match="duration"):
        await hass.services.async_call(DOMAIN, "start_boost", data, blocking=True)
    mock_api.async_start_boost.assert_not_awaited()


@pytest.mark.parametrize(
    ("service", "method", "data"),
    [
        ("start_boost", "async_start_boost", {"duration": 600}),
        ("stop_boost", "async_stop_boost", {}),
    ],
)
async def test_start_boost_service_errors(
    hass, mock_config_entry, mock_api, service, method, data
) -> None:
    """Test API errors and failed refreshes surface as Home Assistant errors."""
    await async_setup(hass, {})
    device_id = make_system_device(hass, mock_config_entry)
    mock_config_entry.runtime_data.client = mock_api
    getattr(mock_api, method).side_effect = KebaRestIntegrationApiClientError(
        "Request REJECTED: PV disabled"
    )
    with pytest.raises(HomeAssistantError, match="PV disabled"):
        await hass.services.async_call(
            DOMAIN, service, {"device_id": device_id, **data}, blocking=True
        )

    getattr(mock_api, method).side_effect = None
    mock_config_entry.runtime_data.coordinator.last_update_success = False
    with pytest.raises(HomeAssistantError, match="Unable to refresh"):
        await hass.services.async_call(
            DOMAIN, service, {"device_id": device_id, **data}, blocking=True
        )


@pytest.mark.parametrize(
    ("token_id", "expected"),
    [("A2D80F8E", "A2D80F8E"), ("  A2D80F8E ", "A2D80F8E"), ("", None), ("   ", None)],
)
async def test_start_charging_service_token_id(
    hass, mock_config_entry, mock_api, token_id, expected
) -> None:
    """Test start_charging passes a trimmed token id and ignores empty input."""
    await async_setup(hass, {})
    device_id = make_device(hass, mock_config_entry)
    mock_config_entry.runtime_data.client = mock_api
    mock_config_entry.runtime_data.coordinator.async_request_refresh = AsyncMock()
    await hass.services.async_call(
        DOMAIN,
        "start_charging",
        {"device_id": device_id, "token_id": token_id},
        blocking=True,
    )
    mock_api.async_set_wallbox_start_charging.assert_awaited_once_with(
        "123456", token_id=expected
    )


@pytest.mark.parametrize(("phases", "expected"), [("1", 1), ("3", 3), (3, 3)])
async def test_set_phases_service(
    hass, mock_config_entry, mock_api, phases, expected
) -> None:
    """Test set_phases sends the phase count to the selected wallbox."""
    await async_setup(hass, {})
    device_id = make_device(hass, mock_config_entry)
    mock_config_entry.runtime_data.client = mock_api
    mock_config_entry.runtime_data.coordinator.async_request_refresh = AsyncMock()
    await hass.services.async_call(
        DOMAIN, "set_phases", {"device_id": device_id, "phases": phases}, blocking=True
    )
    mock_api.async_set_phases.assert_awaited_once_with("123456", expected)
    refresh = mock_config_entry.runtime_data.coordinator.async_request_refresh
    refresh.assert_awaited_once()


@pytest.mark.parametrize("phases", [None, "2", 0, "three", "", 1.5])
async def test_set_phases_service_invalid(
    hass, mock_config_entry, mock_api, phases
) -> None:
    """Test unsupported phase counts send no request."""
    await async_setup(hass, {})
    device_id = make_device(hass, mock_config_entry)
    mock_config_entry.runtime_data.client = mock_api
    data = {"device_id": device_id}
    if phases is not None:
        data["phases"] = phases
    with pytest.raises(ServiceValidationError, match="1 or 3 phases"):
        await hass.services.async_call(DOMAIN, "set_phases", data, blocking=True)
    mock_api.async_set_phases.assert_not_awaited()


async def test_set_phases_service_errors(hass, mock_config_entry, mock_api) -> None:
    """Test phase toggle API errors and failed refreshes surface as errors."""
    await async_setup(hass, {})
    device_id = make_device(hass, mock_config_entry)
    mock_config_entry.runtime_data.client = mock_api
    mock_config_entry.runtime_data.coordinator.async_request_refresh = AsyncMock()
    mock_api.async_set_phases.side_effect = KebaRestIntegrationApiClientError(
        "Phase switching is not supported by this wallbox."
    )
    data = {"device_id": device_id, "phases": "1"}
    with pytest.raises(HomeAssistantError, match="not supported"):
        await hass.services.async_call(DOMAIN, "set_phases", data, blocking=True)

    mock_api.async_set_phases.side_effect = None
    mock_config_entry.runtime_data.coordinator.last_update_success = False
    with pytest.raises(HomeAssistantError, match="Unable to refresh"):
        await hass.services.async_call(DOMAIN, "set_phases", data, blocking=True)
