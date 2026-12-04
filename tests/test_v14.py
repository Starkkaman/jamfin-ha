"""API v1.4: profiles, profile / force / trailer, link_account, launch + retry (invented names)."""

from __future__ import annotations

from typing import Any
from unittest.mock import patch

import probatio
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.typing import ClientSessionGenerator

from custom_components.jamfin.const import (
    CONF_LAUNCH_ENTITY,
    CONF_LAUNCH_OPTION,
    CONF_MEDIA_PLAYER,
    DOMAIN,
    EVENT_JAMFIN,
)
from custom_components.jamfin.models import same_id
from homeassistant.const import ATTR_CONFIG_ENTRY_ID
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import HomeAssistantError

from .conftest import state_of, wait_for
from .fake_jamfin import JPEG, FakeJamfin
from .test_entities import _push

PROFILE = "sensor.example_tv_profile"
MOMENTS = "event.example_tv_jamfin_moments"
ROBIN = "a1b2c3d4e5f60718293a4b5c6d7e8f90"
SAM = "0f1e2d3c4b5a69788796a5b4c3d2e1f0"
FILM = "5d6e7f8091a2b3c4d5e6f708192a3b4c"


def _with_profiles(fake: FakeJamfin, *, active: str | None = ROBIN) -> dict[str, Any]:
    state = fake.fixture_state("state_idle.json")
    state["profiles"] = [
        {
            "id": ROBIN,
            "name": "Robin",
            "picture": {
                "url": f"{fake.jellyfin_base}/Users/{ROBIN}/Images/Primary"
                "?tag=5be0c1&maxHeight=360",
                "proxy": f"/api/v1/art/profile/{ROBIN}",
            },
        },
        {"id": SAM, "name": "Sam", "picture": None},
    ]
    names = {ROBIN: "Robin", SAM: "Sam"}
    state["active_profile"] = {"id": active, "name": names[active]} if active else None
    state["server"] = {
        "id": "0b5c6d7e8f9a0b1c2d3e4f5a6b7c8d9e",
        "name": "Home server",
        "url": "http://10.0.0.10:8096",
        "addresses": ["http://10.0.0.10:8096", "https://media.example.org"],
    }
    return state


def _entry_id(hass: HomeAssistant) -> str:
    return hass.config_entries.async_entries(DOMAIN)[0].entry_id


def _fail(fake: FakeJamfin, command: str, code: str, **data: Any) -> None:
    error: dict[str, Any] = {"code": code, "message": "No."}
    if data:
        error["data"] = data
    fake.command_results[command] = {"ok": False, "error": error}


@pytest.mark.usefixtures("init_integration")
async def test_profiles_and_server_attributes(
    hass: HomeAssistant, hass_client_no_auth: ClientSessionGenerator, fake_jamfin: FakeJamfin
) -> None:
    """profiles (pictures through HA), active_profile and server on the profile sensor."""
    await _push(hass, fake_jamfin, _with_profiles(fake_jamfin))
    attrs = hass.states.get(PROFILE).attributes
    assert [p["name"] for p in attrs["profiles"]] == ["Robin", "Sam"]
    picture = attrs["profiles"][0]["picture"]
    assert picture.startswith("/api/jamfin/") and f"/art/profile/{ROBIN}?token=" in picture
    assert attrs["profiles"][1]["picture"] is None
    assert attrs["active_profile"] == {"id": ROBIN, "name": "Robin"}
    assert attrs["server"]["url"] == "http://10.0.0.10:8096"
    assert len(attrs["server"]["addresses"]) == 2
    assert fake_jamfin.jellyfin_base not in str(attrs)
    # The same on the media player (where the HA add-on reads them)
    player = hass.states.get("media_player.example_tv").attributes
    for key in ("profiles", "active_profile", "server"):
        assert player[key] == attrs[key]

    client = await hass_client_no_auth()
    resp = await client.get(picture)
    assert resp.status == 200
    assert await resp.read() == JPEG
    # Nobody else's picture through the view
    resp = await client.get(picture.replace(ROBIN, SAM))
    assert resp.status == 404

    # A private profile is still named as active (privacy hides what plays, not who)
    state = _with_profiles(fake_jamfin)
    state["profile"] = "private"
    await _push(hass, fake_jamfin, state)
    attrs = hass.states.get(PROFILE).attributes
    assert state_of(hass, PROFILE) == "private"
    assert attrs["active_profile"] == {"id": ROBIN, "name": "Robin"}


