"""Button platform for integration_keba_rest_api."""

from __future__ import annotations

from typing import TYPE_CHECKING

from homeassistant.components.button import ButtonEntity
from homeassistant.exceptions import HomeAssistantError

from .api import KebaRestIntegrationApiClientError
from .current_limit import write_block_reason
from .entity import KebaRestIntegrationEntity, wallbox_device_info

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
    """Set up button entities for each discovered wallbox."""
    coordinator = entry.runtime_data.coordinator

    entities: list[
        WallboxActionButton | KebaBoostButton | KebaClearCurrentLimitButton
    ] = [KebaBoostButton(coordinator), KebaClearCurrentLimitButton(coordinator)]
    for serial in coordinator.data:
        entities.append(WallboxActionButton(coordinator, serial, action="fetch_data"))
        entities.append(WallboxActionButton(coordinator, serial, action="start"))
        entities.append(WallboxActionButton(coordinator, serial, action="stop"))
        entities.append(WallboxActionButton(coordinator, serial, action="unlock"))

    async_add_entities(entities)

    known = set(coordinator.data)

    def _update_buttons() -> None:
        """Add button entities when new wallboxes are discovered."""
        nonlocal known
        current = set(coordinator.data)
        added = current - known
        if added:
            new_entities: list[WallboxActionButton] = []
            for serial in added:
                new_entities.append(
                    WallboxActionButton(coordinator, serial, action="fetch_data")
                )
                new_entities.append(
                    WallboxActionButton(coordinator, serial, action="start")
                )
                new_entities.append(
                    WallboxActionButton(coordinator, serial, action="stop")
                )
                new_entities.append(
                    WallboxActionButton(coordinator, serial, action="unlock")
                )
            async_add_entities(new_entities)
            known = current

    coordinator.async_add_listener(_update_buttons)


class WallboxActionButton(KebaRestIntegrationEntity, ButtonEntity):
    """Action button bound to a specific wallbox."""

    def __init__(
        self,
        coordinator: KebaDataUpdateCoordinator,
        serial: str,
        *,
        action: str,
    ) -> None:
        """Initialize an action button for one wallbox."""
        super().__init__(coordinator)
        self.serial = serial
        self.action = action

        if action == "fetch_data":
            self._attr_translation_key = "fetch_data"
            self._attr_icon = "mdi:sync"
            self._attr_unique_id = f"wallbox_{serial}_fetch_data_button"
        elif action == "start":
            self._attr_translation_key = "start_charging"
            self._attr_icon = "mdi:play-circle-outline"
            self._attr_unique_id = f"wallbox_{serial}_start_charging_button"
        elif action == "unlock":
            self._attr_translation_key = "unlock_cable"
            self._attr_icon = "mdi:ev-plug-type2"
            self._attr_unique_id = f"wallbox_{serial}_unlock_button"
        else:
            self._attr_translation_key = "stop_charging"
            self._attr_icon = "mdi:stop-circle-outline"
            self._attr_unique_id = f"wallbox_{serial}_stop_charging_button"

        self._attr_device_info = wallbox_device_info(coordinator, serial)

    async def async_press(self) -> None:
        """Execute the configured action for this wallbox."""
        client = self.coordinator.config_entry.runtime_data.client
        try:
            if self.action == "fetch_data":
                await self.coordinator.async_request_refresh()
                return

            if self.action == "start":
                await client.async_set_wallbox_start_charging(self.serial)
            elif self.action == "unlock":
                await client.async_unlock_wallbox(self.serial)
            else:
                await client.async_set_wallbox_stop_charging(self.serial)
        except KebaRestIntegrationApiClientError as exc:
            what = (
                "unlock the cable"
                if self.action == "unlock"
                else f"{self.action} charging"
            )
            msg = f"Unable to {what} for wallbox {self.serial}: {exc}"
            raise HomeAssistantError(msg) from exc

        await self.coordinator.async_request_refresh()


class KebaBoostButton(KebaRestIntegrationEntity, ButtonEntity):
    """Cancel a running PV boost; station-wide, on the KEBA System device."""

    _attr_translation_key = "stop_boost"
    _attr_icon = "mdi:rocket-launch-outline"

    def __init__(self, coordinator: KebaDataUpdateCoordinator) -> None:
        """Initialize the stop boost button."""
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.config_entry.entry_id}_stop_boost_button"

    async def async_press(self) -> None:
        """Cancel the boost (DELETE /v2/configs/lmgmt/boost) and refresh."""
        client = self.coordinator.config_entry.runtime_data.client
        try:
            await client.async_stop_boost()
        except KebaRestIntegrationApiClientError as exc:
            msg = f"Unable to stop the boost: {exc}"
            raise HomeAssistantError(msg) from exc
        await self.coordinator.async_request_refresh()


class KebaClearCurrentLimitButton(KebaRestIntegrationEntity, ButtonEntity):
    """Remove the station max current profile; on the KEBA System device."""

    _attr_translation_key = "clear_current_limit"
    _attr_icon = "mdi:current-ac"

    def __init__(self, coordinator: KebaDataUpdateCoordinator) -> None:
        """Initialize the clear current limit button."""
        super().__init__(coordinator)
        self._attr_unique_id = (
            f"{coordinator.config_entry.entry_id}_clear_current_limit_button"
        )

    async def async_press(self) -> None:
        """Delete the profile unless OCPP takes priority, then refresh."""
        profile = self.coordinator.max_current_profile
        reason = write_block_reason(profile, self.coordinator.ocpp_status)
        if reason is not None:
            raise HomeAssistantError(reason)
        if profile is not None:
            name = profile.get("name")
            if not isinstance(name, str) or not name:
                msg = "Unable to clear the current limit: the profile has no name."
                raise HomeAssistantError(msg)
            client = self.coordinator.config_entry.runtime_data.client
            try:
                await client.async_delete_profile(name)
            except KebaRestIntegrationApiClientError as exc:
                msg = f"Unable to clear the current limit: {exc}"
                raise HomeAssistantError(msg) from exc
        await self.coordinator.async_request_refresh()
