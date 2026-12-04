"""Tolerant models of the Jamfin local API v1 messages (docs/PROTOCOL.md).

Parsing never raises on unknown fields, unknown enum values or wrong types: unknown
fields are ignored, an unknown enum value becomes ``None`` (Home Assistant's "unknown").
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
import re
from typing import Any

from .const import (
    APP_STATES,
    DEFAULT_PING_INTERVAL,
    DEFAULT_PONG_TIMEOUT,
    MEDIA_KINDS,
    MOVIENIGHT_PHASES,
    PLAYER_STATES,
    PREVIEW_STATES,
    PRIVATE,
    SEGMENT_KINDS,
)

_HEX_COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")


def id_key(value: str | None) -> str | None:
    """Return the form Jellyfin ids are compared in: lower case, no dashes."""
    if not isinstance(value, str):
        return None
    key = value.strip().lower().replace("-", "")
    return key or None


def same_id(a: str | None, b: str | None) -> bool:
    """Return whether two Jellyfin ids match, whatever their case or dashes."""
    key = id_key(a)
    return key is not None and key == id_key(b)


def _str(value: Any) -> str | None:
    return value if isinstance(value, str) else None


def _num(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _int(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value


def _bool(value: Any) -> bool | None:
    return value if isinstance(value, bool) else None


def _dict(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _enum(value: Any, allowed: Iterable[str]) -> str | None:
    if isinstance(value, str) and value in allowed:
        return value
    return None


def parse_time(value: Any) -> datetime | None:
    """Parse an ISO 8601 timestamp (``2026-11-12T20:15:03.120Z``)."""
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed


def hex_to_rgb(value: str | None) -> list[int] | None:
    """Convert ``#rrggbb`` to ``[r, g, b]``."""
    if value is None or not _HEX_COLOR.match(value):
        return None
    return [int(value[i : i + 2], 16) for i in (1, 3, 5)]


def _color(value: Any) -> str | None:
    if isinstance(value, str) and _HEX_COLOR.match(value):
        return value.lower()
    return None


@dataclass(frozen=True, slots=True)
class JamfinDevice:
    """The TV as Jamfin describes it."""

    id: str | None
    name: str | None
    model: str | None
    app_version: str | None

    @classmethod
    def from_dict(cls, data: Any) -> JamfinDevice:
        """Parse a ``device`` object."""
        data = _dict(data)
        return cls(
            id=_str(data.get("id")),
            name=_str(data.get("name")),
            model=_str(data.get("model")),
            app_version=_str(data.get("app_version")),
        )


@dataclass(frozen=True, slots=True)
class Capabilities:
    """``hello.capabilities``."""

    commands: frozenset[str] = frozenset()
    events: frozenset[str] = frozenset()
    features: frozenset[str] = frozenset()

    @classmethod
    def from_dict(cls, data: Any) -> Capabilities:
        """Parse a ``capabilities`` object (also the cached copy in the entry)."""
        data = _dict(data)

        def _names(key: str) -> frozenset[str]:
            return frozenset(v for v in _list(data.get(key)) if isinstance(v, str))

        return cls(
            commands=_names("commands"),
            events=_names("events"),
            features=_names("features"),
        )

    def as_dict(self) -> dict[str, list[str]]:
        """Serialise for the config entry cache."""
        return {
            "commands": sorted(self.commands),
            "events": sorted(self.events),
            "features": sorted(self.features),
        }


@dataclass(frozen=True, slots=True)
class Hello:
    """The ``hello`` message."""

    api: int | None
    server_time: datetime | None
    client_id: str | None
    device: JamfinDevice
    capabilities: Capabilities
    ping_interval: float
    pong_timeout: float
    raw: Mapping[str, Any] = field(repr=False)

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Hello:
        """Parse a ``hello`` message."""
        heartbeat = _dict(data.get("heartbeat"))
        ping_interval = _num(heartbeat.get("ping_interval"))
        pong_timeout = _num(heartbeat.get("pong_timeout"))
        return cls(
            api=_int(data.get("api")),
            server_time=parse_time(data.get("server_time")),
            client_id=_str(data.get("client_id")),
            device=JamfinDevice.from_dict(data.get("device")),
            capabilities=Capabilities.from_dict(data.get("capabilities")),
            ping_interval=ping_interval
            if ping_interval and ping_interval > 0
            else DEFAULT_PING_INTERVAL,
            pong_timeout=pong_timeout
            if pong_timeout and pong_timeout > 0
            else DEFAULT_PONG_TIMEOUT,
            raw=data,
        )