@pytest.mark.usefixtures("init_integration")
async def test_play_item_with_profile_force_trailer(
    hass: HomeAssistant, fake_jamfin: FakeJamfin
) -> None:
    """profile / force / trailer go to play_item and movienight_start as given."""
    await hass.services.async_call(
        DOMAIN,
        "play_item",
        {
            ATTR_CONFIG_ENTRY_ID: _entry_id(hass),
            "jellyfin_item_id": FILM,
            "profile": SAM,
            "force": True,
        },
        blocking=True,
    )
    assert fake_jamfin.commands[-1]["args"] == {"id": FILM, "profile": SAM, "force": True}
    await hass.services.async_call(
        DOMAIN,
        "play_item",
        {
            ATTR_CONFIG_ENTRY_ID: _entry_id(hass),
            "jellyfin_item_id": FILM,
            "trailer": True,
            "from_start": True,
        },
        blocking=True,
    )
    assert fake_jamfin.commands[-1]["args"] == {"id": FILM, "trailer": True}
    await hass.services.async_call(
        DOMAIN,
        "start_movie_night",
        {ATTR_CONFIG_ENTRY_ID: _entry_id(hass), "theme": "Heist night", "profile": ROBIN},
        blocking=True,
    )
    assert fake_jamfin.commands[-1]["command"] == "movienight_start"
    assert fake_jamfin.commands[-1]["args"] == {"theme": "Heist night", "profile": ROBIN}


@pytest.mark.usefixtures("init_integration")
async def test_busy_other_profile_error(hass: HomeAssistant, fake_jamfin: FakeJamfin) -> None:
    """Another profile's playback: who watches what and where, as placeholders."""
    _fail(
        fake_jamfin,
        "play_item",
        "busy_other_profile",
        profile_name="Robin",
        title="Paper Lantern",
        position_s=1834.0,
    )
    with pytest.raises(HomeAssistantError) as err:
        await hass.services.async_call(
            DOMAIN,
            "play_item",
            {ATTR_CONFIG_ENTRY_ID: _entry_id(hass), "jellyfin_item_id": FILM, "profile": SAM},
            blocking=True,
        )
    assert err.value.translation_key == "command_busy_other_profile"
    placeholders = err.value.translation_placeholders
    assert (placeholders["profile_name"], placeholders["title"], placeholders["position"]) == (
        "Robin",
        "Paper Lantern",
        "30:34",
    )
    assert err.value.jamfin_data["position_s"] == 1834.0

    # A private profile: no title
    _fail(
        fake_jamfin,
        "play_item",
        "busy_other_profile",
        profile_name="Robin",
        title=None,
        position_s=4000,
    )
    with pytest.raises(HomeAssistantError) as err:
        await hass.services.async_call(
            DOMAIN,
            "play_item",
            {ATTR_CONFIG_ENTRY_ID: _entry_id(hass), "jellyfin_item_id": FILM, "profile": SAM},
            blocking=True,
        )
    assert err.value.translation_placeholders["title"] == "something"
    assert err.value.translation_placeholders["position"] == "1:06:40"

    _fail(fake_jamfin, "play_item", "no_trailer")
    with pytest.raises(HomeAssistantError) as err:
        await hass.services.async_call(
            DOMAIN,
            "play_item",
            {ATTR_CONFIG_ENTRY_ID: _entry_id(hass), "jellyfin_item_id": FILM, "trailer": True},
            blocking=True,
        )
    assert err.value.translation_key == "command_no_trailer"


