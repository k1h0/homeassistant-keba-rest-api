"""KebaEntity class."""

from __future__ import annotations

from typing import TYPE_CHECKING

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import ATTRIBUTION, DOMAIN
from .coordinator import KebaDataUpdateCoordinator

if TYPE_CHECKING:
    from .data import KebaRestIntegrationConfigEntry


def system_device_info(
    entry: KebaRestIntegrationConfigEntry,
    serial_number: str | None = None,
    sw_version: str | None = None,
) -> DeviceInfo:
    """Return shared device information for the KEBA system."""
    return DeviceInfo(
        identifiers={(DOMAIN, entry.entry_id)},
        name="KEBA System",
        manufacturer="KEBA",
        serial_number=serial_number,
        sw_version=sw_version,
    )


def wallbox_device_info(
    coordinator: KebaDataUpdateCoordinator, serial: str
) -> DeviceInfo:
    """Return device information for one wallbox."""
    wallbox = coordinator.data.get(serial, {})
    model = wallbox.get("model") if isinstance(wallbox, dict) else None
    sw_version = wallbox.get("firmwareVersion") if isinstance(wallbox, dict) else None
    return DeviceInfo(
        identifiers={(DOMAIN, serial)},
        name=f"Wallbox {serial}",
        manufacturer="KEBA",
        model=model if isinstance(model, str) else None,
        serial_number=serial,
        sw_version=sw_version if isinstance(sw_version, str) else None,
    )


class KebaRestIntegrationEntity(CoordinatorEntity[KebaDataUpdateCoordinator]):
    """KebaEntity class."""

    _attr_has_entity_name = True
    _attr_attribution = ATTRIBUTION

    def __init__(self, coordinator: KebaDataUpdateCoordinator) -> None:
        """Initialize."""
        super().__init__(coordinator)
        self._attr_unique_id = coordinator.config_entry.entry_id
        self._attr_device_info = system_device_info(coordinator.config_entry)
