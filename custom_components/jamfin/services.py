"""Actions of the Jamfin integration (work without the optional media player)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import probatio

from homeassistant.const import ATTR_CONFIG_ENTRY_ID
from homeassistant.core import (
    HomeAssistant,
    ServiceCall,
    ServiceResponse,
    SupportsResponse,
    callback,
)
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv, service

from .const import (
    DOMAIN,
    FEATURE_NOTIFY,
    FEATURE_PROFILES,
    MOVIENIGHT_CONTROLS,
    MOVIENIGHT_RATINGS,
)
from .entity import async_send_command
from .models import image_ref

if TYPE_CHECKING:
    from . import JamfinConfigEntry

SERVICE_PLAY_ITEM = "play_item"
SERVICE_SEEK = "seek"
SERVICE_START_MOVIE_NIGHT = "start_movie_night"
SERVICE_MOVIENIGHT_CONTROL = "movienight_control"
SERVICE_MOVIENIGHT_TRAILER = "movienight_trailer"
SERVICE_BROWSE = "browse"
SERVICE_LINK_ACCOUNT = "link_account"
SERVICE_NOTIFY = "notify"

ATTR_JELLYFIN_ITEM_ID = "jellyfin_item_id"
ATTR_START_POSITION = "start_position"
ATTR_FROM_START = "from_start"
ATTR_PATH = "path"
ATTR_START = "start"
ATTR_LIMIT = "limit"
ATTR_POSITION = "position"
ATTR_THEME = "theme"
ATTR_PICKS_PER_PLAYER = "picks_per_player"
ATTR_MAX_RATING = "max_rating"
ATTR_MAX_MINUTES = "max_minutes"
ATTR_UNWATCHED_ONLY = "unwatched_only"
ATTR_COMMAND = "command"
ATTR_SIDE = "side"
# API v1.4 (Jamfin TV 0.9.3)
ATTR_PROFILE = "profile"
ATTR_FORCE = "force"
ATTR_TRAILER = "trailer"
ATTR_CODE = "code"
ATTR_REQUESTER = "requester"
# API v1.5
ATTR_TITLE = "title"
ATTR_MESSAGE = "message"
ATTR_IMAGE_URL = "image_url"
ATTR_PAUSE = "pause"
ATTR_URGENT = "urgent"
ATTR_TIMEOUT = "timeout_s"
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
# A Jellyfin user id (any case, dashed or not); Jamfin answers no_profile when it isn't a profile
# on the TV (link_account: unknown_profile since Jamfin TV 0.9.4)
PROFILE_FIELDS = {
    probatio.Optional(ATTR_PROFILE): JELLYFIN_ID,
    probatio.Optional(ATTR_FORCE): cv.boolean,
}

PLAY_ITEM_SCHEMA = probatio.All(
    probatio.Schema(
        {
            probatio.Required(ATTR_CONFIG_ENTRY_ID): cv.string,
            probatio.Required(ATTR_JELLYFIN_ITEM_ID): JELLYFIN_ID,
            probatio.Optional(ATTR_START_POSITION): POSITION,
            # true = from the beginning, false = the profile's resume point (the default)
            probatio.Optional(ATTR_FROM_START): cv.boolean,
            # API v1.4: the item's first local trailer as a preview
            probatio.Optional(ATTR_TRAILER): cv.boolean,
            **PROFILE_FIELDS,
        }
    ),
    cv.has_at_most_one_key(ATTR_START_POSITION, ATTR_FROM_START),
)
BROWSE_SCHEMA = probatio.Schema(
    {
        probatio.Required(ATTR_CONFIG_ENTRY_ID): cv.string,
        probatio.Optional(ATTR_PATH, default=""): probatio.All(cv.string, probatio.Length(max=200)),
        probatio.Optional(ATTR_START, default=0): probatio.All(
            probatio.Coerce(int), probatio.Range(min=0)
        ),
        probatio.Optional(ATTR_LIMIT, default=50): probatio.All(
            probatio.Coerce(int), probatio.Range(min=1, max=200)
        ),
    }
)
# What jamfin.browse passes on of each item (PROTOCOL.md 9.4; position / runtime / played: v1.3)
BROWSE_ITEM_KEYS = (
    "id",
    "kind",
    "title",
    "subtitle",
    "year",
    "playable",
    "path",
    "is_disc",
    "position",
    "runtime",
    "played",
)
BROWSE_IMAGE_KINDS = ("poster", "thumb", "backdrop")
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
        **PROFILE_FIELDS,
    }
)
LINK_ACCOUNT_SCHEMA = probatio.Schema(
    {
        probatio.Required(ATTR_CONFIG_ENTRY_ID): cv.string,
        # Jellyfin's Quick Connect code (6 digits on 10.9+)
        probatio.Required(ATTR_CODE): probatio.All(
            cv.string, str.strip, probatio.Match(r"^[0-9A-Za-z]{4,12}$")
        ),
        probatio.Required(ATTR_PROFILE): JELLYFIN_ID,
        probatio.Optional(ATTR_REQUESTER): probatio.All(
            cv.string, str.strip, probatio.Length(min=1, max=64)
        ),
    }
)
NOTIFY_SCHEMA = probatio.Schema(
    {
        probatio.Required(ATTR_CONFIG_ENTRY_ID): cv.string,
        probatio.Required(ATTR_TITLE): probatio.All(
            cv.string, str.strip, probatio.Length(min=1, max=80)
        ),
        probatio.Required(ATTR_MESSAGE): probatio.All(
            cv.string, str.strip, probatio.Length(min=1, max=300)
        ),
        # Fetched by the TV: only from this Home Assistant's host or the Jellyfin server, max 2 MB
        probatio.Optional(ATTR_IMAGE_URL): probatio.All(
            cv.string,
            str.strip,
            probatio.Match(r"^[Hh][Tt][Tt][Pp][Ss]?://"),
            probatio.Length(max=2048),
        ),
        probatio.Optional(ATTR_PAUSE, default=False): cv.boolean,
        probatio.Optional(ATTR_URGENT, default=False): cv.boolean,
        probatio.Optional(ATTR_TIMEOUT, default=10): probatio.All(
            probatio.Coerce(int), probatio.Range(min=3, max=120)
        ),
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


def _profile_args(call: ServiceCall, client: Any, *keys: str) -> dict[str, Any]:
    """Profile / force (and trailer): API v1.4; an older Jamfin can't, so say so."""
    args = {key: call.data[key] for key in (ATTR_PROFILE, ATTR_FORCE, *keys) if key in call.data}
    wanted = [key for key, value in args.items() if value not in (False, None)]
    capabilities = client.capabilities
    if wanted and capabilities is not None and FEATURE_PROFILES not in capabilities.features:
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="needs_profiles",
            translation_placeholders={"name": client.name, "option": ", ".join(wanted)},
        )
    return args


