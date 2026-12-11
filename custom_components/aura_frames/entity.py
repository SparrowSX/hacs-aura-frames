"""Base entity for Aura Frames."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import AuraFramesCoordinator, frame_model


class AuraFrameEntity(CoordinatorEntity[AuraFramesCoordinator]):
    """Base class for Aura frame entities."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: AuraFramesCoordinator) -> None:
        """Initialize the entity."""
        super().__init__(coordinator)
        frame = coordinator.data or {}
        self._frame_id = coordinator.frame_id
        self._attr_unique_id = (
            f"{self._frame_id}_{self._attr_translation_key}"
        )
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, self._frame_id)},
            name=frame.get("name", "Aura Frame"),
            manufacturer="Aura",
            model=frame_model(frame),
            sw_version=frame.get("software_version"),
        )

    async def async_update(self) -> None:
        """Read the frame when homeassistant.update_entity asks.

        The base class would hand every such call straight to the
        coordinator. This integration puts a floor under them instead, so
        that a dashboard card wired to update on a tap cannot outpace an API
        that was written for a phone app. Every entity of the frame shares
        the one floor, since they all come from the same single request.
        """
        if not self.enabled:
            return
        await self.coordinator.async_update_on_request()
