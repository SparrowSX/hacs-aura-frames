"""Image platform for Aura Frames."""

from __future__ import annotations

from typing import Any

from homeassistant.components.image import ImageEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.util import dt as dt_util

from .coordinator import AuraFramesConfigEntry, AuraFramesCoordinator
from .entity import AuraFrameEntity

# An asset carries a fixed set of crops, each named after the shape it was
# cut to: landscape_url and portrait_url hold the 4:3 and 3:4 ones, and the
# narrower displays have their own, landscape_16_10_url and portrait_4_5_url.
# A frame names the shape of its display the same way, except for the 4:3
# one, which it spells out -- scripts/probe_renditions.py read
# display_aspect_ratio "landscape_4_3" off a frame whose assets offer
# landscape_url but no landscape_4_3_url. So the shape names the crop, and
# where it names none, the full-size crop of the same orientation stands in.
ORIENTATIONS = ("landscape", "portrait")


def rendition_keys(frame: dict[str, Any]) -> tuple[str, ...]:
    """Return the asset fields that could hold the crop this frame shows.

    Built from ``display_aspect_ratio`` and deliberately not from
    ``frame_model()``: that one answers what to show as the device model and
    prefers a real ``model`` field as soon as the API reports one, and a
    model name ("Carver Mat") never forms the name of a crop.
    """
    shape = (frame or {}).get("display_aspect_ratio")
    if not isinstance(shape, str) or not shape:
        return ()
    keys = [f"{shape}_url"]
    orientation = shape.split("_", 1)[0]
    if orientation in ORIENTATIONS and orientation != shape:
        keys.append(f"{orientation}_url")
    return tuple(keys)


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
        ImageEntity.__init__(self, coordinator.hass, verify_ssl=True)
        self._attr_image_url = self._current_url()
        # Without a photo there is nothing to stamp: a timestamp would claim
        # an image the proxy cannot serve, and the card would show it broken.
        if self._attr_image_url:
            self._attr_image_last_updated = dt_util.utcnow()

    def _current_url(self) -> str | None:
        """Return the URL of the current photo, cropped for this frame.

        The original is often HEIC, which browsers can't show, so use the
        rendition the frame itself displays and fall back to the thumbnail,
        which every asset carries.
        """
        asset = self.coordinator.current_asset() or {}
        for key in rendition_keys(self.coordinator.data or {}):
            if url := asset.get(key):
                return url
        return asset.get("thumbnail_url")

    @callback
    def _handle_coordinator_update(self) -> None:
        """Drop the cached image when the frame moves to another photo."""
        # Compared by URL, and deliberately not by the id of the last
        # impression: that one is handed out fresh on nearly every read --
        # scripts/watch_frame.py saw it change every fifteen seconds on a
        # frame whose slideshow runs at ten minutes, while the asset behind
        # it stood still -- so going by it would re-download the same photo
        # all day.
        if (url := self._current_url()) != self._attr_image_url:
            self._attr_image_url = url
            self._cached_image = None
            self._attr_image_last_updated = dt_util.utcnow() if url else None
        super()._handle_coordinator_update()
