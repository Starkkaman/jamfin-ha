"""0.5.2: the cached server / profiles while the TV is off; the power-on entity (invented names)."""

from __future__ import annotations

from typing import Any
from unittest.mock import patch

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.jamfin.const import (
    CONF_CACHED_PROFILES,
    CONF_CACHED_SERVER,
    CONF_LAUNCH_ENTITY,
    CONF_MEDIA_PLAYER,
    CONF_POWER_ENTITY,
    DOMAIN,
)
from custom_components.jamfin.entity import async_send_command
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import HomeAssistantError

from .conftest import state_of, wait_for
from .fake_jamfin import FakeJamfin
from .test_entities import _push
from .test_v14 import ROBIN, SAM, _with_profiles

PLAYER = "media_player.example_tv"
PROFILE = "sensor.example_tv_profile"
SERVER = {
    "id": "0b5c6d7e8f9a0b1c2d3e4f5a6b7c8d9e",
    "name": "Home server",
    "url": "http://10.0.0.10:8096",
    "addresses": ["http://10.0.0.10:8096", "https://media.example.org"],
}
PROFILES = [{"id": ROBIN, "name": "Robin"}, {"id": SAM, "name": "Sam"}]


async def _go_offline(hass: HomeAssistant, entry: MockConfigEntry, fake: FakeJamfin) -> None:
    fake.reject_ws_status = 503
    await fake.close_sockets(1001)
    await wait_for(hass, lambda: not entry.runtime_data.connected)


# ---------------------------------------------------------------- cache


async def test_cache_is_written_on_change_only(
    hass: HomeAssistant, init_integration: MockConfigEntry, fake_jamfin: FakeJamfin
) -> None:
    """The first server / profiles are stored; the same values again are not written."""
    await _push(hass, fake_jamfin, _with_profiles(fake_jamfin))
    assert init_integration.data[CONF_CACHED_SERVER] == SERVER
    assert init_integration.data[CONF_CACHED_PROFILES] == PROFILES
    with patch.object(
        hass.config_entries, "async_update_entry", wraps=hass.config_entries.async_update_entry
    ) as update:
        await _push(hass, fake_jamfin, _with_profiles(fake_jamfin, active=SAM))
        assert update.call_count == 0
        state = _with_profiles(fake_jamfin)
        state["profiles"] = state["profiles"][:1]
        state["server"] = {**SERVER, "url": "https://media.example.org"}
        await _push(hass, fake_jamfin, state)
        assert update.call_count == 1
    assert init_integration.data[CONF_CACHED_PROFILES] == PROFILES[:1]
    assert init_integration.data[CONF_CACHED_SERVER]["url"] == "https://media.example.org"


async def test_cached_values_are_served_offline(
    hass: HomeAssistant, init_integration: MockConfigEntry, fake_jamfin: FakeJamfin
) -> None:
    """Online: live values, jamfin_online true. Offline: the cache, no active profile."""
    await _push(hass, fake_jamfin, _with_profiles(fake_jamfin))
    for entity_id in (PLAYER, PROFILE):
        attrs = hass.states.get(entity_id).attributes
        assert attrs["jamfin_online"] is True
        assert attrs["active_profile"] == {"id": ROBIN, "name": "Robin"}
    await _go_offline(hass, init_integration, fake_jamfin)
    await hass.async_block_till_done()
    assert state_of(hass, PLAYER) == "off"
    assert state_of(hass, PROFILE) == "unknown"
    for entity_id in (PLAYER, PROFILE):
        attrs = hass.states.get(entity_id).attributes
        assert attrs["jamfin_online"] is False
        assert attrs["server"] == SERVER
        assert attrs["profiles"] == [p | {"picture": None} for p in PROFILES]
        assert attrs["active_profile"] is None


async def test_cache_survives_a_restart(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry, fake_jamfin: FakeJamfin
) -> None:
    """Set up with the TV off: the stored server and profiles are there from the start."""
    mock_config_entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(
        mock_config_entry,
        data={
            **mock_config_entry.data,
            CONF_CACHED_SERVER: SERVER,
            CONF_CACHED_PROFILES: [*PROFILES, {"name": "no id"}],
        },
    )
    fake_jamfin.reject_ws_status = 503
    with patch("custom_components.jamfin.SETUP_FIRST_CONNECT_WAIT", 0.2):
        assert await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()
    attrs = hass.states.get(PLAYER).attributes
    assert attrs["jamfin_online"] is False
    assert attrs["server"] == SERVER
    assert [p["id"] for p in attrs["profiles"]] == [ROBIN, SAM]


async def test_no_cache_offline(
    hass: HomeAssistant, init_integration: MockConfigEntry, fake_jamfin: FakeJamfin
) -> None:
    """A TV that never reported a server (before API v1.4): empty values, still offline flag."""
    await _go_offline(hass, init_integration, fake_jamfin)
    await hass.async_block_till_done()
    attrs = hass.states.get(PLAYER).attributes
    assert attrs["jamfin_online"] is False
    assert attrs["server"] is None
    assert attrs["profiles"] == []


# ---------------------------------------------------------------- power-on


@pytest.fixture
async def power_entry(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    fake_jamfin: FakeJamfin,
    request: pytest.FixtureRequest,
) -> MockConfigEntry:
    """The entry with a power-on entity (param: power entity, launch entity or None)."""
    power, launch = request.param
    options: dict[str, Any] = {CONF_MEDIA_PLAYER: True, CONF_POWER_ENTITY: power}
    if launch:
        options[CONF_LAUNCH_ENTITY] = launch
    mock_config_entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(mock_config_entry, options=options)
    assert await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()
    await _go_offline(hass, mock_config_entry, fake_jamfin)
    return mock_config_entry


