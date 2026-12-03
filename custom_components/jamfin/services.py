"""Actions of the Jamfin integration (work without the optional media player)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import probatio

from homeassistant.const import ATTR_CONFIG_ENTRY_ID
from homeassistant.core import HomeAssistant, ServiceCall, callback
from homeassistant.helpers import config_validation as cv, service

from .const import DOMAIN, MOVIENIGHT_CONTROLS, MOVIENIGHT_RATINGS
from .entity import async_send_command

if TYPE_CHECKING:
    from . import JamfinConfigEntry

SERVICE_PLAY_ITEM = "play_item"
SERVICE_SEEK = "seek"
SERVICE_START_MOVIE_NIGHT = "start_movie_night"
SERVICE_MOVIENIGHT_CONTROL = "movienight_control"
SERVICE_MOVIENIGHT_TRAILER = "movienight_trailer"

ATTR_JELLYFIN_ITEM_ID = "jellyfin_item_id"
ATTR_START_POSITION = "start_position"
ATTR_POSITION = "position"
ATTR_THEME = "theme"
ATTR_PICKS_PER_PLAYER = "picks_per_player"
ATTR_MAX_RATING = "max_rating"
ATTR_MAX_MINUTES = "max_minutes"
ATTR_UNWATCHED_ONLY = "unwatched_only"
ATTR_COMMAND = "command"
ATTR_SIDE = "side"
MOVIE_NIGHT_OPTIONS = (
    ATTR_PICKS_PER_PLAYER,
    ATTR_MAX_RATING,
    ATTR_MAX_MINUTES,
    ATTR_UNWATCHED_ONLY,
)

# 32-hex "N" form or a dashed UUID (PROTOCOL.md section 3)
JELLYFIN_ID = probatio.All(
    cv.string,
    probatio.Match(
        r"^([0-9a-fA-F]{32}|[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
        r"[0-9a-fA-F]{4}-[0-9a-fA-F]{12})$"
    ),
)
POSITION = probatio.All(probatio.Coerce(float), probatio.Range(min=0))

PLAY_ITEM_SCHEMA = probatio.Schema(
    {
        probatio.Required(ATTR_CONFIG_ENTRY_ID): cv.string,
        probatio.Required(ATTR_JELLYFIN_ITEM_ID): JELLYFIN_ID,
        probatio.Optional(ATTR_START_POSITION): POSITION,
    }
)
SEEK_SCHEMA = probatio.Schema(
    {
        probatio.Required(ATTR_CONFIG_ENTRY_ID): cv.string,
        probatio.Required(ATTR_POSITION): POSITION,
    }
)
START_MOVIE_NIGHT_SCHEMA = probatio.Schema(
    {
        probatio.Required(ATTR_CONFIG_ENTRY_ID): cv.string,
        probatio.Optional(ATTR_THEME): probatio.All(cv.string, probatio.Length(min=1, max=80)),
        # API v1.2 (Jamfin TV 0.9.1): the host's lobby settings
        probatio.Optional(ATTR_PICKS_PER_PLAYER): probatio.All(
            probatio.Coerce(int), probatio.Range(min=1, max=5)
        ),
        probatio.Optional(ATTR_MAX_RATING): probatio.In(MOVIENIGHT_RATINGS),
        probatio.Optional(ATTR_MAX_MINUTES): probatio.All(
            probatio.Coerce(int), probatio.Any(0, probatio.Range(min=30, max=600))
        ),
        probatio.Optional(ATTR_UNWATCHED_ONLY): cv.boolean,
    }
)
MOVIENIGHT_CONTROL_SCHEMA = probatio.Schema(
    {
        probatio.Required(ATTR_CONFIG_ENTRY_ID): cv.string,
        probatio.Required(ATTR_COMMAND): probatio.In(MOVIENIGHT_CONTROLS),
    }
)
MOVIENIGHT_TRAILER_SCHEMA = probatio.Schema(
    {
        probatio.Required(ATTR_CONFIG_ENTRY_ID): cv.string,
        probatio.Required(ATTR_SIDE): probatio.In(("a", "b")),
    }
)


def _entry(call: ServiceCall) -> JamfinConfigEntry:
    return service.async_get_config_entry(call.hass, DOMAIN, call.data[ATTR_CONFIG_ENTRY_ID])


async def _async_play_item(call: ServiceCall) -> None:
    client = _entry(call).runtime_data
    item_id = call.data[ATTR_JELLYFIN_ITEM_ID]
    capabilities = client.capabilities
    if capabilities is not None and "play_item" in capabilities.commands:
        # API v1.1: brings Jamfin to the front when it is in the background
        args: dict[str, Any] = {"id": item_id}
        if ATTR_START_POSITION in call.data:
            args["start_ticks"] = round(call.data[ATTR_START_POSITION] * 10_000_000)
        await async_send_command(client, "play_item", args)
        return
    args = {ATTR_JELLYFIN_ITEM_ID: item_id}
    if ATTR_START_POSITION in call.data:
        args[ATTR_START_POSITION] = call.data[ATTR_START_POSITION]
    await async_send_command(client, "play_media", args)


async def _async_start_movie_night(call: ServiceCall) -> None:
    args = {key: call.data[key] for key in (ATTR_THEME, *MOVIE_NIGHT_OPTIONS) if key in call.data}
    await async_send_command(_entry(call).runtime_data, "movienight_start", args or None)


async def _async_movienight_control(call: ServiceCall) -> None:
    await async_send_command(
        _entry(call).runtime_data, "movienight_control", {ATTR_COMMAND: call.data[ATTR_COMMAND]}
    )


async def _async_movienight_trailer(call: ServiceCall) -> None:
    await async_send_command(
        _entry(call).runtime_data, "movienight_trailer", {ATTR_SIDE: call.data[ATTR_SIDE]}
    )


async def _async_seek(call: ServiceCall) -> None:
    await async_send_command(
        _entry(call).runtime_data, "seek", {ATTR_POSITION: call.data[ATTR_POSITION]}
    )


@callback
def async_setup_services(hass: HomeAssistant) -> None:
    """Register the actions."""
    hass.services.async_register(
        DOMAIN, SERVICE_PLAY_ITEM, _async_play_item, schema=PLAY_ITEM_SCHEMA
    )
    hass.services.async_register(DOMAIN, SERVICE_SEEK, _async_seek, schema=SEEK_SCHEMA)
    hass.services.async_register(
        DOMAIN,
        SERVICE_START_MOVIE_NIGHT,
        _async_start_movie_night,
        schema=START_MOVIE_NIGHT_SCHEMA,
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_MOVIENIGHT_CONTROL,
        _async_movienight_control,
        schema=MOVIENIGHT_CONTROL_SCHEMA,
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_MOVIENIGHT_TRAILER,
        _async_movienight_trailer,
        schema=MOVIENIGHT_TRAILER_SCHEMA,
    )
