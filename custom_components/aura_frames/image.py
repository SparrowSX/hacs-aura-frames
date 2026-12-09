"""Image platform for Aura Frames."""

from __future__ import annotations

from homeassistant.components.image import ImageEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.util import dt as dt_util

from .coordinator import AuraFramesConfigEntry, AuraFramesCoordinator, frame_model
from .entity import AuraFrameEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AuraFramesConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the Aura frame image."""
    async_add_entities([AuraCurrentPhotoImage(entry.runtime_data)])


class AuraCurrentPhotoImage(AuraFrameEntity, ImageEntity):
    """The photo the frame is currently showing."""

    _attr_translation_key = "current_photo"

    def __init__(self, coordinator: AuraFramesCoordinator) -> None:
        """Initialize the image."""
        super().__init__(coordinator)
        ImageEntity.__init__(self, coordinator.hass)
        self._attr_image_url = self._current_url()
        self._attr_image_last_updated = dt_util.utcnow()

    def _current_url(self) -> str | None:
        """Return the URL of the current photo, cropped for this frame.

        The original is often HEIC, which browsers can't show, so use the
        rendition the frame itself displays (``landscape_16_10_url`` and
        friends, named after the frame model) and fall back to the thumbnail.
        """
        asset = self.coordinator.current_asset() or {}
        return asset.get(f"{frame_model(self.coordinator.data)}_url") or asset.get(
            "thumbnail_url"
        )

    @callback
    def _handle_coordinator_update(self) -> None:
        """Drop the cached image when the frame moves to another photo."""
        if (url := self._current_url()) != self._attr_image_url:
            self._attr_image_url = url
            self._cached_image = None
            self._attr_image_last_updated = dt_util.utcnow()
        super()._handle_coordinator_update()
