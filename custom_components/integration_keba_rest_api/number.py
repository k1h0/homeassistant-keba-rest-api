"""Number platform for integration_keba_rest_api."""

from __future__ import annotations

from typing import TYPE_CHECKING

from homeassistant.components.number import NumberDeviceClass, NumberEntity
from homeassistant.const import UnitOfElectricCurrent
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util

from .api import KebaRestIntegrationApiClientError
from .current_limit import (
    MIN_LIMIT_A,
    active_limit_a,
    max_limit_a,
    write_block_reason,
)
from .entity import KebaRestIntegrationEntity

PARALLEL_UPDATES = 1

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
    """Set up the station-wide max charging current number."""
    async_add_entities([KebaMaxCurrentNumber(entry.runtime_data.coordinator)])


class KebaMaxCurrentNumber(KebaRestIntegrationEntity, NumberEntity):
    """Station max charging current (ChargePointMaxProfile, stack level 0)."""

    _attr_translation_key = "max_charging_current"
    _attr_icon = "mdi:current-ac"
    _attr_device_class = NumberDeviceClass.CURRENT
    _attr_native_unit_of_measurement = UnitOfElectricCurrent.AMPERE
    _attr_native_min_value = MIN_LIMIT_A
    _attr_native_step = 1

    def __init__(self, coordinator: KebaDataUpdateCoordinator) -> None:
        """Initialize the number on the KEBA System device."""
        super().__init__(coordinator)
        self._attr_unique_id = (
            f"{coordinator.config_entry.entry_id}_max_charging_current"
        )

    @property
    def native_max_value(self) -> float:
        """Return the largest maxCurrent of the wallboxes in A."""
        return max_limit_a(self.coordinator.data or {})

    @property
    def native_value(self) -> float | None:
        """Return the limit valid now in A, or None without a profile."""
        return active_limit_a(self.coordinator.max_current_profile, dt_util.now())

    async def async_set_native_value(self, value: float) -> None:
        """Write one all-day limit unless OCPP or a schedule takes priority."""
        reason = write_block_reason(
            self.coordinator.max_current_profile, self.coordinator.ocpp_status
        )
        if reason is not None:
            raise HomeAssistantError(reason)
        client = self.coordinator.config_entry.runtime_data.client
        try:
            await client.async_set_max_current(round(value))
        except KebaRestIntegrationApiClientError as exc:
            msg = f"Unable to set the current limit: {exc}"
            raise HomeAssistantError(msg) from exc
        await self.coordinator.async_request_refresh()
