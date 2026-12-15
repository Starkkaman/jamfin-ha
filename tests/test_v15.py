"""API v1.5: jamfin.notify (a card on the TV; invented names)."""

from __future__ import annotations

from typing import Any

import probatio
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.jamfin.const import CONF_LAUNCH_ENTITY, CONF_MEDIA_PLAYER, DOMAIN
from homeassistant.const import ATTR_CONFIG_ENTRY_ID
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError

from .fake_jamfin import FakeJamfin

CAMERA = "http://10.0.0.5:8123/api/camera_proxy/camera.front_door?token=abc"


@pytest.fixture
async def notify_entry(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry, fake_jamfin: FakeJamfin
) -> MockConfigEntry:
    """A TV whose hello offers notify (API v1.5), with a launch entity that must stay unused."""
    fake_jamfin.hello["api_minor"] = 5
    fake_jamfin.hello["capabilities"]["commands"].append("notify")
    fake_jamfin.hello["capabilities"]["features"].append("notify")
    mock_config_entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(
        mock_config_entry,
        options={CONF_MEDIA_PLAYER: True, CONF_LAUNCH_ENTITY: "button.tv_jamfin"},
    )
    assert await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()
    return mock_config_entry


async def _notify(hass: HomeAssistant, entry: MockConfigEntry, **data: Any) -> Any:
    return await hass.services.async_call(
        DOMAIN,
        "notify",
        {ATTR_CONFIG_ENTRY_ID: entry.entry_id, **data},
        blocking=True,
        return_response=True,
    )


def _fail(fake: FakeJamfin, code: str, **data: Any) -> None:
    error: dict[str, Any] = {"code": code, "message": "No."}
    if data:
        error["data"] = data
    fake.command_results["notify"] = {"ok": False, "error": error}


async def test_notify_sends_the_card(
    hass: HomeAssistant, notify_entry: MockConfigEntry, fake_jamfin: FakeJamfin
) -> None:
    """Defaults filled in, text trimmed, the TV's answer returned."""
    fake_jamfin.command_results["notify"] = {
        "ok": True,
        "data": {"status": "shown", "id": "n1", "image": True},
    }
    response = await _notify(
        hass,
        notify_entry,
        title=" Front door ",
        message="Someone is at the door",
        image_url=CAMERA,
        pause=True,
    )
    assert response == {"status": "shown", "id": "n1", "image": True}
    assert fake_jamfin.commands[-1]["command"] == "notify"
    assert fake_jamfin.commands[-1]["args"] == {
        "title": "Front door",
        "message": "Someone is at the door",
        "image_url": CAMERA,
        "pause": True,
        "urgent": False,
        "timeout_s": 10,
    }

    # Movie night: quiet (nothing shown, no error)
    fake_jamfin.command_results["notify"] = {
        "ok": True,
        "data": {"status": "quiet", "id": None, "image": None},
    }
    response = await _notify(hass, notify_entry, title="Washer", message="Done", timeout_s=30)
    assert response == {"status": "quiet", "id": None, "image": None}
    assert "image_url" not in fake_jamfin.commands[-1]["args"]
    assert fake_jamfin.commands[-1]["args"]["timeout_s"] == 30


@pytest.mark.parametrize(
    "data",
    [
        {"title": "", "message": "x"},
        {"title": "x" * 81, "message": "x"},
        {"title": "T", "message": "x" * 301},
        {"title": "T", "message": "m", "image_url": "ftp://10.0.0.5/a.jpg"},
        {"title": "T", "message": "m", "timeout_s": 2},
        {"title": "T", "message": "m", "timeout_s": 121},
    ],
)
async def test_notify_refuses_bad_fields(
    hass: HomeAssistant, notify_entry: MockConfigEntry, data: dict[str, Any]
) -> None:
    """The schema mirrors the TV's limits."""
    with pytest.raises(probatio.Invalid):
        await _notify(hass, notify_entry, **data)


async def test_notify_errors_and_no_launch(
    hass: HomeAssistant, notify_entry: MockConfigEntry, fake_jamfin: FakeJamfin
) -> None:
    """Refusals get their own messages; not_in_foreground never starts Jamfin."""
    presses: list[ServiceCall] = []

    async def _press(call: ServiceCall) -> None:
        presses.append(call)

    hass.services.async_register("button", "press", _press)
    for code, key in (
        ("queue_full", "notify_queue_full"),
        ("rate_limited", "notify_rate_limited"),
        ("not_in_foreground", "notify_not_in_foreground"),
        ("unsupported", "command_unsupported"),
    ):
        _fail(fake_jamfin, code)
        with pytest.raises(HomeAssistantError) as err:
            await _notify(hass, notify_entry, title="T", message="m")
        assert err.value.translation_key == key
    assert presses == []
    assert len([c for c in fake_jamfin.commands if c["command"] == "notify"]) == 4


async def test_notify_needs_v15(
    hass: HomeAssistant, init_integration: MockConfigEntry, fake_jamfin: FakeJamfin
) -> None:
    """A TV without the notify feature: a clear error, nothing sent."""
    with pytest.raises(ServiceValidationError) as err:
        await _notify(hass, init_integration, title="T", message="m")
    assert err.value.translation_key == "needs_notify"
    assert not [c for c in fake_jamfin.commands if c["command"] == "notify"]
