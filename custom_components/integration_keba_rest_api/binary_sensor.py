"""Binary sensor platform for integration_keba_rest_api."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.const import EntityCategory

from .entity import KebaRestIntegrationEntity, wallbox_device_info

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant
    from homeassistant.helpers.entity_platform import AddEntitiesCallback

    from .coordinator import KebaDataUpdateCoordinator
    from .data import KebaRestIntegrationConfigEntry

PARALLEL_UPDATES = 0


BINARY_SENSOR_DEFINITIONS: dict[str, BinarySensorEntityDescription] = {
    "vehiclePlugged": BinarySensorEntityDescription(
        key="vehiclePlugged",
        name="Vehicle Plugged In",
        device_class=BinarySensorDeviceClass.PLUG,
    ),
    "sessionActive": BinarySensorEntityDescription(
        key="sessionActive",
        name="Charging Session Active",
        device_class=BinarySensorDeviceClass.POWER,
    ),
    "authorizationEnabled": BinarySensorEntityDescription(
        key="authorizationEnabled",
        translation_key="authorization_enabled",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    # No LOCK device class: HA treats "on" as unlocked, the API flag means locked.
    "permanentlyLocked": BinarySensorEntityDescription(
        key="permanentlyLocked",
        translation_key="permanently_locked",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    "reserved": BinarySensorEntityDescription(
        key="reserved",
        translation_key="reserved",
    ),
}


_OCPP_BACKEND_STATES = ("ONLINE", "OFFLINE", "PENDING")
OCPP_BINARY_SENSOR_DEFINITIONS: dict[str, BinarySensorEntityDescription] = {
    "ocpp_backend_configured": BinarySensorEntityDescription(
        key="ocpp_backend_configured",
        translation_key="ocpp_backend_configured",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    "ocpp_connected": BinarySensorEntityDescription(
        key="ocpp_connected",
        translation_key="ocpp_connected",
        device_class=BinarySensorDeviceClass.CONNECTIVITY,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
}


async def async_setup_entry(
    hass: HomeAssistant,  # noqa: ARG001 Unused function argument: `hass`
    entry: KebaRestIntegrationConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the binary_sensor platform."""
    coordinator = entry.runtime_data.coordinator

    # Create binary sensors for each wallbox serial
    entities = [
        WallboxBinarySensor(coordinator, serial, descr.key, descr)
        for serial in coordinator.data
        for descr in BINARY_SENSOR_DEFINITIONS.values()
    ]

    async_add_entities(
        [
            *entities,
            *(
                KebaOcppBinarySensor(coordinator, key)
                for key in OCPP_BINARY_SENSOR_DEFINITIONS
            ),
        ]
    )

    # Listen for new wallboxes and add binary sensors dynamically
    known = set(coordinator.data)

    def _update_binary_sensors() -> None:
        """Add new binary sensors when new wallboxes are discovered."""
        nonlocal known
        current = set(coordinator.data)
        added = current - known
        if added:
            new_entities = [
                WallboxBinarySensor(coordinator, serial, descr.key, descr)
                for serial in added
                for descr in BINARY_SENSOR_DEFINITIONS.values()
            ]
            async_add_entities(new_entities)
            known = current

    coordinator.async_add_listener(_update_binary_sensors)


class WallboxBinarySensor(KebaRestIntegrationEntity, BinarySensorEntity):
    """Binary sensor for wallbox boolean flags like vehiclePlugged or sessionActive."""

    def __init__(
        self,
        coordinator: KebaDataUpdateCoordinator,
        serial: str,
        key: str,
        entity_description: BinarySensorEntityDescription,
    ) -> None:
        """Initialize a binary sensor for a wallbox serial and key."""
        super().__init__(coordinator)
        self.serial = serial
        self.key = key
        self.entity_description = entity_description
        if entity_description.translation_key is None:
            self._attr_name = str(entity_description.name)
        self._attr_unique_id = f"wallbox_{serial}_{key}"

        self._attr_device_info = wallbox_device_info(coordinator, serial)

    @property
    def is_on(self) -> bool:
        """Return the boolean state for the binary sensor."""
        wb = self.coordinator.data.get(self.serial)
        if not wb:
            return False
        return bool(wb.get(self.key))

    @property
    def extra_state_attributes(self) -> dict:
        """Expose helpful metadata for the binary sensor."""
        wb = self.coordinator.data.get(self.serial)
        if not wb:
            return {}
        attrs: dict[str, Any] = {}
        for key in ("alias", "model", "firmwareVersion", "serialNumber"):
            value = wb.get(key)
            if value is not None:
                attrs[key] = value
        return attrs


class KebaOcppBinarySensor(KebaRestIntegrationEntity, BinarySensorEntity):
    """OCPP backend existence and connection state on the KEBA System device."""

    def __init__(self, coordinator: KebaDataUpdateCoordinator, key: str) -> None:
        """Initialize an OCPP binary sensor for the given key."""
        super().__init__(coordinator)
        self.key = key
        self.entity_description = OCPP_BINARY_SENSOR_DEFINITIONS[key]
        self._attr_unique_id = f"{coordinator.config_entry.entry_id}_{key}"

    @property
    def is_on(self) -> bool | None:
        """Return True if a backend is configured, or connected, respectively."""
        status = self.coordinator.ocpp_status
        if not isinstance(status, str):
            return None
        if self.key == "ocpp_connected":
            return status == "ONLINE"
        return status in _OCPP_BACKEND_STATES
