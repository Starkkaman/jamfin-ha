"""API v1.1: media browser, search, play_item, chapter select, movie night (PROTOCOL.md 9.4)."""

from __future__ import annotations

from typing import Any

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.typing import ClientSessionGenerator, WebSocketGenerator

from custom_components.jamfin.const import DOMAIN
from homeassistant.components.button import DOMAIN as BUTTON_DOMAIN, SERVICE_PRESS
from homeassistant.components.media_player import (
    ATTR_MEDIA_CONTENT_ID,
    ATTR_MEDIA_CONTENT_TYPE,
    DOMAIN as MP_DOMAIN,
    SERVICE_PLAY_MEDIA,
    MediaPlayerEntityFeature,
)
from homeassistant.components.select import (
    ATTR_OPTION,
    DOMAIN as SELECT_DOMAIN,
    SERVICE_SELECT_OPTION,
)
from homeassistant.const import ATTR_CONFIG_ENTRY_ID, ATTR_ENTITY_ID, ATTR_SUPPORTED_FEATURES
from homeassistant.core import HomeAssistant

from .fake_jamfin import JPEG, PNG, FakeJamfin

PLAYER = "media_player.example_tv"
CHAPTER = "select.example_tv_chapter"
MOVIE_NIGHT = "button.example_tv_start_movie_night"
FILM = "5d6e7f8091a2b3c4d5e6f708192a3b4c"
SERIES = "0a1b2c3d4e5f60718293a4b5c6d7e8f9"

pytestmark = pytest.mark.usefixtures("init_integration")


def _ok(data: dict[str, Any]) -> dict[str, Any]:
    return {"ok": True, "data": data}


def _film(fake: FakeJamfin) -> dict[str, Any]:
    return {
        "id": FILM,
        "kind": "film",
        "title": "Paper Lantern",
        "subtitle": None,
        "year": 1994,
        "playable": True,
        "path": None,
        "is_disc": False,
        "images": {
            "poster": {
                "url": f"{fake.jellyfin_base}/Items/{FILM}/Images/Primary?tag=ab&maxHeight=720",
                "proxy": f"/api/v1/art/poster/{FILM}",
            }
        },
    }


def _series() -> dict[str, Any]:
    return {
        "id": SERIES,
        "kind": "series",
        "title": "The Quiet Harbour",
        "subtitle": None,
        "year": 2019,
        "playable": True,
        "path": f"series/{SERIES}",
        "is_disc": False,
        "images": {},
    }


async def _browse(ws_client: Any, content_id: str | None) -> dict[str, Any]:
    msg: dict[str, Any] = {"type": "media_player/browse_media", "entity_id": PLAYER}
    if content_id is not None:
        msg |= {"media_content_id": content_id, "media_content_type": "directory"}
    await ws_client.send_json_auto_id(msg)
    return await ws_client.receive_json()


async def test_features(hass: HomeAssistant) -> None:
    """Browse, search and play media are offered by an API v1.1 TV."""
    features = hass.states.get(PLAYER).attributes[ATTR_SUPPORTED_FEATURES]
    for f in (
        MediaPlayerEntityFeature.BROWSE_MEDIA,
        MediaPlayerEntityFeature.SEARCH_MEDIA,
        MediaPlayerEntityFeature.PLAY_MEDIA,
    ):
        assert features & f


async def test_browse_and_thumbnail(
    hass: HomeAssistant,
    fake_jamfin: FakeJamfin,
    hass_ws_client: WebSocketGenerator,
    hass_client: ClientSessionGenerator,
) -> None:
    """Folders and items map onto BrowseMedia; thumbnails go through HA's proxy."""
    fake_jamfin.command_results["browse"] = _ok(
        {
            "path": "movies",
            "title": "Movies",
            "start": 0,
            "total": 450,
            "items": [_film(fake_jamfin), _series()],
        }
    )
    ws_client = await hass_ws_client(hass)
    msg = await _browse(ws_client, "movies")
    assert msg["success"], msg
    assert fake_jamfin.commands[-1]["args"] == {"path": "movies", "start": 0, "limit": 200}
    result = msg["result"]
    assert result["title"] == "Movies"
    film, series, more = result["children"]
    assert film["media_content_id"] == f"item:{FILM}"
    assert film["title"] == "Paper Lantern (1994)"
    assert film["can_play"] and not film["can_expand"]
    assert series["media_content_id"] == f"series/{SERIES}"
    assert series["can_play"] and series["can_expand"]
    assert more["media_content_id"] == "movies@200"
    thumb = film["thumbnail"]
    assert thumb.startswith(f"/api/media_player_proxy/{PLAYER}/browse_media/")
    assert "api_key" not in thumb and fake_jamfin.jellyfin_base not in thumb

    client = await hass_client()
    resp = await client.get(thumb)
    assert resp.status == 200
    assert await resp.read() == JPEG

    # Paging: the "More" folder asks for the next page.
    await _browse(ws_client, "movies@200")
    assert fake_jamfin.commands[-1]["args"] == {"path": "movies", "start": 200, "limit": 200}