async def _async_play_item(call: ServiceCall) -> None:
    client = _entry(call).runtime_data
    item_id = call.data[ATTR_JELLYFIN_ITEM_ID]
    capabilities = client.capabilities
    extra = _profile_args(call, client, ATTR_TRAILER)
    if capabilities is not None and "play_item" in capabilities.commands:
        # API v1.1: brings Jamfin to the front when it is in the background
        args: dict[str, Any] = {"id": item_id, **extra}
        if call.data.get(ATTR_TRAILER):
            pass  # a trailer always plays from its start
        elif ATTR_START_POSITION in call.data:
            args["start_ticks"] = round(call.data[ATTR_START_POSITION] * 10_000_000)
        elif ATTR_FROM_START in call.data:
            # Resume / Play from start (play_item's resume, API v1.1)
            args["resume"] = not call.data[ATTR_FROM_START]
        await async_send_command(client, "play_item", args)
        return
    args = {ATTR_JELLYFIN_ITEM_ID: item_id}
    if ATTR_START_POSITION in call.data:
        args[ATTR_START_POSITION] = call.data[ATTR_START_POSITION]
    elif call.data.get(ATTR_FROM_START):
        args[ATTR_START_POSITION] = 0
    await async_send_command(client, "play_media", args)


async def _async_browse(call: ServiceCall) -> ServiceResponse:
    """One page of the TV's library (``browse``), pictures as Home Assistant URLs."""
    client = _entry(call).runtime_data
    data = await async_send_command(
        client,
        "browse",
        {
            ATTR_PATH: call.data[ATTR_PATH],
            ATTR_START: call.data[ATTR_START],
            ATTR_LIMIT: call.data[ATTR_LIMIT],
        },
    )
    raw_items = data.get("items")
    items: list[dict[str, Any]] = []
    for raw in raw_items if isinstance(raw_items, list) else []:
        if not isinstance(raw, dict):
            continue
        item: dict[str, Any] = {key: raw.get(key) for key in BROWSE_ITEM_KEYS}
        images = raw.get("images") if isinstance(raw.get("images"), dict) else {}
        item_id = raw.get("id") if isinstance(raw.get("id"), str) else None
        for kind in BROWSE_IMAGE_KINDS:
            ref = image_ref(images.get(kind))
            item[kind] = (
                client.remember_browse_art(kind, item_id, ref)
                if item_id is not None and ref is not None
                else None
            )
        items.append(item)
    return {
        "path": data.get("path"),
        "title": data.get("title"),
        "start": data.get("start"),
        "total": data.get("total"),
        "items": items,
    }


