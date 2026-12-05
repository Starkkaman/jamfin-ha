"""Optional media player of a Jamfin TV (off by default next to the core Jellyfin one)."""

from __future__ import annotations

from collections import OrderedDict
from datetime import datetime
import re
from typing import Any

from homeassistant.components.media_player import (
    BrowseError,
    BrowseMedia,
    MediaClass,
    MediaPlayerDeviceClass,
    MediaPlayerEntity,
    MediaPlayerEntityFeature,
    MediaPlayerState,
    MediaType,
    SearchError,
    SearchMedia,
    SearchMediaQuery,
)
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import JamfinConfigEntry
from .const import CONF_LAUNCH_ENTITY, CONF_MEDIA_PLAYER, CONF_POWER_ENTITY, DOMAIN
from .entity import JamfinEntity, async_send_command, profile_attributes
from .models import ImageRef, Media

PARALLEL_UPDATES = 1

_FEATURES_BY_COMMAND = {
    "play": MediaPlayerEntityFeature.PLAY,
    "pause": MediaPlayerEntityFeature.PAUSE,
    "stop": MediaPlayerEntityFeature.STOP,
    "seek": MediaPlayerEntityFeature.SEEK,
    "next_chapter": MediaPlayerEntityFeature.NEXT_TRACK,
    "previous_chapter": MediaPlayerEntityFeature.PREVIOUS_TRACK,
    "play_media": MediaPlayerEntityFeature.PLAY_MEDIA,
    "play_item": MediaPlayerEntityFeature.PLAY_MEDIA,
    "browse": MediaPlayerEntityFeature.BROWSE_MEDIA,
    "search": MediaPlayerEntityFeature.SEARCH_MEDIA,
}
_STATES = {
    "playing": MediaPlayerState.PLAYING,
    "paused": MediaPlayerState.PAUSED,
    "buffering": MediaPlayerState.BUFFERING,
}
_CONTENT_TYPES = {
    "film": MediaType.MOVIE,
    "episode": MediaType.EPISODE,
    "trailer": MediaType.VIDEO,
    "preshow": MediaType.VIDEO,
}

# Media browser (PROTOCOL.md 9.4): Jamfin item kind -> (media class, content type)
_BROWSE_KINDS: dict[str, tuple[MediaClass, str]] = {
    "film": (MediaClass.MOVIE, MediaType.MOVIE),
    "series": (MediaClass.TV_SHOW, MediaType.TVSHOW),
    "season": (MediaClass.SEASON, MediaType.SEASON),
    "episode": (MediaClass.EPISODE, MediaType.EPISODE),
    "video": (MediaClass.VIDEO, MediaType.VIDEO),
    "channel": (MediaClass.CHANNEL, MediaType.CHANNEL),
    "person": (MediaClass.DIRECTORY, "person"),
    "collection": (MediaClass.DIRECTORY, "collection"),
    "folder": (MediaClass.DIRECTORY, "directory"),
}
# The picture a browser tile shows, by kind (first one present)
_THUMB_ORDER = {
    "episode": ("thumb", "poster"),
    "channel": ("logo",),
    "video": ("thumb", "poster"),
}
BROWSE_PAGE = 200
_BROWSE_ART_MAX = 2000
_ITEM = "item:"
_CHANNEL = "channel:"
_PAGE_SEP = "@"
_ID_RE = re.compile(r"^[A-Za-z0-9~-]{1,80}$")


