"""Switch platform for integration_keba_rest_api."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.exceptions import HomeAssistantError

from .api import KebaRestIntegrationApiClientError
from .current_limit import ocpp_block_reason
from .entity import KebaRestIntegrationEntity, wallbox_device_info

PARALLEL_UPDATES = 1

# v2Wbstate UNAVAILABLE: out of order as a result of change availability.
_UNAVAILABLE = "UNAVAILABLE"

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant
    from homeassistant.helpers.entity_platform import AddEntitiesCallback

    from .coordinator import KebaDataUpdateCoordinator
    from .data import KebaRestIntegrationConfigEntry


async def async_setup_entry(
    hass: HomeAssistant,  # noqa: ARG001 Unused function argument: `hass`
    entry: KebaRestIntegrationConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up one availability switch per wallbox, also for new wallboxes."""
    coordinator = entry.runtime_data.coordinator
    async_add_entities(
        [KebaAvailabilitySwitch(coordinator, serial) for serial in coordinator.data]
    )
    known = set(coordinator.data)

    def _add_new_wallboxes() -> None:
        nonlocal known
        current = set(coordinator.data)
        added = current - known
        if added:
            async_add_entities(
                [KebaAvailabilitySwitch(coordinator, serial) for serial in added]
            )
            known = current

    coordinator.async_add_listener(_add_new_wallboxes)


class KebaAvailabilitySwitch(KebaRestIntegrationEntity, SwitchEntity):
    """Whether a wallbox is available (on) or out of order (off)."""

    _attr_translation_key = "available"
    _attr_icon = "mdi:ev-station"

    def __init__(self, coordinator: KebaDataUpdateCoordinator, serial: str) -> None:
        """Initialize the availability switch of one wallbox."""
        super().__init__(coordinator)
        self.serial = serial
        self._attr_unique_id = f"wallbox_{serial}_availability"
        self._attr_device_info = wallbox_device_info(coordinator, serial)

    @property
    def is_on(self) -> bool | None:
        """Return False while the wallbox is UNAVAILABLE, None if unknown."""
        wallbox = (self.coordinator.data or {}).get(self.serial)
        state = wallbox.get("state") if isinstance(wallbox, dict) else None
        if not isinstance(state, str):
            return None
        return state != _UNAVAILABLE

    async def async_turn_on(self, **kwargs: Any) -> None:  # noqa: ARG002
        """Make the wallbox available."""
        await self._async_set(available=True)

    async def async_turn_off(self, **kwargs: Any) -> None:  # noqa: ARG002
        """Put the wallbox out of order."""
        await self._async_set(available=False)

    async def _async_set(self, *, available: bool) -> None:
        """Change availability unless an OCPP backend takes priority."""
        reason = ocpp_block_reason(self.coordinator.ocpp_status)
        if reason is not None:
            raise HomeAssistantError(reason)
        client = self.coordinator.config_entry.runtime_data.client
        try:
            await client.async_set_availability(self.serial, available=available)
        except KebaRestIntegrationApiClientError as exc:
            msg = f"Unable to change availability of wallbox {self.serial}: {exc}"
            raise HomeAssistantError(msg) from exc
        await self.coordinator.async_request_refresh()
