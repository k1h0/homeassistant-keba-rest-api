"""Sensor platform for integration_keba_rest_api."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

from homeassistant.components.sensor import (  # type: ignore[import]
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (  # type: ignore[import]
    EntityCategory,
    UnitOfElectricCurrent,
    UnitOfEnergy,
    UnitOfPower,
    UnitOfTemperature,
)
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .coordinator import KebaUpdateCoordinator
from .data import KebaUpdateState
from .entity import KebaRestIntegrationEntity, system_device_info, wallbox_device_info

if TYPE_CHECKING:  # isort: skip
    from homeassistant.core import HomeAssistant  # type: ignore[import]
    from homeassistant.helpers.entity_platform import (
        AddEntitiesCallback,  # type: ignore[import]
    )

    from .coordinator import KebaDataUpdateCoordinator
    from .data import KebaRestIntegrationConfigEntry

PARALLEL_UPDATES = 0

ENTITY_DESCRIPTIONS = (
    SensorEntityDescription(
        key="integration_keba_rest_api",
        name="Integration Sensor",
        icon="mdi:format-quote-close",
    ),
)


SENSOR_DEFINITIONS: dict[str, SensorEntityDescription] = {
    "state": SensorEntityDescription(
        key="state",
        name="State",
    ),
    "maxPhases": SensorEntityDescription(
        key="maxPhases",
        name="Max Phases",
        state_class=SensorStateClass.MEASUREMENT,
    ),
    "maxCurrent": SensorEntityDescription(
        key="maxCurrent",
        name="Max Current",
        device_class=SensorDeviceClass.CURRENT,
        native_unit_of_measurement=UnitOfElectricCurrent.AMPERE,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    "phasesUsed": SensorEntityDescription(
        key="phasesUsed",
        name="Phases Used",
    ),
    "meterValue": SensorEntityDescription(
        key="meterValue",
        name="Meter Value",
        device_class=SensorDeviceClass.ENERGY,
        native_unit_of_measurement=UnitOfEnergy.WATT_HOUR,
        suggested_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        suggested_display_precision=3,
        state_class=SensorStateClass.TOTAL_INCREASING,
    ),
    "totalActivePower": SensorEntityDescription(
        key="totalActivePower",
        name="Total Active Power",
        device_class=SensorDeviceClass.POWER,
        native_unit_of_measurement=UnitOfPower.WATT,
        suggested_unit_of_measurement=UnitOfPower.KILO_WATT,
        suggested_display_precision=1,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    "currentOffered": SensorEntityDescription(
        key="currentOffered",
        name="Current Offered",
        device_class=SensorDeviceClass.CURRENT,
        native_unit_of_measurement=UnitOfElectricCurrent.AMPERE,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    "temperature": SensorEntityDescription(
        key="temperature",
        name="Temperature",
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    "firmware_version": SensorEntityDescription(
        key="firmware_version",
        name=None,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
}

SYSTEM_INFO_KEYS = (
    "api_version",
    "package_version",
    "serial_number",
    "api_changelog",
)

_SYSTEM_INFO_FIELDS = {
    "api_version": "api_version",
    "package_version": "installed_version",
    "serial_number": "api_device_serial_number",
}
_CHANGELOG_VERSION_PATTERN = re.compile(
    r"(?m)^##\s+v?(\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.-]+)?)\s*$"
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: KebaRestIntegrationConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the sensor platform."""
    del hass
    coordinator = entry.runtime_data.coordinator
    # ensure initial refresh already passiert (wenn nicht an anderer Stelle gemacht)
    await coordinator.async_config_entry_first_refresh()

    # Create sensors per wallbox serial using typed descriptions
    entities: list[WallboxSensor | KebaSystemInfoSensor] = [
        WallboxSensor(
            coordinator,
            serial,
            descr.key,
            str(descr.name or ""),
        )
        for serial in coordinator.data
        for descr in SENSOR_DEFINITIONS.values()
    ]
    update_coordinator = entry.runtime_data.update_coordinator
    if update_coordinator is not None:
        entities.extend(
            KebaSystemInfoSensor(update_coordinator, key) for key in SYSTEM_INFO_KEYS
        )

    async_add_entities(entities)
    # Listen for new wallboxes and add sensors dynamically
    known = set(coordinator.data)

    def _update_entities() -> None:
        """Add new sensors when new wallboxes are discovered."""
        nonlocal known
        current = set(coordinator.data)
        added = current - known
        if added:
            new_entities = [
                WallboxSensor(
                    coordinator,
                    serial,
                    descr.key,
                    str(descr.name or ""),
                )
                for serial in added
                for descr in SENSOR_DEFINITIONS.values()
            ]
            async_add_entities(new_entities)
            known = current

    coordinator.async_add_listener(_update_entities)


def _safe_get_meter_value(wb: dict, path: str) -> Any | None:
    """Return a value from the nested `meter` object or None if unavailable."""
    meter = wb.get("meter") or {}
    return meter.get(path)


