"""API v1.3: night posters, the art view, themes, chapters, Continue watching, intermission."""

from __future__ import annotations

from typing import Any

import probatio
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.typing import ClientSessionGenerator

from custom_components.jamfin.const import DOMAIN, EVENT_JAMFIN
from homeassistant.const import ATTR_CONFIG_ENTRY_ID
from homeassistant.core import HomeAssistant

from .conftest import state_of, wait_for
from .fake_jamfin import JPEG, FakeJamfin
from .test_entities import SEGMENT, _push

NIGHT = "sensor.example_tv_movie_night"
CHAPTER = "select.example_tv_chapter"
MOMENTS = "event.example_tv_jamfin_moments"
FILM_A = "5d6e7f8091a2b3c4d5e6f708192a3b4c"
FILM_B = "0a1b2c3d4e5f60718293a4b5c6d7e8f9"
RESUMED = "7c8d9e0f1a2b3c4d5e6f708192a3b4c5"

pytestmark = pytest.mark.usefixtures("init_integration")


def _poster(fake: FakeJamfin, film_id: str) -> dict[str, str]:
    return {
        "url": f"{fake.jellyfin_base}/Items/{film_id}/Images/Primary?tag=ab12&maxHeight=300",
        "proxy": f"/api/v1/art/poster/{film_id}",
    }


def _night_with_posters(fake: FakeJamfin) -> dict[str, Any]:
    state = fake.fixture_state("state_movienight.json")
    match = state["movienight"]["match"]
    match["a"]["poster"] = _poster(fake, FILM_A)
    match["b"]["poster"] = _poster(fake, FILM_B)
    return state


async def test_night_posters_through_home_assistant(
    hass: HomeAssistant, hass_client_no_auth: ClientSessionGenerator, fake_jamfin: FakeJamfin
) -> None:
    """matchup.a/b.poster are HA URLs with this run's token; nothing from Jellyfin leaks."""
    await _push(hass, fake_jamfin, _night_with_posters(fake_jamfin))
    attrs = hass.states.get(NIGHT).attributes
    poster = attrs["matchup"]["a"]["poster"]
    assert poster.startswith("/api/jamfin/") and f"/art/poster/{FILM_A}?token=" in poster
    assert attrs["matchup"]["b"]["poster"].endswith(poster.rsplit("?", 1)[1])
    assert attrs["champion"] is None
    assert fake_jamfin.jellyfin_base not in str(attrs) and "api_key" not in str(attrs)

    client = await hass_client_no_auth()
    resp = await client.get(poster)
    assert resp.status == 200
    assert await resp.read() == JPEG
    # No token, a wrong token, a film not on screen: refused
    assert (await client.get(poster.split("?")[0])).status == 401
    assert (await client.get(poster.split("?")[0] + "?token=nope")).status == 401
    other = poster.replace(FILM_A, RESUMED)
    assert (await client.get(other)).status == 404

    # The champion: same URL shape; the matchup's posters stop being served once it's gone
    state = _night_with_posters(fake_jamfin)
    state["movienight"]["champion"] = state["movienight"]["match"]["b"]
    state["movienight"]["match"] = None
    await _push(hass, fake_jamfin, state)
    attrs = hass.states.get(NIGHT).attributes
    assert attrs["champion"]["poster"].split("?")[0].endswith(f"/art/poster/{FILM_B}")
    assert (await client.get(attrs["champion"]["poster"])).status == 200
    assert (await client.get(poster)).status == 404


async def test_private_profile_gets_no_posters(
    hass: HomeAssistant, hass_client_no_auth: ClientSessionGenerator, fake_jamfin: FakeJamfin
) -> None:
    """A private profile: no poster attribute value, nothing served."""
    await _push(hass, fake_jamfin, _night_with_posters(fake_jamfin))
    poster = hass.states.get(NIGHT).attributes["matchup"]["a"]["poster"]
    state = _night_with_posters(fake_jamfin)
    state["profile"] = "private"
    await _push(hass, fake_jamfin, state)
    attrs = hass.states.get(NIGHT).attributes
    assert attrs["matchup"]["a"] == {"id": None, "title": None, "year": None, "poster": None}
    client = await hass_client_no_auth()
    assert (await client.get(poster)).status == 404


async def test_themes_attribute(
    hass: HomeAssistant, init_integration: MockConfigEntry, fake_jamfin: FakeJamfin
) -> None:
    """themes: [{id, name, group}] from movienight_themes, fetched when a night opens."""
    assert hass.states.get(NIGHT).attributes["themes"] == []
    fake_jamfin.command_results["movienight_themes"] = {
        "ok": True,
        "data": {
            "themes": [
                {"id": "any", "name": "Anything", "title": "Anything goes", "group": None},
                {"id": "c:heist", "name": "Heist", "title": "Heist night", "group": "Genre"},
                {"name": "no id: dropped"},
            ],
            "current": None,
        },
    }
    await _push(hass, fake_jamfin, _night_with_posters(fake_jamfin))
    client = init_integration.runtime_data
    await wait_for(hass, lambda: bool(client.themes))
    await hass.async_block_till_done()
    assert hass.states.get(NIGHT).attributes["themes"] == [
        {"id": "any", "name": "Anything", "group": None},
        {"id": "c:heist", "name": "Heist", "group": "Genre"},
    ]
    assert any(c["command"] == "movienight_themes" for c in fake_jamfin.commands)