@pytest.mark.usefixtures("init_integration")
async def test_link_account(hass: HomeAssistant, fake_jamfin: FakeJamfin) -> None:
    """The command, its answer, refusals, and the outcome event on the bus and the entity."""
    fake_jamfin.command_results["link_account"] = {
        "ok": True,
        "data": {"status": "prompted", "timeout_s": 60},
    }
    response = await hass.services.async_call(
        DOMAIN,
        "link_account",
        {
            ATTR_CONFIG_ENTRY_ID: _entry_id(hass),
            "code": " 123456 ",
            "profile": SAM,
            "requester": "Ada",
        },
        blocking=True,
        return_response=True,
    )
    assert response == {"status": "prompted", "timeout_s": 60}
    assert fake_jamfin.commands[-1]["args"] == {
        "code": "123456",
        "profile": SAM,
        "requester": "Ada",
    }

    # No requester: the calling user's name, else "Home Assistant"
    await hass.services.async_call(
        DOMAIN,
        "link_account",
        {ATTR_CONFIG_ENTRY_ID: _entry_id(hass), "code": "654321", "profile": SAM},
        blocking=True,
    )
    assert fake_jamfin.commands[-1]["args"]["requester"] == "Home Assistant"

    with pytest.raises(probatio.Invalid):
        await hass.services.async_call(
            DOMAIN,
            "link_account",
            {ATTR_CONFIG_ENTRY_ID: _entry_id(hass), "code": "12", "profile": SAM},
            blocking=True,
        )
    for code, key in (
        ("rate_limited", "link_rate_limited"),
        ("busy", "link_busy"),
        ("not_in_foreground", "link_not_in_foreground"),
        # Jamfin TV 0.9.4: an unknown profile is unknown_profile; 0.9.3 said no_profile
        ("unknown_profile", "link_unknown_profile"),
        ("no_profile", "link_unknown_profile"),
        ("internal", "command_failed"),
    ):
        _fail(fake_jamfin, "link_account", code)
        with pytest.raises(HomeAssistantError) as err:
            await hass.services.async_call(
                DOMAIN,
                "link_account",
                {ATTR_CONFIG_ENTRY_ID: _entry_id(hass), "code": "123456", "profile": SAM},
                blocking=True,
            )
        assert err.value.translation_key == key
        # Jamfin's own message is part of every link_account error
        assert "No." in str(err.value)
        assert err.value.jamfin_code == code
    _fail(fake_jamfin, "link_account", "unknown_profile")
    with pytest.raises(HomeAssistantError) as err:
        await hass.services.async_call(
            DOMAIN,
            "link_account",
            {ATTR_CONFIG_ENTRY_ID: _entry_id(hass), "code": "123456", "profile": SAM},
            blocking=True,
        )
    assert str(err.value) == "That Jellyfin profile isn't signed in on Example TV. Jamfin: No."
    # Other commands keep "pick a profile first" for no_profile
    _fail(fake_jamfin, "play_item", "no_profile")
    with pytest.raises(HomeAssistantError) as err:
        await hass.services.async_call(
            DOMAIN,
            "play_item",
            {ATTR_CONFIG_ENTRY_ID: _entry_id(hass), "jellyfin_item_id": FILM, "profile": SAM},
            blocking=True,
        )
    assert err.value.translation_key == "command_no_profile"

    bus: list[Any] = []
    hass.bus.async_listen(EVENT_JAMFIN, bus.append)
    await fake_jamfin.push_event(
        "link_account", {"result": "approved", "profile": SAM, "requester": "Ada"}
    )
    await wait_for(hass, lambda: bool(bus))
    assert bus[-1].data["event"] == "link_account"
    assert bus[-1].data["data"] == {"result": "approved", "profile": SAM, "requester": "Ada"}
    await wait_for(
        hass, lambda: hass.states.get(MOMENTS).attributes.get("event_type") == "link_account"
    )
    assert hass.states.get(MOMENTS).attributes["result"] == "approved"


# ---------------------------------------------------------------- launch + retry


@pytest.fixture
async def launch_entry(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    fake_jamfin: FakeJamfin,
    request: pytest.FixtureRequest,
) -> MockConfigEntry:
    """The entry with a launch entity in its options (param: entity id, option)."""
    entity_id, option = request.param
    options: dict[str, Any] = {CONF_MEDIA_PLAYER: True, CONF_LAUNCH_ENTITY: entity_id}
    if option:
        options[CONF_LAUNCH_OPTION] = option
    mock_config_entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(mock_config_entry, options=options)
    assert await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()
    return mock_config_entry


def _background(fake: FakeJamfin) -> dict[str, Any]:
    state = _with_profiles(fake)
    state["app"] = {"state": "background", "screen": None}
    return state


@pytest.mark.parametrize("launch_entry", [("button.tv_jamfin", None)], indirect=True)
async def test_not_in_foreground_launches_and_retries(
    hass: HomeAssistant, launch_entry: MockConfigEntry, fake_jamfin: FakeJamfin
) -> None:
    """not_in_foreground: press the launch button, wait for Jamfin in front, send once more."""
    await _push(hass, fake_jamfin, _background(fake_jamfin))
    presses: list[ServiceCall] = []

    async def _press(call: ServiceCall) -> None:
        presses.append(call)
        hass.async_create_task(fake_jamfin.push_state(_with_profiles(fake_jamfin)))

    hass.services.async_register("button", "press", _press)
    await hass.services.async_call(
        DOMAIN,
        "play_item",
        {ATTR_CONFIG_ENTRY_ID: launch_entry.entry_id, "jellyfin_item_id": FILM},
        blocking=True,
    )
    assert [c.data["entity_id"] for c in presses] == ["button.tv_jamfin"]
    plays = [c for c in fake_jamfin.commands if c["command"] == "play_item"]
    assert len(plays) == 2