@dataclass(frozen=True, slots=True)
class ImageRef:
    """One entry of ``media.images``."""

    url: str | None
    proxy: str | None


def image_ref(data: Any) -> ImageRef | None:
    """Parse one ``{url, proxy}`` picture; ``None`` when absent or empty."""
    if not isinstance(data, Mapping):
        return None
    url, proxy = _str(data.get("url")), _str(data.get("proxy"))
    if url is None and proxy is None:
        return None
    return ImageRef(url=url, proxy=proxy)


@dataclass(frozen=True, slots=True)
class FilmColors:
    """``media.colors``."""

    dominant: str | None
    accent: str | None
    palette: tuple[str, ...]
    source: str | None

    @classmethod
    def from_dict(cls, data: Any) -> FilmColors | None:
        """Parse ``media.colors``; ``None`` when absent or unusable."""
        if not isinstance(data, Mapping):
            return None
        dominant = _color(data.get("dominant"))
        accent = _color(data.get("accent"))
        palette = tuple(c for v in _list(data.get("palette")) if (c := _color(v)))
        if dominant is None and accent is None and not palette:
            return None
        return cls(
            dominant=dominant,
            accent=accent,
            palette=palette,
            source=_str(data.get("source")),
        )

    @property
    def dominant_rgb(self) -> list[int] | None:
        """Dominant colour as ``[r, g, b]``."""
        return hex_to_rgb(self.dominant)

    @property
    def accent_rgb(self) -> list[int] | None:
        """Accent colour as ``[r, g, b]``."""
        return hex_to_rgb(self.accent)


@dataclass(frozen=True, slots=True)
class Media:
    """``media``."""

    kind: str | None
    title: str | None
    series: str | None
    season: int | None
    episode: int | None
    year: int | None
    duration: float | None
    position: float | None
    position_updated_at: datetime | None
    jellyfin_item_id: str | None
    jellyfin_series_id: str | None
    jellyfin_server_id: str | None
    is_disc: bool
    preshow: Mapping[str, Any] | None
    images: Mapping[str, ImageRef]
    colors: FilmColors | None

    @classmethod
    def from_dict(cls, data: Any) -> Media | None:
        """Parse ``media``; ``None`` when absent."""
        if not isinstance(data, Mapping):
            return None
        images: dict[str, ImageRef] = {}
        for kind, ref in _dict(data.get("images")).items():
            if not isinstance(kind, str) or not isinstance(ref, Mapping):
                continue
            url = _str(ref.get("url"))
            proxy = _str(ref.get("proxy"))
            if url or proxy:
                images[kind] = ImageRef(url=url, proxy=proxy)
        preshow = data.get("preshow")
        return cls(
            kind=_enum(data.get("kind"), MEDIA_KINDS),
            title=_str(data.get("title")),
            series=_str(data.get("series")),
            season=_int(data.get("season")),
            episode=_int(data.get("episode")),
            year=_int(data.get("year")),
            duration=_num(data.get("duration")),
            position=_num(data.get("position")),
            position_updated_at=parse_time(data.get("position_updated_at")),
            jellyfin_item_id=_str(data.get("jellyfin_item_id")),
            jellyfin_series_id=_str(data.get("jellyfin_series_id")),
            jellyfin_server_id=_str(data.get("jellyfin_server_id")),
            is_disc=data.get("is_disc") is True,
            preshow=preshow if isinstance(preshow, Mapping) else None,
            images=images,
            colors=FilmColors.from_dict(data.get("colors")),
        )