async def test_chapter_list_attribute(hass: HomeAssistant, fake_jamfin: FakeJamfin) -> None:
    """The chapter select lists every chapter's start and name."""
    chapters = hass.states.get(CHAPTER).attributes["chapters"]
    assert [c["name"] for c in chapters] == ["Opening", "Chapter 2", "The Door"]
    assert chapters[1]["start"] == 312.4
    await _push(hass, fake_jamfin, fake_jamfin.fixture_state("state_idle.json"))
    assert hass.states.get(CHAPTER).attributes.get("chapters", []) == []


async def test_play_item_from_start(
    hass: HomeAssistant, init_integration: MockConfigEntry, fake_jamfin: FakeJamfin
) -> None:
    """from_start maps onto play_item's resume; it can't be combined with start_position."""
    for from_start, resume in ((True, False), (False, True)):
        await hass.services.async_call(
            DOMAIN,
            "play_item",
            {
                ATTR_CONFIG_ENTRY_ID: init_integration.entry_id,
                "jellyfin_item_id": RESUMED,
                "from_start": from_start,
            },
            blocking=True,
        )
        assert fake_jamfin.commands[-1]["args"] == {"id": RESUMED, "resume": resume}
    with pytest.raises(probatio.Invalid):
        await hass.services.async_call(
            DOMAIN,
            "play_item",
            {
                ATTR_CONFIG_ENTRY_ID: init_integration.entry_id,
                "jellyfin_item_id": RESUMED,
                "from_start": True,
                "start_position": 10,
            },
            blocking=True,
        )


async def test_browse_continue_watching(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    hass_client_no_auth: ClientSessionGenerator,
    fake_jamfin: FakeJamfin,
) -> None:
    """jamfin.browse returns resume position, runtime and HA picture URLs."""
    fake_jamfin.command_results["browse"] = {
        "ok": True,
        "data": {
            "path": "continue",
            "title": "Continue watching",
            "start": 0,
            "total": 1,
            "items": [
                {
                    "id": RESUMED,
                    "kind": "film",
                    "title": "The Lighthouse Keeper's Daughter",
                    "subtitle": None,
                    "year": 2011,
                    "playable": True,
                    "path": None,
                    "is_disc": False,
                    "position": 1834.0,
                    "runtime": 6000.0,
                    "played": False,
                    "images": {"poster": _poster(fake_jamfin, RESUMED)},
                }
            ],
        },
    }
    result = await hass.services.async_call(
        DOMAIN,
        "browse",
        {ATTR_CONFIG_ENTRY_ID: init_integration.entry_id, "path": "continue"},
        blocking=True,
        return_response=True,
    )
    assert fake_jamfin.commands[-1]["args"] == {"path": "continue", "start": 0, "limit": 50}
    assert result["title"] == "Continue watching"
    (item,) = result["items"]
    assert (item["position"], item["runtime"], item["played"]) == (1834.0, 6000.0, False)
    assert item["thumb"] is None and item["backdrop"] is None
    assert "images" not in item and fake_jamfin.jellyfin_base not in str(result)
    client = await hass_client_no_auth()
    resp = await client.get(item["poster"])
    assert resp.status == 200
    assert await resp.read() == JPEG


async def test_intermission(hass: HomeAssistant, fake_jamfin: FakeJamfin) -> None:
    """The intermission segment and event (Jamfin TV Beta)."""
    state = fake_jamfin.fixture_state("state_credits.json")
    state["segment"] = {"kind": "intermission", "start": 3600.0, "end": 3600.0, "action": "ask"}
    await _push(hass, fake_jamfin, state)
    assert state_of(hass, SEGMENT) == "intermission"

    bus: list[Any] = []
    hass.bus.async_listen(EVENT_JAMFIN, bus.append)
    await fake_jamfin.push_event(
        "intermission",
        {
            "jellyfin_item_id": FILM_A,
            "phase": "start",
            "position_ms": 3_600_000,
            "break_minutes": 10,
        },
    )
    await wait_for(hass, lambda: bool(bus))
    assert bus[-1].data["event"] == "intermission"
    await wait_for(
        hass, lambda: hass.states.get(MOMENTS).attributes.get("event_type") == "intermission"
    )
    assert hass.states.get(MOMENTS).attributes["phase"] == "start"
