"""Sensor platform for integration_keba_rest_api."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from homeassistant.components.sensor import (  # type: ignore[import]
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (  # type: ignore[import]
    PERCENTAGE,
    EntityCategory,
    UnitOfElectricCurrent,
    UnitOfElectricPotential,
    UnitOfEnergy,
    UnitOfPower,
    UnitOfTemperature,
    UnitOfTime,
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


# Values of the v2ErrorCode enum (openapi: components.schemas.v2ErrorCode),
# lower-cased for Home Assistant enum states. The schema does not define a
# value for "no active error", so empty values map to NO_ERROR.
NO_ERROR = "no_error"
_V2_ERROR_CODES = (
    "TEMPERATURE_DERATING",
    "POWER_CONTROL",
    "ISO_COMMUNICATION_NOT_WORKING",
    "PLUG_LOST",
    "PLUG_UNDEFINED",
    "OVERHEAT",
    "LOCK_FAILED",
    "OHMIC_LOAD",
    "POWER_MISMATCH",
    "IBN_MODE",
    "SHORTCIRCUIT",
    "CONFIGURATION_ERROR",
    "HARDWARE_FAULT",
    "VOLTAGE_OUT_OF_RANGE",
    "OVERLOAD",
    "PILOT_NOK",
    "RCD",
    "METERING_MALFUNCTION",
    "CONTACTOR_FB_NOK",
    "MISSIN_CFG",
    "WATCHDOG_TRIGGERED",
    "TEMPERATURE_THRESHOLD",
    "WRONG_CONTACTOR_SWITCHING",
    "FSM_STATE_CHANGE_FAILURE",
    "UNKNOWN_STATE",
)
ERROR_CODE_OPTIONS: list[str] = [NO_ERROR, *(code.lower() for code in _V2_ERROR_CODES)]

# v2SessionStatus and v2TerminationReason (openapi: components.schemas),
# lower-cased for Home Assistant enum states.
SESSION_STATUS_OPTIONS: list[str] = ["initiated", "pwm_charging", "blocked", "closed"]
TERMINATION_REASON_OPTIONS: list[str] = [
    "unplug_ev",
    "socket_failure",
    "local",
    "remote",
    "socket_fw_update",
    "socket_heartbeat_timeout",
    "socket_reboot",
    "power_loss",
    "hard_reset",
    "soft_reset",
    "unlock_connector",
    "de_authorized",
    "user_terminated_rfid",
    "user_terminated_smarthome",
    "user_terminated_payment_terminal",
    "force_close",
]

# PVStatus (openapi: components.schemas.PVStatus) without the PV_ prefix.
PV_STATUS_OPTIONS: list[str] = [
    "none",
    "pre_charging",
    "optimizing",
    "x1_active",
    "boost",
]
OCPP_STATUS_OPTIONS = ["online", "offline", "stopped", "pending"]
OCPP_SENSOR_DEFINITIONS: dict[str, SensorEntityDescription] = {
    "ocpp_status": SensorEntityDescription(
        key="ocpp_status",
        translation_key="ocpp_status",
        device_class=SensorDeviceClass.ENUM,
        options=OCPP_STATUS_OPTIONS,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    "ocpp_last_heartbeat": SensorEntityDescription(
        key="ocpp_last_heartbeat",
        translation_key="ocpp_last_heartbeat",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    "ocpp_version": SensorEntityDescription(
        key="ocpp_version",
        translation_key="ocpp_version",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    "ocpp_central_system": SensorEntityDescription(
        key="ocpp_central_system",
        translation_key="ocpp_central_system",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    "ocpp_charge_point_id": SensorEntityDescription(
        key="ocpp_charge_point_id",
        translation_key="ocpp_charge_point_id",
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
    ),
    "ocpp_security_profile": SensorEntityDescription(
        key="ocpp_security_profile",
        translation_key="ocpp_security_profile",
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
    ),
}

PV_SENSOR_DEFINITIONS: dict[str, SensorEntityDescription] = {
    "pv_status": SensorEntityDescription(
        key="pv_status",
        translation_key="pv_status",
        device_class=SensorDeviceClass.ENUM,
        options=PV_STATUS_OPTIONS,
    ),
    "pv_time_left": SensorEntityDescription(
        key="pv_time_left",
        translation_key="pv_time_left",
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.SECONDS,
        suggested_unit_of_measurement=UnitOfTime.MINUTES,
        suggested_display_precision=0,
    ),
}

# meter.lines is positional: index 0 is L1. meter.phasesSupported is 1 or 3.
_LINE_NUMBERS = (1, 2, 3)
_LINE_KEY_PATTERN = re.compile(r"^line(Current|Voltage)([1-3])$")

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
    "errorCode": SensorEntityDescription(
        key="errorCode",
        translation_key="error_code",
        device_class=SensorDeviceClass.ENUM,
        options=ERROR_CODE_OPTIONS,
    ),
    **{
        f"lineCurrent{line}": SensorEntityDescription(
            key=f"lineCurrent{line}",
            translation_key="line_current",
            translation_placeholders={"line": f"L{line}"},
            device_class=SensorDeviceClass.CURRENT,
            native_unit_of_measurement=UnitOfElectricCurrent.AMPERE,
            suggested_display_precision=1,
            state_class=SensorStateClass.MEASUREMENT,
        )
        for line in _LINE_NUMBERS
    },
    **{
        f"lineVoltage{line}": SensorEntityDescription(
            key=f"lineVoltage{line}",
            translation_key="line_voltage",
            translation_placeholders={"line": f"L{line}"},
            device_class=SensorDeviceClass.VOLTAGE,
            native_unit_of_measurement=UnitOfElectricPotential.VOLT,
            state_class=SensorStateClass.MEASUREMENT,
            entity_registry_enabled_default=False,
        )
        for line in _LINE_NUMBERS
    },
    "totalPowerFactor": SensorEntityDescription(
        key="totalPowerFactor",
        translation_key="power_factor",
        device_class=SensorDeviceClass.POWER_FACTOR,
        native_unit_of_measurement=PERCENTAGE,
        suggested_display_precision=1,
        state_class=SensorStateClass.MEASUREMENT,
        entity_registry_enabled_default=False,
    ),
    "sessionEnergy": SensorEntityDescription(
        key="sessionEnergy",
        translation_key="session_energy",
        device_class=SensorDeviceClass.ENERGY,
        native_unit_of_measurement=UnitOfEnergy.WATT_HOUR,
        suggested_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        suggested_display_precision=2,
        state_class=SensorStateClass.TOTAL_INCREASING,
    ),
    "sessionDuration": SensorEntityDescription(
        key="sessionDuration",
        translation_key="session_duration",
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.SECONDS,
        suggested_unit_of_measurement=UnitOfTime.HOURS,
        suggested_display_precision=2,
    ),
    "sessionStart": SensorEntityDescription(
        key="sessionStart",
        translation_key="session_start",
        device_class=SensorDeviceClass.TIMESTAMP,
    ),
    "sessionEnd": SensorEntityDescription(
        key="sessionEnd",
        translation_key="session_end",
        device_class=SensorDeviceClass.TIMESTAMP,
    ),
    "sessionStatus": SensorEntityDescription(
        key="sessionStatus",
        translation_key="session_status",
        device_class=SensorDeviceClass.ENUM,
        options=SESSION_STATUS_OPTIONS,
    ),
    "sessionTerminationReason": SensorEntityDescription(
        key="sessionTerminationReason",
        translation_key="session_termination_reason",
        device_class=SensorDeviceClass.ENUM,
        options=TERMINATION_REASON_OPTIONS,
    ),
    "sessionTokenId": SensorEntityDescription(
        key="sessionTokenId",
        translation_key="session_token_id",
    ),
    # The unit is set per entity from the Home Assistant currency; the API
    # returns a plain number without currency.
    "sessionTotalPrice": SensorEntityDescription(
        key="sessionTotalPrice",
        translation_key="session_total_price",
        device_class=SensorDeviceClass.MONETARY,
        suggested_display_precision=2,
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
    entities: list[
        WallboxSensor
        | KebaSystemInfoSensor
        | KebaPvSensor
        | KebaOcppSensor
        | KebaPriceSensor
    ] = [
        WallboxSensor(
            coordinator,
            serial,
            descr.key,
            str(descr.name or ""),
        )
        for serial in coordinator.data
        for descr in _definitions_for(coordinator.data[serial])
    ]
    entities.extend(KebaPvSensor(coordinator, key) for key in PV_SENSOR_DEFINITIONS)
    entities.extend(KebaOcppSensor(coordinator, key) for key in OCPP_SENSOR_DEFINITIONS)
    entities.append(KebaPriceSensor(coordinator))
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
                for descr in _definitions_for(coordinator.data[serial])
            ]
            async_add_entities(new_entities)
            known = current

    coordinator.async_add_listener(_update_entities)


def _supported_lines(wallbox: dict) -> int:
    """Return how many phase lines a wallbox reports (1 or 3, default 3)."""
    meter = wallbox.get("meter")
    phases = meter.get("phasesSupported") if isinstance(meter, dict) else None
    return 1 if phases == 1 else len(_LINE_NUMBERS)


def _definitions_for(wallbox: dict) -> list[SensorEntityDescription]:
    """Return the sensor descriptions that apply to the given wallbox payload."""
    lines = _supported_lines(wallbox)
    definitions = []
    for descr in SENSOR_DEFINITIONS.values():
        match = _LINE_KEY_PATTERN.match(descr.key)
        if match and int(match.group(2)) > lines:
            continue
        definitions.append(descr)
    return definitions


def _error_code(wallbox: dict) -> str | None:
    """Map the v2ErrorCode value to an enum option; empty means no error."""
    value = wallbox.get("errorCode")
    if value in (None, 0, ""):
        return NO_ERROR
    option = str(value).lower()
    return option if option in ERROR_CODE_OPTIONS else None


def _line_value(wallbox: dict, key: str) -> Any | None:
    """Return the scaled current (mA -> A) or voltage (V) of one phase line."""
    match = _LINE_KEY_PATTERN.match(key)
    lines = _safe_get_meter_value(wallbox, "lines")
    if match is None or not isinstance(lines, list):
        return None
    index = int(match.group(2)) - 1
    line = lines[index] if index < len(lines) else None
    if not isinstance(line, dict):
        return None
    if match.group(1) == "Current":
        return _safe_mul(line.get("current"), 0.001)
    return _safe_mul(line.get("voltage"), 1)


def _session(wallbox: dict) -> dict:
    """Return the latest session of a wallbox, or an empty dict."""
    session = wallbox.get("lastSession")
    return session if isinstance(session, dict) else {}


def _session_enum(wallbox: dict, field: str, options: list[str]) -> str | None:
    """Map a session enum field to a lower-case option, or None if unknown."""
    value = _session(wallbox).get(field)
    if not isinstance(value, str):
        return None
    option = value.lower()
    return option if option in options else None


def _ms_to_datetime(value: Any) -> datetime | None:
    """Convert a timestamp in milliseconds to an aware UTC datetime."""
    seconds = _safe_mul(value, 0.001)
    if seconds is None:
        return None
    try:
        return datetime.fromtimestamp(seconds, UTC)
    except (OverflowError, OSError, ValueError):
        return None


def _session_timestamp(wallbox: dict, field: str) -> datetime | None:
    """Convert a session timestamp in milliseconds to an aware UTC datetime."""
    return _ms_to_datetime(_session(wallbox).get(field))


def _text(value: Any) -> str | None:
    """Return a non-empty string, or None."""
    return value if isinstance(value, str) and value else None


def _whole_number(value: Any) -> int | None:
    """Return an int from an int or a digit string, or None (bool excluded)."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.isdigit():
        return int(value)
    return None