@dataclass(frozen=True, slots=True)
class Track:
    """One audio or subtitle track."""

    index: int
    language: str | None
    title: str | None
    default: bool
    forced: bool

    @classmethod
    def from_dict(cls, data: Any) -> Track | None:
        """Parse a track; ``None`` without a usable index."""
        data = _dict(data)
        if (index := _int(data.get("index"))) is None:
            return None
        return cls(
            index=index,
            language=_str(data.get("language")),
            title=_str(data.get("title")),
            default=data.get("default") is True,
            forced=data.get("forced") is True,
        )


@dataclass(frozen=True, slots=True)
class Tracks:
    """``tracks``."""

    audio: tuple[Track, ...]
    subtitle: tuple[Track, ...]
    audio_selected: int | None
    subtitle_selected: int | None

    @classmethod
    def from_dict(cls, data: Any) -> Tracks | None:
        """Parse ``tracks``; ``None`` when absent."""
        if not isinstance(data, Mapping):
            return None
        return cls(
            audio=tuple(t for v in _list(data.get("audio")) if (t := Track.from_dict(v))),
            subtitle=tuple(t for v in _list(data.get("subtitle")) if (t := Track.from_dict(v))),
            audio_selected=_int(data.get("audio_selected")),
            subtitle_selected=_int(data.get("subtitle_selected")),
        )


@dataclass(frozen=True, slots=True)
class Chapter:
    """One chapter."""

    start: float
    name: str | None


@dataclass(frozen=True, slots=True)
class Chapters:
    """``chapters``."""

    items: tuple[Chapter, ...]
    current: int | None

    @classmethod
    def from_dict(cls, data: Any) -> Chapters | None:
        """Parse ``chapters``; ``None`` when absent."""
        if not isinstance(data, Mapping):
            return None
        items = []
        for value in _list(data.get("list")):
            chapter = _dict(value)
            if (start := _num(chapter.get("start"))) is None:
                continue
            items.append(Chapter(start=start, name=_str(chapter.get("name"))))
        current = _int(data.get("current"))
        if current is not None and not 0 <= current < len(items):
            current = None
        return cls(items=tuple(items), current=current)

    def as_list(self) -> list[dict[str, Any]]:
        """Attribute form: every chapter's start (seconds) and name."""
        return [{"start": c.start, "name": c.name} for c in self.items]

    @property
    def current_chapter(self) -> Chapter | None:
        """The chapter the position is in."""
        return self.items[self.current] if self.current is not None else None


@dataclass(frozen=True, slots=True)
class Segment:
    """``segment``."""

    kind: str | None
    start: float | None
    end: float | None
    action: str | None

    @classmethod
    def from_dict(cls, data: Any) -> Segment | None:
        """Parse ``segment``; ``None`` when absent."""
        if not isinstance(data, Mapping):
            return None
        return cls(
            kind=_enum(data.get("kind"), SEGMENT_KINDS),
            start=_num(data.get("start")),
            end=_num(data.get("end")),
            action=_str(data.get("action")),
        )


@dataclass(frozen=True, slots=True)
class Preview:
    """``player.preview``: a trailer, an extra or the pre-show playing beside the main player."""

    state: str | None
    kind: str | None
    title: str | None
    jellyfin_item_id: str | None

    @classmethod
    def from_dict(cls, data: Any, *, private: bool) -> Preview | None:
        """Parse a preview; ``None`` when there is none. A private profile gets no title or id."""
        if not isinstance(data, Mapping):
            return None
        return cls(
            state=_enum(data.get("state"), PREVIEW_STATES),
            # Unknown kinds are kept as they are (section 15: additive values)
            kind=_str(data.get("kind")),
            title=None if private else _str(data.get("title")),
            jellyfin_item_id=None if private else _str(data.get("jellyfin_item_id")),
        )


@dataclass(frozen=True, slots=True)
class NightFilm:
    """A film in movie night's matchup (no title, id or poster for a private profile)."""

    id: str | None
    title: str | None
    year: int | None
    # API v1.3: the TV's poster for the film (served by its art proxy while it is on screen)
    poster: ImageRef | None = None

    @classmethod
    def from_dict(cls, data: Any, *, private: bool) -> NightFilm | None:
        """Parse a film; ``None`` when absent."""
        if not isinstance(data, Mapping):
            return None
        if private:
            return cls(id=None, title=None, year=None)
        return cls(
            id=_str(data.get("id")),
            title=_str(data.get("title")),
            year=_int(data.get("year")),
            poster=image_ref(data.get("poster")),
        )

    def as_dict(self) -> dict[str, Any]:
        """Attribute form."""
        return {"id": self.id, "title": self.title, "year": self.year}


