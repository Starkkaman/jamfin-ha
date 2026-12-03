"""API v1.2: movie night (PROTOCOL.md 7.8, 8.6, 9.5) and player.preview (section 7.2)."""

from __future__ import annotations

import probatio
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.jamfin.const import DOMAIN, EVENT_JAMFIN
from homeassistant.const import ATTR_CONFIG_ENTRY_ID
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError

from .conftest import state_of, wait_for
from .fake_jamfin import FakeJamfin
from .test_entities import KIND, PLAYBACK, _push

NIGHT = "sensor.example_tv_movie_night"
MOMENTS = "event.example_tv_jamfin_moments"

pytestmark = pytest.mark.usefixtures("init_integration")


async def test_movie_night_sensor(hass: HomeAssistant, fake_jamfin: FakeJamfin) -> None:
    """Idle without a night; the phase and its attributes while one is open."""
    await _push(hass, fake_jamfin, fake_jamfin.fixture_state("state_idle.json"))
    assert state_of(hass, NIGHT) == "idle"
    assert hass.states.get(NIGHT).attributes["players"] == []
    await _push(hass, fake_jamfin, fake_jamfin.fixture_state("state_movienight.json"))
    night = hass.states.get(NIGHT)
    assert night.state == "reveal"
    attrs = night.attributes
    assert attrs["countdown_kind"] == "next"
    assert attrs["theme"] == "Heist night"
    assert attrs["picks_per_player"] == 2
    assert attrs["host"] == "Ana"
    assert (attrs["round"], attrs["match"], attrs["matches_in_round"]) == (1, 2, 4)
    assert attrs["players"][1] == {
        "name": "Bo",
        "emoji": "🐢",
        "colour": "#7fb7a4",
        "picked": 2,
        "of": 2,
        "away": True,
        "host": False,
    }
    assert attrs["matchup"]["a"]["title"] == "Paper Lantern"
    assert attrs["matchup"]["winner"] == "a"
    assert attrs["matchup"]["votes_a"] == 2
    assert attrs["join_url"].endswith("/j/EXAMPLETOKEN")
    # The night ends: idle again
    state = fake_jamfin.fixture_state("state_movienight.json")
    state["movienight"] = None
    await _push(hass, fake_jamfin, state)
    assert state_of(hass, NIGHT) == "idle"


async def test_movie_night_private(hass: HomeAssistant, fake_jamfin: FakeJamfin) -> None:
    """A private profile: phase and players, no film titles or ids."""
    state = fake_jamfin.fixture_state("state_movienight.json")
    state["profile"] = "private"
    await _push(hass, fake_jamfin, state)
    attrs = hass.states.get(NIGHT).attributes
    assert attrs["matchup"]["a"] == {"id": None, "title": None, "year": None, "poster": None}
    assert len(attrs["players"]) == 2


async def test_preview_keeps_playback_idle(hass: HomeAssistant, fake_jamfin: FakeJamfin) -> None:
    """A trailer plays as a preview: playback idle, preview attributes, media kind trailer."""
    events: list = []
    hass.bus.async_listen(EVENT_JAMFIN, events.append)
    await _push(hass, fake_jamfin, fake_jamfin.fixture_state("state_idle.json"))
    await _push(hass, fake_jamfin, fake_jamfin.fixture_state("state_preview.json"))
    playback = hass.states.get(PLAYBACK)
    assert playback.state == "idle"
    assert playback.attributes["preview_state"] == "playing"
    assert playback.attributes["preview_kind"] == "trailer"
    assert playback.attributes["preview_title"] == "Paper Lantern"
    assert state_of(hass, KIND) == "trailer"
    assert not [e for e in events if e.data.get("derived")]
    private = fake_jamfin.fixture_state("state_preview.json")
    private["profile"] = "private"
    private["player"]["preview"] = {"state": "playing", "kind": "trailer"}
    await _push(hass, fake_jamfin, private)
    assert hass.states.get(PLAYBACK).attributes["preview_title"] is None
    assert hass.states.get(PLAYBACK).state == "idle"


async def test_movie_night_events(hass: HomeAssistant, fake_jamfin: FakeJamfin) -> None:
    """movienight_lobby / movienight_round reach the event entity and the bus."""
    events: list = []
    hass.bus.async_listen(EVENT_JAMFIN, events.append)
    await fake_jamfin.push_event(
        "movienight_lobby", {"action": "join", "name": "Cy", "players": 3, "phase": "lobby"}
    )
    await wait_for(
        hass, lambda: hass.states.get(MOMENTS).attributes.get("event_type") == "movienight_lobby"
    )
    assert hass.states.get(MOMENTS).attributes["name"] == "Cy"
    await fake_jamfin.push_event("movienight_round", {"round": 1, "match": 2, "of": 4})
    await wait_for(
        hass, lambda: hass.states.get(MOMENTS).attributes.get("event_type") == "movienight_round"
    )
    assert [e.data["event"] for e in events] == ["movienight_lobby", "movienight_round"]
    assert events[1].data["data"] == {"round": 1, "match": 2, "of": 4}


async def test_movie_night_actions(
    hass: HomeAssistant, init_integration: MockConfigEntry, fake_jamfin: FakeJamfin
) -> None:
    """start_movie_night options, movienight_control and movienight_trailer."""
    entry = {ATTR_CONFIG_ENTRY_ID: init_integration.entry_id}
    await hass.services.async_call(
        DOMAIN,
        "start_movie_night",
        {
            **entry,
            "theme": "heist",
            "picks_per_player": 2,
            "max_rating": "PG-13",
            "max_minutes": 150,
            "unwatched_only": True,
        },
        blocking=True,
    )
    assert fake_jamfin.commands[-1]["command"] == "movienight_start"
    assert fake_jamfin.commands[-1]["args"] == {
        "theme": "heist",
        "picks_per_player": 2,
        "max_rating": "PG-13",
        "max_minutes": 150,
        "unwatched_only": True,
    }
    await hass.services.async_call(
        DOMAIN, "movienight_control", {**entry, "command": "show_now"}, blocking=True
    )
    assert fake_jamfin.commands[-1]["command"] == "movienight_control"
    assert fake_jamfin.commands[-1]["args"] == {"command": "show_now"}
    await hass.services.async_call(
        DOMAIN, "movienight_trailer", {**entry, "side": "b"}, blocking=True
    )
    assert fake_jamfin.commands[-1]["args"] == {"side": "b"}
    fake_jamfin.command_results["movienight_control"] = {
        "ok": False,
        "error": {"code": "not_now", "message": "Not at that step."},
    }
    with pytest.raises(HomeAssistantError) as err:
        await hass.services.async_call(
            DOMAIN, "movienight_control", {**entry, "command": "revote"}, blocking=True
        )
    assert err.value.translation_key == "command_not_now"
    count = len(fake_jamfin.commands)
    with pytest.raises(probatio.Invalid):
        await hass.services.async_call(
            DOMAIN, "movienight_control", {**entry, "command": "vote"}, blocking=True
        )
    with pytest.raises(probatio.Invalid):
        await hass.services.async_call(
            DOMAIN, "start_movie_night", {**entry, "max_minutes": 10}, blocking=True
        )
    assert len(fake_jamfin.commands) == count