def _safe_mul(value: Any | None, multiplier: float) -> Any | None:
    """
    Multiply a value by multiplier.

    Returns None if the value is missing or cannot be converted to a number.
    """
    if value is None:
        return None
    try:
        return float(value) * multiplier
    except (TypeError, ValueError):
        return None


class WallboxSensor(KebaRestIntegrationEntity, SensorEntity):
    """Sensor for a single Wallbox metric."""

    def __init__(
        self,
        coordinator: KebaDataUpdateCoordinator,
        serial: str,
        key: str,
        name: str,
    ) -> None:
        """Initialize a WallboxSensor for the given serial and metric."""
        super().__init__(coordinator)
        self.serial = serial
        self.key = key
        if key == "firmware_version":
            self._attr_translation_key = key
            self._attr_entity_category = EntityCategory.DIAGNOSTIC
        else:
            self._attr_name = name
        self._attr_unique_id = f"wallbox_{serial}_{key}"

        # Apply device-specific metadata from our definitions when available
        descr = SENSOR_DEFINITIONS.get(key)
        if descr is not None:
            if getattr(descr, "native_unit_of_measurement", None) is not None:
                self._attr_native_unit_of_measurement = descr.native_unit_of_measurement
            if getattr(descr, "suggested_unit_of_measurement", None) is not None:
                self.suggested_unit_of_measurement = descr.suggested_unit_of_measurement
            if getattr(descr, "suggested_display_precision", None) is not None:
                self.suggested_display_precision = descr.suggested_display_precision
            if getattr(descr, "device_class", None) is not None:
                self._attr_device_class = descr.device_class
            if getattr(descr, "state_class", None) is not None:
                self._attr_state_class = descr.state_class

        self._attr_device_info = wallbox_device_info(coordinator, serial)

    @property
    def native_value(self) -> Any | None:
        """Return the sensor value for the associated wallbox metric."""
        wb = self.coordinator.data.get(self.serial)
        if not wb:
            return None

        mapping = {
            "state": lambda s: s.get("state"),
            "vehiclePlugged": lambda s: bool(s.get("vehiclePlugged")),
            "sessionActive": lambda s: bool(s.get("sessionActive")),
            "maxPhases": lambda s: s.get("maxPhases"),
            "maxCurrent": lambda s: _safe_mul(s.get("maxCurrent"), 0.001),
            "phasesUsed": lambda s: s.get("phasesUsed") or s.get("phaseUsed"),
            "meterValue": lambda s: _safe_mul(
                _safe_get_meter_value(s, "meterValue"), 0.001
            ),
            "totalActivePower": lambda s: _safe_mul(
                _safe_get_meter_value(s, "totalActivePower"), 0.001
            ),
            "currentOffered": lambda s: _safe_mul(
                _safe_get_meter_value(s, "currentOffered"), 0.001
            ),
            "temperature": lambda s: _safe_mul(
                _safe_get_meter_value(s, "temperature"), 0.01
            ),
            "firmware_version": lambda s: s.get("firmwareVersion"),
        }

        func = mapping.get(self.key)
        return func(wb) if func else None

    @property
    def extra_state_attributes(self) -> dict:
        """
        Return additional attributes from the wallbox detail object and metadata.

        Includes optional fields when available: alias, model, firmwareVersion,
        macAddress, ipAddress.
        """
        wb = self.coordinator.data.get(self.serial)
        if not wb:
            return {}

        attrs: dict[str, Any] = {}

        # Include errorCode if present
        if wb.get("errorCode") is not None:
            attrs["errorCode"] = wb.get("errorCode")

        for key in (
            "alias",
            "model",
            "firmwareVersion",
            "macAddress",
            "ipAddress",
            "serialNumber",
        ):
            value = wb.get(key)
            if value is not None:
                attrs[key] = value

        return attrs


class KebaSystemInfoSensor(CoordinatorEntity[KebaUpdateCoordinator], SensorEntity):
    """Read-only information sensor for the KEBA system."""

    _attr_has_entity_name = True
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: KebaUpdateCoordinator, key: str) -> None:
        """Initialize a system information sensor."""
        super().__init__(coordinator)
        self.key = key
        self._attr_translation_key = key
        self._attr_unique_id = f"{coordinator.config_entry.entry_id}_{key}"
        state = coordinator.data or KebaUpdateState()
        self._attr_device_info = system_device_info(
            coordinator.config_entry,
            state.api_device_serial_number,
            state.installed_version,
        )

    @property
    def native_value(self) -> str | None:
        """Return the value associated with this system information endpoint."""
        state = self.coordinator.data
        if state is None:
            return None
        if self.key == "api_changelog":
            if not state.api_changelog:
                return None
            match = _CHANGELOG_VERSION_PATTERN.search(state.api_changelog)
            return match.group(1) if match else None
        field = _SYSTEM_INFO_FIELDS[self.key]
        value = getattr(state, field)
        return value if isinstance(value, str) else None

    @property
    def extra_state_attributes(self) -> dict[str, str]:
        """Expose the full changelog while keeping the entity state concise."""
        state = self.coordinator.data
        changelog = state.api_changelog if state is not None else None
        if self.key != "api_changelog" or not changelog:
            return {}
        return {"changelog": changelog}