async def test_browse_root_and_private(
    hass: HomeAssistant, fake_jamfin: FakeJamfin, hass_ws_client: WebSocketGenerator
) -> None:
    """The root asks for path ""; a private profile gets its own error."""
    fake_jamfin.command_results["browse"] = _ok(
        {
            "path": "",
            "title": "Jamfin",
            "start": 0,
            "total": 1,
            "items": [
                {
                    "id": None,
                    "kind": "folder",
                    "title": "Movies",
                    "playable": False,
                    "path": "movies",
                    "images": {},
                }
            ],
        }
    )
    ws_client = await hass_ws_client(hass)
    msg = await _browse(ws_client, None)
    assert msg["success"], msg
    assert fake_jamfin.commands[-1]["args"]["path"] == ""
    assert msg["result"]["children"][0]["media_content_id"] == "movies"

    fake_jamfin.command_results["browse"] = {
        "ok": False,
        "error": {"code": "private", "message": "private"},
    }
    msg = await _browse(ws_client, "movies")
    assert not msg["success"]
    assert "private" in msg["error"]["message"]


async def test_search(
    hass: HomeAssistant, fake_jamfin: FakeJamfin, hass_ws_client: WebSocketGenerator
) -> None:
    """search_media sends the query and returns the TV's items."""
    fake_jamfin.command_results["search"] = _ok(
        {
            "query": "lantern",
            "items": [
                _film(fake_jamfin),
                _series(),
                {
                    "id": "11111111111111111111111111111111",
                    "kind": "person",
                    "title": "Ada Example",
                    "playable": False,
                    "path": "person/11111111111111111111111111111111",
                    "images": {},
                },
            ],
        }
    )
    ws_client = await hass_ws_client(hass)
    await ws_client.send_json_auto_id(
        {"type": "media_player/search_media", "entity_id": PLAYER, "search_query": "lantern"}
    )
    msg = await ws_client.receive_json()
    assert msg["success"], msg
    assert fake_jamfin.commands[-1]["command"] == "search"
    assert fake_jamfin.commands[-1]["args"] == {"query": "lantern"}
    ids = [r["media_content_id"] for r in msg["result"]["result"]]
    assert ids == [f"item:{FILM}", f"series/{SERIES}", "person/11111111111111111111111111111111"]


async def test_thumbnail_proxy_fallback(
    hass: HomeAssistant,
    fake_jamfin: FakeJamfin,
    hass_ws_client: WebSocketGenerator,
    hass_client: ClientSessionGenerator,
) -> None:
    """Without a direct URL the TV's art proxy serves the tile."""
    film = _film(fake_jamfin)
    film["images"]["poster"]["url"] = None
    fake_jamfin.allowed_art.add(film["images"]["poster"]["proxy"])
    fake_jamfin.command_results["browse"] = _ok(
        {"path": "recent", "title": "Recently added", "start": 0, "total": 1, "items": [film]}
    )
    ws_client = await hass_ws_client(hass)
    msg = await _browse(ws_client, "recent")
    client = await hass_client()
    resp = await client.get(msg["result"]["children"][0]["thumbnail"])
    assert resp.status == 200
    assert await resp.read() == PNG


@pytest.mark.parametrize(
    ("content_id", "args"),
    [
        (f"item:{FILM}", {"id": FILM}),
        (f"series/{SERIES}", {"id": SERIES}),
        ("channel:abc123", {"id": "abc123", "channel": True}),
        (FILM, {"id": FILM}),
    ],
)
async def test_play_browsed_item(
    hass: HomeAssistant, fake_jamfin: FakeJamfin, content_id: str, args: dict[str, Any]
) -> None:
    """play_media sends play_item (Jamfin comes to the front on the TV)."""
    await hass.services.async_call(
        MP_DOMAIN,
        SERVICE_PLAY_MEDIA,
        {
            ATTR_ENTITY_ID: PLAYER,
            ATTR_MEDIA_CONTENT_ID: content_id,
            ATTR_MEDIA_CONTENT_TYPE: "movie",
        },
        blocking=True,
    )
    assert fake_jamfin.commands[-1]["command"] == "play_item"
    assert fake_jamfin.commands[-1]["args"] == args


async def test_chapter_select(hass: HomeAssistant, fake_jamfin: FakeJamfin) -> None:
    """The chapter select shows the current chapter and seeks to a picked one."""
    state = hass.states.get(CHAPTER)
    assert state.state == "The Door"
    assert state.attributes["options"] == ["Opening", "Chapter 2", "The Door"]
    await hass.services.async_call(
        SELECT_DOMAIN,
        SERVICE_SELECT_OPTION,
        {ATTR_ENTITY_ID: CHAPTER, ATTR_OPTION: "Chapter 2"},
        blocking=True,
    )
    assert fake_jamfin.commands[-1]["command"] == "seek"
    assert fake_jamfin.commands[-1]["args"] == {"position": 312.4}


async def test_movie_night(
    hass: HomeAssistant, init_integration: MockConfigEntry, fake_jamfin: FakeJamfin
) -> None:
    """The button and the action start movie night (theme optional)."""
    await hass.services.async_call(
        BUTTON_DOMAIN, SERVICE_PRESS, {ATTR_ENTITY_ID: MOVIE_NIGHT}, blocking=True
    )
    assert fake_jamfin.commands[-1]["command"] == "movienight_start"
    assert "args" not in fake_jamfin.commands[-1]
    await hass.services.async_call(
        DOMAIN,
        "start_movie_night",
        {ATTR_CONFIG_ENTRY_ID: init_integration.entry_id, "theme": "Heist night"},
        blocking=True,
    )
    assert fake_jamfin.commands[-1]["command"] == "movienight_start"
    assert fake_jamfin.commands[-1]["args"] == {"theme": "Heist night"}
