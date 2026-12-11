"""Tests for the Aura Frames image."""

from __future__ import annotations

from datetime import timedelta
from unittest.mock import AsyncMock

import pytest
import respx
from freezegun.api import FrozenDateTimeFactory
from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant.components.image import async_get_image
from homeassistant.const import STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError

from .test_coordinator import poll

ENTITY_ID = "image.flur_current_photo"
FIRST = "https://images.example.com/first.jpg"
SECOND = "https://images.example.com/second.jpg"
THUMBNAIL = "https://images.example.com/thumb.jpg"
JPEG = {"content-type": "image/jpeg"}


async def setup_with_asset(
    hass: HomeAssistant, config_entry: MockConfigEntry, frame: dict, asset: dict
) -> None:
    """Set up the integration with the frame showing the given asset.

    The frame keeps the shape of the shared fixture, ``landscape_4_3``, for
    which the API cuts no crop of its own: ``landscape_url`` is the 4:3 one.
    """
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
    """Show the crop the frame displays, and refetch once it moves on."""
    respx.get(FIRST).respond(content=b"first", headers=JPEG)
    respx.get(SECOND).respond(content=b"second", headers=JPEG)
    await setup_with_asset(
        hass,
        config_entry,
        frame,
        {"landscape_url": FIRST, "thumbnail_url": THUMBNAIL},
    )

    assert (await async_get_image(hass, ENTITY_ID)).content == b"first"
    changed = hass.states.get(ENTITY_ID).state

    # A new payload, as the API returns: the coordinator skips equal data.
    moved_on = {**frame, "last_impression": {"asset": {"landscape_url": SECOND}}}
    mock_client.get_frame.side_effect = lambda *args, **kwargs: moved_on
    freezer.tick(timedelta(minutes=1))
    await poll(hass)

    assert hass.states.get(ENTITY_ID).state != changed
    assert (await async_get_image(hass, ENTITY_ID)).content == b"second"


@respx.mock
async def test_a_narrow_display_gets_the_crop_cut_for_it(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    mock_client: AsyncMock,
    frame: dict,
) -> None:
    """A 16:10 frame takes its own crop over the full-size landscape one."""
    respx.get(FIRST).respond(content=b"first", headers=JPEG)
    respx.get(SECOND).respond(content=b"second", headers=JPEG)
    frame["display_aspect_ratio"] = "landscape_16_10"
    await setup_with_asset(
        hass,
        config_entry,
        frame,
        {"landscape_16_10_url": FIRST, "landscape_url": SECOND},
    )

    assert (await async_get_image(hass, ENTITY_ID)).content == b"first"


@respx.mock
async def test_a_portrait_frame_finds_its_own_crop(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    mock_client: AsyncMock,
    frame: dict,
) -> None:
    """The orientation decides, so a standing frame gets a standing crop."""
    respx.get(FIRST).respond(content=b"first", headers=JPEG)
    frame["display_aspect_ratio"] = "portrait_4_5"
    await setup_with_asset(hass, config_entry, frame, {"portrait_4_5_url": FIRST})

    assert (await async_get_image(hass, ENTITY_ID)).content == b"first"


@respx.mock
async def test_the_crop_survives_a_real_model_field(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    mock_client: AsyncMock,
    frame: dict,
) -> None:
    """The crop is named after the display, never after the frame's model.

    ``frame_model()`` prefers a real ``model`` field as soon as the API
    reports one, so a crop derived from it would silently degrade to the
    thumbnail the day that happens.
    """
    respx.get(FIRST).respond(content=b"first", headers=JPEG)
    respx.get(THUMBNAIL).respond(content=b"thumb", headers=JPEG)
    frame["model"] = "Carver Mat"
    await setup_with_asset(
        hass,
        config_entry,
        frame,
        {"landscape_url": FIRST, "thumbnail_url": THUMBNAIL},
    )

    assert (await async_get_image(hass, ENTITY_ID)).content == b"first"


@respx.mock
async def test_the_thumbnail_stands_in_for_a_missing_crop(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    mock_client: AsyncMock,
    frame: dict,
) -> None:
    """A photo without a crop for this frame still shows something."""
    respx.get(THUMBNAIL).respond(content=b"thumb", headers=JPEG)
    await setup_with_asset(hass, config_entry, frame, {"thumbnail_url": THUMBNAIL})

    assert (await async_get_image(hass, ENTITY_ID)).content == b"thumb"


async def test_a_frame_showing_nothing_has_no_image(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    mock_client: AsyncMock,
    frame: dict,
) -> None:
    """No photo means no timestamp either, or the card shows a broken image."""
    frame["last_impression"] = {}
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()

    assert hass.states.get(ENTITY_ID).state == STATE_UNKNOWN
    with pytest.raises(HomeAssistantError):
        await async_get_image(hass, ENTITY_ID)


@respx.mock
async def test_an_unchanged_photo_is_not_fetched_again(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    mock_client: AsyncMock,
    frame: dict,
) -> None:
    """Polling every five minutes must not download the same photo each time."""
    route = respx.get(FIRST).respond(content=b"first", headers=JPEG)
    await setup_with_asset(hass, config_entry, frame, {"landscape_url": FIRST})

    await async_get_image(hass, ENTITY_ID)
    await poll(hass)
    await async_get_image(hass, ENTITY_ID)

    assert route.call_count == 1