@dataclass(frozen=True, slots=True)
class NightPlayer:
    """A guest at movie night."""

    name: str
    emoji: str | None
    colour: str | None
    picked: int
    of: int
    away: bool
    host: bool

    def as_dict(self) -> dict[str, Any]:
        """Attribute form."""
        return {
            "name": self.name,
            "emoji": self.emoji,
            "colour": self.colour,
            "picked": self.picked,
            "of": self.of,
            "away": self.away,
            "host": self.host,
        }


@dataclass(frozen=True, slots=True)
class NightMatch:
    """The matchup on the TV; winner and counts only once it is settled (the reveal)."""

    a: NightFilm | None
    b: NightFilm | None
    voted: tuple[str, ...]
    winner: str | None
    votes_a: int | None
    votes_b: int | None
    coin_flip: bool | None

    def as_dict(self) -> dict[str, Any]:
        """Attribute form."""
        return {
            "a": self.a.as_dict() if self.a else None,
            "b": self.b.as_dict() if self.b else None,
            "voted": list(self.voted),
            "winner": self.winner,
            "votes_a": self.votes_a,
            "votes_b": self.votes_b,
            "coin_flip": self.coin_flip,
        }


@dataclass(frozen=True, slots=True)
class MovieNight:
    """The state's ``movienight`` object (API v1.2, section 7.8)."""

    phase: str | None
    countdown_kind: str | None
    countdown_ends_at: datetime | None
    theme: str | None
    theme_id: str | None
    picks_per_player: int | None
    auto_advance: bool | None
    host: str | None
    round: int | None
    round_name: str | None
    match_number: int | None
    matches_in_round: int | None
    players: tuple[NightPlayer, ...]
    match: NightMatch | None
    champion: NightFilm | None
    join_url: str | None

    @classmethod
    def from_dict(cls, data: Any, *, private: bool) -> MovieNight | None:
        """Parse the object; ``None`` when no night is open."""
        if not isinstance(data, Mapping):
            return None
        players = tuple(
            NightPlayer(
                name=name,
                emoji=_str(p.get("emoji")),
                colour=_color(p.get("colour")),
                picked=_int(p.get("picked")) or 0,
                of=_int(p.get("of")) or 0,
                away=_bool(p.get("away")) or False,
                host=_bool(p.get("host")) or False,
            )
            for p in _list(data.get("players"))
            if isinstance(p, Mapping) and (name := _str(p.get("name"))) is not None
        )
        match_data = data.get("match")
        match = None
        if isinstance(match_data, Mapping):
            match = NightMatch(
                a=NightFilm.from_dict(match_data.get("a"), private=private),
                b=NightFilm.from_dict(match_data.get("b"), private=private),
                voted=tuple(v for v in _list(match_data.get("voted")) if isinstance(v, str)),
                winner=_enum(match_data.get("winner"), ("a", "b")),
                votes_a=_int(match_data.get("votes_a")),
                votes_b=_int(match_data.get("votes_b")),
                coin_flip=_bool(match_data.get("coin_flip")),
            )
        return cls(
            phase=_enum(data.get("phase"), MOVIENIGHT_PHASES),
            countdown_kind=_str(data.get("countdown_kind")),
            countdown_ends_at=parse_time(data.get("countdown_ends_at")),
            theme=_str(data.get("theme")),
            theme_id=_str(data.get("theme_id")),
            picks_per_player=_int(data.get("picks_per_player")),
            auto_advance=_bool(data.get("auto_advance")),
            host=_str(data.get("host")),
            round=_int(data.get("round")),
            round_name=_str(data.get("round_name")),
            match_number=_int(data.get("match_number")),
            matches_in_round=_int(data.get("matches_in_round")),
            players=players,
            match=match,
            champion=NightFilm.from_dict(data.get("champion"), private=private),
            join_url=_str(data.get("join_url")),
        )