async def async_setup_entry(
    hass: HomeAssistant,
    entry: JamfinConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the media player when the option is on."""
    if entry.options.get(CONF_MEDIA_PLAYER, True):
        async_add_entities([JamfinMediaPlayer(entry)])


class JamfinMediaPlayer(JamfinEntity, MediaPlayerEntity):
    """Jamfin on the TV as a media player."""

    _attr_name = None
    _attr_translation_key = "jamfin"
    _attr_device_class = MediaPlayerDeviceClass.TV
    _attr_media_image_remotely_accessible = False
    _unrecorded_attributes = frozenset({"profiles"})

    def __init__(self, entry: JamfinConfigEntry) -> None:
        """Initialise."""
        super().__init__(entry)
        self._attr_unique_id = f"{self.jamfin.jamfin_id}_media_player"
        # Browser tiles: "<kind>/<id>" -> the TV's picture (direct URL + art proxy path)
        self._browse_art: OrderedDict[str, ImageRef] = OrderedDict()

    @property
    def available(self) -> bool:
        """Always available: an unreachable TV is "off" (PROTOCOL.md section 10.1)."""
        return True

    @property
    def state(self) -> MediaPlayerState:
        """Off (unreachable), on (background / disc before 5b), idle, playing, ..."""
        if (state := self.jamfin_state) is None:
            return MediaPlayerState.OFF
        if (mapped := _STATES.get(state.player_state)) is not None:
            return mapped
        if state.app_state == "background" or state.player_state == "unknown":
            return MediaPlayerState.ON
        return MediaPlayerState.IDLE

    @property
    def supported_features(self) -> MediaPlayerEntityFeature:
        """Features the TV offers."""
        features = MediaPlayerEntityFeature(0)
        capabilities = self.jamfin.capabilities
        for command, feature in _FEATURES_BY_COMMAND.items():
            if capabilities is None or command in capabilities.commands:
                features |= feature
        return features

    @property
    def _media(self) -> Media | None:
        state = self.jamfin_state
        return state.media if state is not None else None

    @property
    def media_content_id(self) -> str | None:
        """Jellyfin item id."""
        return media.jellyfin_item_id if (media := self._media) else None

    @property
    def media_content_type(self) -> str | None:
        """Movie, episode or video."""
        return _CONTENT_TYPES.get(media.kind or "") if (media := self._media) else None

    @property
    def media_title(self) -> str | None:
        """Title (the episode title for episodes)."""
        return media.title if (media := self._media) else None

    @property
    def media_series_title(self) -> str | None:
        """Series."""
        return media.series if (media := self._media) else None

    @property
    def media_season(self) -> str | None:
        """Season number."""
        media = self._media
        return str(media.season) if media and media.season is not None else None

    @property
    def media_episode(self) -> str | None:
        """Episode number."""
        media = self._media
        return str(media.episode) if media and media.episode is not None else None

    @property
    def media_duration(self) -> int | None:
        """Duration in seconds."""
        media = self._media
        return int(media.duration) if media and media.duration is not None else None

    @property
    def media_position(self) -> int | None:
        """Position in seconds at ``media_position_updated_at``."""
        media = self._media
        return int(media.position) if media and media.position is not None else None

    @property
    def media_position_updated_at(self) -> datetime | None:
        """When the position was valid (TV time corrected by the clock skew)."""
        state = self.jamfin_state
        return state.adjusted_position_updated_at(self.jamfin.skew) if state else None

    def _poster(self) -> ImageRef | None:
        media = self._media
        return media.images.get("poster") if media else None

    @property
    def media_image_url(self) -> str | None:
        """Poster URL (also the cache key; the bytes come from async_get_media_image)."""
        if (poster := self._poster()) is None:
            return None
        return poster.url or poster.proxy

    async def async_get_media_image(self) -> tuple[bytes | None, str | None]:
        """Poster bytes: direct Jellyfin URL, the TV's proxy as fallback."""
        if (poster := self._poster()) is None:
            return None, None
        if (fetched := await self.jamfin.async_fetch_image(poster)) is None:
            return None, None
        return fetched

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Privacy flag, the Jamfin kind, the TV's profiles and server (API v1.4).

        Offline (0.5.2): the last server and profiles and ``jamfin_online: false``.
        0.5.3: ``can_launch`` when a launch or power-on entity is set (options reload the entry).
        """
        options = self.platform.config_entry.options if self.platform.config_entry else {}
        can_launch = bool(options.get(CONF_LAUNCH_ENTITY) or options.get(CONF_POWER_ENTITY))
        if (state := self.jamfin_state) is None:
            return profile_attributes(None, self.jamfin) | {"can_launch": can_launch}
        media = state.media
        return {
            "private": state.private,
            "kind": media.kind if media else None,
            "source": state.source,
            "can_launch": can_launch,
        } | profile_attributes(state, self.jamfin)

    async def async_media_play(self) -> None:
        """Play."""
        await async_send_command(self.jamfin, "play")

    async def async_media_pause(self) -> None:
        """Pause."""
        await async_send_command(self.jamfin, "pause")

    async def async_media_play_pause(self) -> None:
        """Toggle on the TV (it knows its state best)."""
        await async_send_command(self.jamfin, "toggle")

    async def async_media_stop(self) -> None:
        """Stop (what EXIT does)."""
        await async_send_command(self.jamfin, "stop")

    async def async_media_seek(self, position: float) -> None:
        """Seek to ``position`` seconds."""
        await async_send_command(self.jamfin, "seek", {"position": float(position)})

    async def async_media_next_track(self) -> None:
        """Next chapter (+30 s without chapters, like the remote)."""
        await async_send_command(self.jamfin, "next_chapter")

    async def async_media_previous_track(self) -> None:
        """Previous chapter (-10 s without chapters, like the remote)."""
        await async_send_command(self.jamfin, "previous_chapter")

    def _offers(self, command: str) -> bool:
        capabilities = self.jamfin.capabilities
        return capabilities is not None and command in capabilities.commands

    async def async_play_media(
        self, media_type: MediaType | str, media_id: str, **kwargs: Any
    ) -> None:
        """Play a browsed item (``item:``, ``channel:``, ``series/`` ids) or a Jellyfin id."""
        media_id = media_id.strip()
        channel = media_id.startswith(_CHANNEL)
        if media_id.startswith((_ITEM, _CHANNEL)):
            item_id = media_id.split(":", 1)[1]
        elif media_id.startswith("series/"):
            item_id = media_id.split("/", 1)[1]
        else:
            item_id = media_id
        if not self._offers("play_item"):
            # A TV before API v1.1: Jellyfin ids through play_media (Jamfin must be on screen)
            await async_send_command(self.jamfin, "play_media", {"jellyfin_item_id": item_id})
            return
        if not _ID_RE.match(item_id):
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="unknown_media",
                translation_placeholders={"media_id": media_id},
            )
        args: dict[str, Any] = {"id": item_id}
        if channel:
            args["channel"] = True
        await async_send_command(self.jamfin, "play_item", args)

    # ------------------------------------------------------------------ media browser

    async def async_browse_media(
        self,
        media_content_type: MediaType | str | None = None,
        media_content_id: str | None = None,
    ) -> BrowseMedia:
        """Browse the active profile's library on the TV (PROTOCOL.md 9.4)."""
        path, _, start_text = (media_content_id or "").partition(_PAGE_SEP)
        start = int(start_text) if start_text.isdigit() else 0
        try:
            data = await async_send_command(
                self.jamfin, "browse", {"path": path, "start": start, "limit": BROWSE_PAGE}
            )
        except HomeAssistantError as err:
            raise self._library_error(BrowseError, err) from err
        children = [self._browse_item(item) for item in _items(data)]
        total = data.get("total")
        if isinstance(total, int) and start + BROWSE_PAGE < total:
            children.append(
                BrowseMedia(
                    media_class=MediaClass.DIRECTORY,
                    media_content_id=f"{path}{_PAGE_SEP}{start + BROWSE_PAGE}",
                    media_content_type="directory",
                    title=f"More ({start + BROWSE_PAGE + 1}-{total})",
                    can_play=False,
                    can_expand=True,
                )
            )
        title = data.get("title") if isinstance(data.get("title"), str) else "Jamfin"
        return BrowseMedia(
            media_class=MediaClass.DIRECTORY,
            media_content_id=media_content_id or "",
            media_content_type="directory",
            title=title,
            can_play=False,
            can_expand=True,
            children=children,
            children_media_class=_children_class(children),
        )

    async def async_search_media(self, query: SearchMediaQuery) -> SearchMedia:
        """Search films, series, episodes, people and collections on the TV."""
        text = (query.search_query or "").strip()[:100]
        if not text:
            return SearchMedia(result=[])
        try:
            data = await async_send_command(self.jamfin, "search", {"query": text})
        except HomeAssistantError as err:
            raise self._library_error(SearchError, err) from err
        results = [self._browse_item(item) for item in _items(data)]
        if query.media_filter_classes:
            results = [r for r in results if r.media_class in query.media_filter_classes]
        return SearchMedia(result=results)

    def _library_error[E: HomeAssistantError](
        self, cls: type[E], err: HomeAssistantError
    ) -> E | HomeAssistantError:
        """Give a private profile its own message; pass other errors through."""
        if (err.translation_placeholders or {}).get("code") == "private":
            return cls(
                translation_domain=DOMAIN,
                translation_key="library_private",
                translation_placeholders={"name": self.jamfin.name},
            )
        return err

    def _browse_item(self, item: dict[str, Any]) -> BrowseMedia:
        kind = item.get("kind") if isinstance(item.get("kind"), str) else "folder"
        media_class, content_type = _BROWSE_KINDS.get(kind, (MediaClass.VIDEO, MediaType.VIDEO))
        item_id = item.get("id") if isinstance(item.get("id"), str) else None
        path = item.get("path") if isinstance(item.get("path"), str) else None
        playable = item.get("playable") is True and item_id is not None
        if path is not None:
            content_id = path
        elif kind == "channel":
            content_id = f"{_CHANNEL}{item_id}"
        else:
            content_id = f"{_ITEM}{item_id}"
        title = str(item.get("title") or "")
        if isinstance(year := item.get("year"), int) and kind in ("film", "series"):
            title = f"{title} ({year})"
        elif isinstance(subtitle := item.get("subtitle"), str) and kind in ("episode", "channel"):
            title = f"{subtitle} · {title}" if subtitle else title
        return BrowseMedia(
            media_class=media_class,
            media_content_id=content_id,
            media_content_type=content_type,
            title=title,
            can_play=playable,
            can_expand=path is not None,
            thumbnail=self._thumbnail(kind, content_type, item_id, item.get("images")),
        )

    def _thumbnail(
        self, kind: str, content_type: str, item_id: str | None, images: Any
    ) -> str | None:
        """Return a media_player_proxy URL (the TV's key never reaches the browser)."""
        if item_id is None or not isinstance(images, dict):
            return None
        for image_kind in _THUMB_ORDER.get(kind, ("poster", "thumb")):
            ref = images.get(image_kind)
            if not isinstance(ref, dict):
                continue
            url = ref.get("url") if isinstance(ref.get("url"), str) else None
            proxy = ref.get("proxy") if isinstance(ref.get("proxy"), str) else None
            if url is None and proxy is None:
                continue
            image_id = f"{image_kind}/{item_id}"
            self._browse_art[image_id] = ImageRef(url=url, proxy=proxy)
            self._browse_art.move_to_end(image_id)
            while len(self._browse_art) > _BROWSE_ART_MAX:
                self._browse_art.popitem(last=False)
            return self.get_browse_image_url(content_type, item_id, image_id)
        return None

    async def async_get_browse_image(
        self,
        media_content_type: MediaType | str,
        media_content_id: str,
        media_image_id: str | None = None,
    ) -> tuple[bytes | None, str | None]:
        """Fetch a browser tile: direct Jellyfin URL, the TV's proxy as fallback."""
        if media_image_id is None or (ref := self._browse_art.get(media_image_id)) is None:
            return None, None
        if (fetched := await self.jamfin.async_fetch_image(ref)) is None:
            return None, None
        return fetched


def _items(data: dict[str, Any]) -> list[dict[str, Any]]:
    items = data.get("items")
    return [i for i in items if isinstance(i, dict)] if isinstance(items, list) else []


def _children_class(children: list[BrowseMedia]) -> MediaClass:
    classes = {child.media_class for child in children}
    return classes.pop() if len(classes) == 1 else MediaClass.DIRECTORY