@pytest.mark.parametrize("power_entry", [("switch.tv_power", "button.tv_jamfin")], indirect=True)
async def test_switch_powers_on_then_launches_and_retries(
    hass: HomeAssistant, power_entry: MockConfigEntry, fake_jamfin: FakeJamfin
) -> None:
    """switch.turn_on, wait for on, press the launch button, wait for the hello, retry."""
    hass.states.async_set("switch.tv_power", "off")
    calls: list[str] = []

    async def _turn_on(call: ServiceCall) -> None:
        calls.append(f"switch.turn_on {call.data['entity_id']}")
        hass.states.async_set("switch.tv_power", "on")

    async def _press(call: ServiceCall) -> None:
        calls.append(f"button.press {call.data['entity_id']}")
        fake_jamfin.reject_ws_status = None

    hass.services.async_register("switch", "turn_on", _turn_on)
    hass.services.async_register("button", "press", _press)
    with patch("custom_components.jamfin.entity.POWER_POKE_INTERVAL", 0.05):
        await async_send_command(power_entry.runtime_data, "go_home")
    assert calls == ["switch.turn_on switch.tv_power", "button.press button.tv_jamfin"]
    assert fake_jamfin.commands[-1]["command"] == "go_home"


@pytest.mark.parametrize("power_entry", [("script.tv_on", None)], indirect=True)
async def test_script_powers_on_and_jamfin_comes_up_by_itself(
    hass: HomeAssistant, power_entry: MockConfigEntry, fake_jamfin: FakeJamfin
) -> None:
    """script.turn_on; Jamfin answers during the settle time; no launch entity needed."""
    calls: list[ServiceCall] = []

    async def _script(call: ServiceCall) -> None:
        calls.append(call)
        fake_jamfin.reject_ws_status = None

    hass.services.async_register("script", "turn_on", _script)
    with patch("custom_components.jamfin.entity.POWER_POKE_INTERVAL", 0.05):
        await async_send_command(power_entry.runtime_data, "go_home")
    assert [c.data["entity_id"] for c in calls] == ["script.tv_on"]
    assert fake_jamfin.commands[-1]["command"] == "go_home"


@pytest.mark.parametrize("power_entry", [("media_player.tv", None)], indirect=True)
async def test_tv_that_does_not_come_on_raises_offline(
    hass: HomeAssistant, power_entry: MockConfigEntry, fake_jamfin: FakeJamfin
) -> None:
    """media_player.turn_on, but the TV stays off: offline, nothing sent."""
    hass.states.async_set("media_player.tv", "off")
    calls: list[ServiceCall] = []

    async def _turn_on(call: ServiceCall) -> None:
        calls.append(call)

    hass.services.async_register("media_player", "turn_on", _turn_on)
    sent = len(fake_jamfin.commands)
    with (
        patch("custom_components.jamfin.entity.POWER_WAIT", 0.3),
        pytest.raises(HomeAssistantError) as err,
    ):
        await async_send_command(power_entry.runtime_data, "go_home")
    assert err.value.translation_key == "offline"
    assert err.value.translation_placeholders["name"] == "Example TV"
    assert len(calls) == 1
    assert len(fake_jamfin.commands) == sent


@pytest.mark.parametrize("power_entry", [("button.tv_power", None)], indirect=True)
async def test_jamfin_that_never_answers_after_power_on_raises_offline(
    hass: HomeAssistant, power_entry: MockConfigEntry, fake_jamfin: FakeJamfin
) -> None:
    """The TV is pressed on but Jamfin never says hello: offline after the waits."""
    hass.services.async_register("button", "press", lambda call: None)
    with (
        patch("custom_components.jamfin.entity.POWER_SETTLE", 0.1),
        patch("custom_components.jamfin.entity.LAUNCH_WAIT", 0.2),
        pytest.raises(HomeAssistantError) as err,
    ):
        await async_send_command(power_entry.runtime_data, "go_home")
    assert err.value.translation_key == "offline"


async def test_options_flow_power_entity(
    hass: HomeAssistant, init_integration: MockConfigEntry
) -> None:
    """The power-on entity is an option next to the launch entity."""
    result = await hass.config_entries.options.async_init(init_integration.entry_id)
    assert result["type"] is FlowResultType.FORM
    assert CONF_POWER_ENTITY in result["data_schema"].schema
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {CONF_MEDIA_PLAYER: True, CONF_POWER_ENTITY: "switch.tv_power"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert init_integration.options[CONF_POWER_ENTITY] == "switch.tv_power"
    assert hass.config_entries.async_get_entry(init_integration.entry_id).domain == DOMAIN


# ---------------------------------------------------------------- can_launch


@pytest.mark.parametrize(
    ("extra", "expected"),
    [
        ({}, False),
        ({CONF_LAUNCH_ENTITY: "button.tv_jamfin"}, True),
        ({CONF_POWER_ENTITY: "switch.tv_power"}, True),
    ],
)
async def test_can_launch(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    fake_jamfin: FakeJamfin,
    extra: dict[str, Any],
    expected: bool,
) -> None:
    """can_launch follows the options, also after an options change (entry reload)."""
    mock_config_entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(mock_config_entry, options={CONF_MEDIA_PLAYER: True})
    assert await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get(PLAYER).attributes["can_launch"] is False

    hass.config_entries.async_update_entry(
        mock_config_entry, options={CONF_MEDIA_PLAYER: True, **extra}
    )
    assert await hass.config_entries.async_reload(mock_config_entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get(PLAYER).attributes["can_launch"] is expected