@dataclass(frozen=True, slots=True)
class Profile:
    """One profile signed in on the TV (API v1.4, ``profiles``); never a token."""

    id: str
    name: str | None
    picture: ImageRef | None = None

    @classmethod
    def from_dict(cls, data: Any) -> Profile | None:
        """Parse ``{id, name, picture}``; ``None`` without an id."""
        data = _dict(data)
        profile_id = _str(data.get("id"))
        if profile_id is None:
            return None
        return cls(
            id=profile_id, name=_str(data.get("name")), picture=image_ref(data.get("picture"))
        )


@dataclass(frozen=True, slots=True)
class JellyfinServer:
    """The Jellyfin server the TV uses (API v1.4, ``server``); ``url`` = the address in use."""

    id: str | None
    name: str | None
    url: str | None
    addresses: tuple[str, ...] = ()

    @classmethod
    def from_dict(cls, data: Any) -> JellyfinServer | None:
        """Parse ``{id, name, url, addresses}``; ``None`` when absent."""
        if not isinstance(data, Mapping):
            return None
        return cls(
            id=_str(data.get("id")),
            name=_str(data.get("name")),
            url=_str(data.get("url")),
            addresses=tuple(a for a in _list(data.get("addresses")) if isinstance(a, str)),
        )

    def as_dict(self) -> dict[str, Any]:
        """Return the attribute form."""
        return {
            "id": self.id,
            "name": self.name,
            "url": self.url,
            "addresses": list(self.addresses),
        }


@dataclass(frozen=True, slots=True)
class JamfinState:
    """A full ``state`` object (section 7)."""

    server_time: datetime | None
    device: JamfinDevice
    app_state: str | None
    screen: str | None
    profile_id: str | None
    profile_name: str | None
    private: bool
    player_state: str
    source: str | None
    playback_rate: float
    in_disc_menu: bool | None
    media: Media | None
    tracks: Tracks | None
    chapters: Chapters | None
    segment: Segment | None
    preview: Preview | None = None
    movienight: MovieNight | None = None
    # API v1.4: who can watch on this TV, who is active (a private profile too), the server
    profiles: tuple[Profile, ...] = ()
    active_profile: Profile | None = None
    server: JellyfinServer | None = None
    raw: Mapping[str, Any] = field(repr=False, default_factory=dict)

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> JamfinState:
        """Parse a state object."""
        app = _dict(data.get("app"))
        player = _dict(data.get("player"))
        profile = data.get("profile")
        private = profile == PRIVATE
        profile_data = _dict(profile)
        player_state = _enum(player.get("state"), PLAYER_STATES) or "unknown"
        rate = _num(player.get("playback_rate"))
        return cls(
            server_time=parse_time(data.get("server_time")),
            device=JamfinDevice.from_dict(data.get("device")),
            app_state=_enum(app.get("state"), APP_STATES),
            screen=_str(app.get("screen")),
            profile_id=None if private else _str(profile_data.get("id")),
            profile_name=None if private else _str(profile_data.get("name")),
            private=private,
            player_state=player_state,
            source=_str(player.get("source")),
            playback_rate=rate if rate and rate > 0 else 1.0,
            in_disc_menu=_bool(player.get("in_disc_menu")),
            # A private profile never exposes media details, whatever the server sends.
            media=None if private else Media.from_dict(data.get("media")),
            tracks=None if private else Tracks.from_dict(data.get("tracks")),
            chapters=None if private else Chapters.from_dict(data.get("chapters")),
            segment=None if private else Segment.from_dict(data.get("segment")),
            preview=Preview.from_dict(player.get("preview"), private=private),
            movienight=MovieNight.from_dict(data.get("movienight"), private=private),
            profiles=tuple(
                p
                for p in (Profile.from_dict(x) for x in _list(data.get("profiles")))
                if p is not None
            ),
            active_profile=Profile.from_dict(data.get("active_profile")),
            server=JellyfinServer.from_dict(data.get("server")),
            raw=data,
        )

    def adjusted_position_updated_at(self, skew: timedelta) -> datetime | None:
        """``media.position_updated_at`` moved from TV time to local time."""
        if self.media is None or self.media.position_updated_at is None:
            return None
        return self.media.position_updated_at + skew
