"""Tests for the Aura Frames image."""

from __future__ import annotations

from datetime import timedelta
from unittest.mock import AsyncMock

import respx
from freezegun.api import FrozenDateTimeFactory
from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant.components.image import async_get_image
from homeassistant.core import HomeAssistant

from .test_coordinator import poll

ENTITY_ID = "image.flur_current_photo"
FIRST = "https://images.example.com/first.jpg"
SECOND = "https://images.example.com/second.jpg"
THUMBNAIL = "https://images.example.com/thumb.jpg"


async def setup_with_asset(
    hass: HomeAssistant, config_entry: MockConfigEntry, frame: dict, asset: dict
) -> None:
    """Set up the integration with the frame showing the given asset."""
    frame["display_aspect_ratio"] = "landscape_16_10"
    frame["last_impression"] = {"asset": asset}
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()


@respx.mock
async def test_the_image_follows_the_photo_on_the_frame(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    mock_client: AsyncMock,
    frame: dict,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Show the rendition cropped for the frame, and refetch once it moves on."""
    respx.get(FIRST).respond(content=b"first", headers={"content-type": "image/jpeg"})
    respx.get(SECOND).respond(content=b"second", headers={"content-type": "image/jpeg"})
    await setup_with_asset(
        hass,
        config_entry,
        frame,
        {"landscape_16_10_url": FIRST, "thumbnail_url": THUMBNAIL},
    )

    assert (await async_get_image(hass, ENTITY_ID)).content == b"first"
    changed = hass.states.get(ENTITY_ID).state

    # A new payload, as the API returns: the coordinator skips equal data.
    moved_on = {**frame, "last_impression": {"asset": {"landscape_16_10_url": SECOND}}}
    mock_client.get_frame.side_effect = lambda *args, **kwargs: moved_on
    freezer.tick(timedelta(minutes=1))
    await poll(hass)

    assert hass.states.get(ENTITY_ID).state != changed
    assert (await async_get_image(hass, ENTITY_ID)).content == b"second"


@respx.mock
async def test_the_thumbnail_stands_in_for_a_missing_rendition(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    mock_client: AsyncMock,
    frame: dict,
) -> None:
    """A photo without a rendition for this frame still shows something."""
    respx.get(THUMBNAIL).respond(content=b"thumb", headers={"content-type": "image/jpeg"})
    await setup_with_asset(hass, config_entry, frame, {"thumbnail_url": THUMBNAIL})

    assert (await async_get_image(hass, ENTITY_ID)).content == b"thumb"


@respx.mock
async def test_an_unchanged_photo_is_not_fetched_again(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    mock_client: AsyncMock,
    frame: dict,
) -> None:
    """Polling every five minutes must not download the same photo each time."""
    route = respx.get(FIRST).respond(
        content=b"first", headers={"content-type": "image/jpeg"}
    )
    await setup_with_asset(hass, config_entry, frame, {"landscape_16_10_url": FIRST})

    await async_get_image(hass, ENTITY_ID)
    await poll(hass)
    await async_get_image(hass, ENTITY_ID)

    assert route.call_count == 1