@pytest.mark.parametrize("launch_entry", [("select.tv_apps", None)], indirect=True)
async def test_offline_launches_with_the_select_and_waits_for_hello(
    hass: HomeAssistant, launch_entry: MockConfigEntry, fake_jamfin: FakeJamfin
) -> None:
    """Jamfin offline: pick the select's Jamfin option, wait for the next hello, retry."""
    hass.states.async_set(
        "select.tv_apps", "Live TV", {"options": ["Live TV", "Jamfin TV", "Settings"]}
    )
    client = launch_entry.runtime_data
    picks: list[ServiceCall] = []

    async def _select(call: ServiceCall) -> None:
        picks.append(call)
        fake_jamfin.reject_ws_status = None

    hass.services.async_register("select", "select_option", _select)
    with patch("custom_components.jamfin.client.BACKOFF_STEPS", (0.3, 0.3, 0.3, 0.3)):
        fake_jamfin.reject_ws_status = 503
        await fake_jamfin.close_sockets(1001)
        await wait_for(hass, lambda: not client.connected)
        connects = fake_jamfin.ws_connects
        await client_go_home(hass, launch_entry)
    assert [c.data["option"] for c in picks] == ["Jamfin TV"]
    assert fake_jamfin.ws_connects > connects
    assert fake_jamfin.commands[-1]["command"] == "go_home"


async def client_go_home(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    """go_home through the shared send path (what every action and entity uses)."""
    from custom_components.jamfin.entity import async_send_command

    await async_send_command(entry.runtime_data, "go_home")


@pytest.mark.parametrize("launch_entry", [("button.tv_jamfin", None)], indirect=True)
async def test_launch_that_never_answers_raises_the_original_error(
    hass: HomeAssistant, launch_entry: MockConfigEntry, fake_jamfin: FakeJamfin
) -> None:
    """No hello / front within the wait: the original not_in_foreground error, one try only."""
    await _push(hass, fake_jamfin, _background(fake_jamfin))
    presses: list[ServiceCall] = []

    async def _press(call: ServiceCall) -> None:
        presses.append(call)

    hass.services.async_register("button", "press", _press)
    with (
        patch("custom_components.jamfin.entity.LAUNCH_WAIT", 0.2),
        pytest.raises(HomeAssistantError) as err,
    ):
        await hass.services.async_call(
            DOMAIN,
            "play_item",
            {ATTR_CONFIG_ENTRY_ID: launch_entry.entry_id, "jellyfin_item_id": FILM},
            blocking=True,
        )
    assert err.value.translation_key == "command_not_in_foreground"
    assert len(presses) == 1
    assert len([c for c in fake_jamfin.commands if c["command"] == "play_item"]) == 1


@pytest.mark.usefixtures("init_integration")
async def test_without_a_launch_entity_nothing_is_launched(
    hass: HomeAssistant, fake_jamfin: FakeJamfin
) -> None:
    """No option: the error as before, no retry."""
    await _push(hass, fake_jamfin, _background(fake_jamfin))
    with pytest.raises(HomeAssistantError) as err:
        await hass.services.async_call(
            DOMAIN,
            "play_item",
            {ATTR_CONFIG_ENTRY_ID: _entry_id(hass), "jellyfin_item_id": FILM},
            blocking=True,
        )
    assert err.value.translation_key == "command_not_in_foreground"
    assert len([c for c in fake_jamfin.commands if c["command"] == "play_item"]) == 1


def test_profile_ids_match_without_case_or_dashes() -> None:
    """Jellyfin ids come as 32 hex and as dashed UUIDs, in either case."""
    dashed = f"{SAM[:8]}-{SAM[8:12]}-{SAM[12:16]}-{SAM[16:20]}-{SAM[20:]}"
    assert same_id(dashed, SAM)
    assert same_id(SAM.upper(), dashed)
    assert same_id(dashed.upper(), SAM)
    assert not same_id(SAM, ROBIN)
    assert not same_id(None, None)
    assert not same_id("", "")