async def _async_start_movie_night(call: ServiceCall) -> None:
    client = _entry(call).runtime_data
    args = {key: call.data[key] for key in (ATTR_THEME, *MOVIE_NIGHT_OPTIONS) if key in call.data}
    args |= _profile_args(call, client)
    await async_send_command(client, "movienight_start", args or None)


async def _async_link_account(call: ServiceCall) -> ServiceResponse:
    """Ask the TV to approve a Jellyfin Quick Connect code for one of its profiles (API v1.4).

    The answer only says the TV shows its prompt; the outcome arrives as the
    ``link_account`` event (approved / declined / timeout / busy / rate_limited / error).
    """
    client = _entry(call).runtime_data
    requester = call.data.get(ATTR_REQUESTER)
    if requester is None and call.context.user_id is not None:
        user = await call.hass.auth.async_get_user(call.context.user_id)
        requester = user.name if user is not None else None
    data = await async_send_command(
        client,
        "link_account",
        {
            ATTR_CODE: call.data[ATTR_CODE],
            ATTR_PROFILE: call.data[ATTR_PROFILE],
            ATTR_REQUESTER: (requester or "Home Assistant")[:64],
        },
    )
    return {"status": data.get("status"), "timeout_s": data.get("timeout_s")}


async def _async_notify(call: ServiceCall) -> ServiceResponse:
    """Show a card top right on the TV over whatever Jamfin shows (API v1.5).

    Never turns the TV on or starts Jamfin: with Jamfin not on screen it fails with
    not_in_foreground. During movie night the TV stays quiet unless ``urgent``.
    """
    client = _entry(call).runtime_data
    capabilities = client.capabilities
    if capabilities is not None and FEATURE_NOTIFY not in capabilities.features:
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="needs_notify",
            translation_placeholders={"name": client.name},
        )
    args: dict[str, Any] = {
        ATTR_TITLE: call.data[ATTR_TITLE],
        ATTR_MESSAGE: call.data[ATTR_MESSAGE],
        ATTR_PAUSE: call.data[ATTR_PAUSE],
        ATTR_URGENT: call.data[ATTR_URGENT],
        ATTR_TIMEOUT: call.data[ATTR_TIMEOUT],
    }
    if ATTR_IMAGE_URL in call.data:
        args[ATTR_IMAGE_URL] = call.data[ATTR_IMAGE_URL]
    data = await async_send_command(client, "notify", args, wake=False)
    return {"status": data.get("status"), "id": data.get("id"), "image": data.get("image")}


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
        SERVICE_BROWSE,
        _async_browse,
        schema=BROWSE_SCHEMA,
        supports_response=SupportsResponse.ONLY,
    )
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
    hass.services.async_register(
        DOMAIN,
        SERVICE_LINK_ACCOUNT,
        _async_link_account,
        schema=LINK_ACCOUNT_SCHEMA,
        supports_response=SupportsResponse.OPTIONAL,
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_NOTIFY,
        _async_notify,
        schema=NOTIFY_SCHEMA,
        supports_response=SupportsResponse.OPTIONAL,
    )
