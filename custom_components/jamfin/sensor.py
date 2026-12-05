"""Sensors of a Jamfin TV."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.typing import StateType

from . import JamfinConfigEntry
from .const import (
    FEATURE_COLORS,
    FEATURE_MOVIENIGHT,
    MEDIA_KINDS,
    MOVIENIGHT_PHASES,
    PRIVATE,
    SEGMENT_KINDS,
)
from .entity import (
    JamfinEntity,
    async_add_gated_entities,
    profile_attributes,
    requirements_met,
)
from .models import FilmColors, JamfinState, NightFilm

if TYPE_CHECKING:
    from .client import JamfinClient

PARALLEL_UPDATES = 0

PLAYBACK_OPTIONS = ["idle", "playing", "paused", "buffering", "stopped"]
MEDIA_KIND_OPTIONS = [*MEDIA_KINDS, "none", PRIVATE]
SEGMENT_OPTIONS = [*SEGMENT_KINDS, "none"]


@dataclass(frozen=True, kw_only=True)
class JamfinSensorEntityDescription(SensorEntityDescription):
    """Describes a Jamfin sensor."""

    value_fn: Callable[[JamfinState], StateType]
    attrs_fn: Callable[[JamfinState], dict[str, Any]] | None = None
    # Attributes that need the client too (HA art URLs, the fetched theme list)
    client_attrs_fn: Callable[[JamfinState, JamfinClient], dict[str, Any]] | None = None
    # 0.5.2: attributes while Jamfin is offline; with it the sensor stays available (unknown)
    offline_attrs_fn: Callable[[JamfinClient], dict[str, Any]] | None = None
    required_feature: str | None = None


def _playback(state: JamfinState) -> str | None:
    return state.player_state if state.player_state in PLAYBACK_OPTIONS else None


def _playback_attrs(state: JamfinState) -> dict[str, Any]:
    media = state.media
    return {
        "private": state.private,
        "source": state.source,
        "app_state": state.app_state,
        "title": media.title if media else None,
        "kind": media.kind if media else None,
        "series": media.series if media else None,
        # A trailer, extra or the pre-show: shown here, never as the sensor's state (section 7.2)
        "preview_state": state.preview.state if state.preview else None,
        "preview_kind": state.preview.kind if state.preview else None,
        "preview_title": state.preview.title if state.preview else None,
    }


def _profile(state: JamfinState) -> str | None:
    return PRIVATE if state.private else state.profile_name


def _media_kind(state: JamfinState) -> str | None:
    if state.private:
        return PRIVATE
    if state.media is None:
        # Only a preview plays: its kind (trailer / preshow), nothing else changes
        if state.preview is not None and state.preview.kind in MEDIA_KINDS:
            return state.preview.kind
        return "none"
    return state.media.kind


def _chapter(state: JamfinState) -> str | None:
    if state.chapters is None or (chapter := state.chapters.current_chapter) is None:
        return None
    return chapter.name or f"Chapter {state.chapters.current + 1}"  # type: ignore[operator]


def _chapter_attrs(state: JamfinState) -> dict[str, Any]:
    chapters = state.chapters
    chapter = chapters.current_chapter if chapters else None
    return {
        "index": chapters.current if chapters else None,
        "start": chapter.start if chapter else None,
        "count": len(chapters.items) if chapters else 0,
    }


def _segment(state: JamfinState) -> str | None:
    if state.private:
        return None
    if state.segment is None:
        return "none"
    return state.segment.kind


def _segment_attrs(state: JamfinState) -> dict[str, Any]:
    segment = state.segment
    return {
        "start": segment.start if segment else None,
        "end": segment.end if segment else None,
        "action": segment.action if segment else None,
    }


def _movie_night(state: JamfinState) -> str | None:
    if (night := state.movienight) is None:
        return "idle"
    return night.phase


def _movie_night_attrs(state: JamfinState) -> dict[str, Any]:
    night = state.movienight
    if night is None:
        return {
            "countdown_kind": None,
            "countdown_ends_at": None,
            "theme": None,
            "picks_per_player": None,
            "auto_advance": None,
            "host": None,
            "round": None,
            "round_name": None,
            "match": None,
            "matches_in_round": None,
            "players": [],
            "matchup": None,
            "champion": None,
            "join_url": None,
        }
    return {
        "countdown_kind": night.countdown_kind,
        "countdown_ends_at": night.countdown_ends_at.isoformat()
        if night.countdown_ends_at
        else None,
        "theme": night.theme,
        "picks_per_player": night.picks_per_player,
        "auto_advance": night.auto_advance,
        "host": night.host,
        "round": night.round,
        "round_name": night.round_name,
        "match": night.match_number,
        "matches_in_round": night.matches_in_round,
        "players": [p.as_dict() for p in night.players],
        "matchup": night.match.as_dict() if night.match else None,
        "champion": night.champion.as_dict() if night.champion else None,
        # Holds the night's random token: keep it off public dashboards, logs and notifications
        "join_url": night.join_url,
    }


def _night_film(client: JamfinClient, film: NightFilm | None) -> dict[str, Any] | None:
    """Return a film with ``poster``: its Home Assistant URL (API v1.3), else ``None``."""
    if film is None:
        return None
    return {**film.as_dict(), "poster": client.night_poster_url(film.id, film.poster)}


def _movie_night_client_attrs(state: JamfinState, client: JamfinClient) -> dict[str, Any]:
    """Posters (HA-proxied, no Jellyfin token) and the themes ``start_movie_night`` accepts."""
    attrs: dict[str, Any] = {"themes": list(client.themes or [])}
    night = state.movienight
    if night is None:
        return attrs
    if night.match is not None:
        attrs["matchup"] = {
            **night.match.as_dict(),
            "a": _night_film(client, night.match.a),
            "b": _night_film(client, night.match.b),
        }
    attrs["champion"] = _night_film(client, night.champion)
    return attrs


def _colors(state: JamfinState) -> FilmColors | None:
    return state.media.colors if state.media is not None else None


def _colour(state: JamfinState) -> str | None:
    colors = _colors(state)
    return colors.dominant if colors else None


def _colour_attrs(state: JamfinState) -> dict[str, Any]:
    colors = _colors(state)
    if colors is None:
        return {
            "accent": None,
            "palette": [],
            "dominant_rgb": None,
            "accent_rgb": None,
            "source": None,
        }
    return {
        "accent": colors.accent,
        "palette": list(colors.palette),
        "dominant_rgb": colors.dominant_rgb,
        "accent_rgb": colors.accent_rgb,
        "source": colors.source,
    }


SENSORS: tuple[JamfinSensorEntityDescription, ...] = (
    JamfinSensorEntityDescription(
        key="playback",
        translation_key="playback",
        device_class=SensorDeviceClass.ENUM,
        options=PLAYBACK_OPTIONS,
        value_fn=_playback,
        attrs_fn=_playback_attrs,
    ),
    JamfinSensorEntityDescription(
        key="profile",
        translation_key="profile",
        value_fn=_profile,
        attrs_fn=lambda state: {"profile_id": state.profile_id, "private": state.private},
        client_attrs_fn=profile_attributes,
        offline_attrs_fn=lambda client: {"profile_id": None} | profile_attributes(None, client),
    ),
    JamfinSensorEntityDescription(
        key="media_kind",
        translation_key="media_kind",
        device_class=SensorDeviceClass.ENUM,
        options=MEDIA_KIND_OPTIONS,
        value_fn=_media_kind,
    ),
    JamfinSensorEntityDescription(
        key="chapter",
        translation_key="chapter",
        value_fn=_chapter,
        attrs_fn=_chapter_attrs,
    ),
    JamfinSensorEntityDescription(
        key="segment",
        translation_key="segment",
        device_class=SensorDeviceClass.ENUM,
        options=SEGMENT_OPTIONS,
        value_fn=_segment,
        attrs_fn=_segment_attrs,
    ),
    JamfinSensorEntityDescription(
        key="movie_night",
        translation_key="movie_night",
        device_class=SensorDeviceClass.ENUM,
        options=list(MOVIENIGHT_PHASES),
        value_fn=_movie_night,
        attrs_fn=_movie_night_attrs,
        client_attrs_fn=_movie_night_client_attrs,
        required_feature=FEATURE_MOVIENIGHT,
    ),
    JamfinSensorEntityDescription(
        key="film_colour",
        translation_key="film_colour",
        value_fn=_colour,
        attrs_fn=_colour_attrs,
        required_feature=FEATURE_COLORS,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: JamfinConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the sensors."""
    async_add_gated_entities(entry, SENSORS, lambda d: JamfinSensor(entry, d), async_add_entities)


class JamfinSensor(JamfinEntity, SensorEntity):
    """A Jamfin sensor."""

    entity_description: JamfinSensorEntityDescription
    # The movie night join address holds the night's token: never in the recorder's history.
    # The theme list is static and long: not recorded either.
    # Profile pictures carry this run's art token: not recorded either.
    _unrecorded_attributes = frozenset({"join_url", "themes", "profiles"})

    @property
    def available(self) -> bool:
        """Offline too for a sensor with offline attributes (the last server / profiles)."""
        if self.entity_description.offline_attrs_fn is not None and not self.jamfin.connected:
            return requirements_met(self.jamfin.capabilities, self.entity_description)
        return super().available

    @property
    def native_value(self) -> StateType:
        """The sensor value."""
        if (state := self.jamfin_state) is None:
            return None
        return self.entity_description.value_fn(state)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Extra attributes."""
        description = self.entity_description
        if description.attrs_fn is None:
            return None
        if (state := self.jamfin_state) is None:
            if description.offline_attrs_fn is not None:
                return description.offline_attrs_fn(self.jamfin)
            return None
        attrs = description.attrs_fn(state)
        if description.client_attrs_fn is not None:
            attrs |= description.client_attrs_fn(state, self.jamfin)
        return attrs