def _session_energy(wallbox: dict) -> float | None:
    """Return the session energy in Wh (energyConsumed is in mWh)."""
    session = _session(wallbox)
    energy = _safe_mul(session.get("energyConsumed"), 0.001)
    if energy is None:
        energy = _safe_mul(session.get("energyConsumedInKwh"), 1000)
    return energy


def _session_token_id(wallbox: dict) -> str | None:
    """Return the token that authorized the session, if any."""
    token = _session(wallbox).get("tokenId")
    return token if isinstance(token, str) and token else None


def _safe_get_meter_value(wb: dict, path: str) -> Any | None:
    """Return a value from the nested `meter` object or None if unavailable."""
    meter = wb.get("meter")
    return meter.get(path) if isinstance(meter, dict) else None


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
        descr = SENSOR_DEFINITIONS.get(key)
        if key == "firmware_version":
            self._attr_translation_key = key
            self._attr_entity_category = EntityCategory.DIAGNOSTIC
        elif descr is not None and descr.translation_key is not None:
            self._attr_translation_key = descr.translation_key
            if descr.translation_placeholders is not None:
                self._attr_translation_placeholders = dict(
                    descr.translation_placeholders
                )
        else:
            self._attr_name = name
        self._attr_unique_id = f"wallbox_{serial}_{key}"

        # Apply device-specific metadata from our definitions when available
        if descr is not None:
            self._attr_entity_registry_enabled_default = (
                descr.entity_registry_enabled_default
            )
            if descr.options is not None:
                self._attr_options = list(descr.options)
            if descr.device_class == SensorDeviceClass.MONETARY:
                self._attr_native_unit_of_measurement = coordinator.hass.config.currency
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
            "errorCode": _error_code,
            "totalPowerFactor": lambda s: _safe_mul(
                _safe_get_meter_value(s, "totalPowerFactor"), 0.1
            ),
            "sessionEnergy": _session_energy,
            "sessionDuration": lambda s: _safe_mul(_session(s).get("duration"), 0.001),
            "sessionStart": lambda s: _session_timestamp(s, "startDate"),
            "sessionEnd": lambda s: _session_timestamp(s, "endDate"),
            "sessionStatus": lambda s: _session_enum(
                s, "status", SESSION_STATUS_OPTIONS
            ),
            "sessionTerminationReason": lambda s: _session_enum(
                s, "terminationReason", TERMINATION_REASON_OPTIONS
            ),
            "sessionTokenId": _session_token_id,
            "sessionTotalPrice": lambda s: _safe_mul(_session(s).get("totalPrice"), 1),
        }

        if _LINE_KEY_PATTERN.match(self.key):
            return _line_value(wb, self.key)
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


class KebaPvSensor(KebaRestIntegrationEntity, SensorEntity):
    """Station-wide PV charging status on the KEBA System device."""

    def __init__(self, coordinator: KebaDataUpdateCoordinator, key: str) -> None:
        """Initialize a PV sensor for the given key."""
        super().__init__(coordinator)
        self.key = key
        self.entity_description = PV_SENSOR_DEFINITIONS[key]
        self._attr_unique_id = f"{coordinator.config_entry.entry_id}_{key}"

    @property
    def native_value(self) -> str | float | None:
        """Return the PV status option or the time left in seconds."""
        pv_status = self.coordinator.pv_status
        if not isinstance(pv_status, dict):
            return None
        if self.key == "pv_time_left":
            return _safe_mul(pv_status.get("timeLeftSec"), 1)
        value = pv_status.get("pvStatus")
        if not isinstance(value, str):
            return None
        option = value.lower().removeprefix("pv_")
        return option if option in PV_STATUS_OPTIONS else None


class KebaOcppSensor(KebaRestIntegrationEntity, SensorEntity):
    """OCPP backend status and non-secret configuration on the KEBA System."""

    def __init__(self, coordinator: KebaDataUpdateCoordinator, key: str) -> None:
        """Initialize an OCPP sensor for the given key."""
        super().__init__(coordinator)
        self.key = key
        self.entity_description = OCPP_SENSOR_DEFINITIONS[key]
        self._attr_unique_id = f"{coordinator.config_entry.entry_id}_{key}"

    @property
    def native_value(self) -> str | int | datetime | None:
        """Return the value of this OCPP sensor."""
        if self.key == "ocpp_status":
            return self._status()
        if self.key == "ocpp_last_heartbeat":
            return self._last_heartbeat()
        config = self.coordinator.ocpp_config
        return self._config_value(config) if isinstance(config, dict) else None

    def _status(self) -> str | None:
        """Return the OCPP status as a lower-case option."""
        status = self.coordinator.ocpp_status
        option = status.lower() if isinstance(status, str) else None
        return option if option in OCPP_STATUS_OPTIONS else None

    def _last_heartbeat(self) -> datetime | None:
        """Return the last heartbeat (ms) as a UTC datetime; 0 means none."""
        host = self.coordinator.ocpp_host_status
        heartbeat = host.get("lastHearbeat") if isinstance(host, dict) else None
        heartbeat_ms = _whole_number(heartbeat)
        return _ms_to_datetime(heartbeat_ms) if heartbeat_ms else None

    def _config_value(self, config: dict) -> str | int | None:
        """Return the value of an allowlisted OCPP config key."""
        if self.key == "ocpp_central_system":
            address = _text(config.get("ocpp_central_system_address"))
            port = _whole_number(config.get("ocpp_central_system_port"))
            if address is None or port is None:
                return address
            return f"{address}:{port}"
        if self.key == "ocpp_security_profile":
            return _whole_number(config.get("ocpp_security_profile"))
        return _text(config.get(self.key))


class KebaPriceSensor(KebaRestIntegrationEntity, SensorEntity):
    """Configured price per kWh on the KEBA System device."""

    _attr_translation_key = "price_per_kwh"
    _attr_icon = "mdi:cash"
    _attr_suggested_display_precision = 3

    def __init__(self, coordinator: KebaDataUpdateCoordinator) -> None:
        """Initialize the price sensor; the API reports no currency."""
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.config_entry.entry_id}_price_per_kwh"
        self._attr_native_unit_of_measurement = (
            f"{coordinator.hass.config.currency}/{UnitOfEnergy.KILO_WATT_HOUR}"
        )

    @property
    def native_value(self) -> float | None:
        """Return the price per kWh."""
        return self.coordinator.price_per_kwh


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
