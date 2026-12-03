"""Audio and subtitle track selects of a Jamfin TV."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from typing import Any

from homeassistant.components.select import SelectEntity, SelectEntityDescription
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import JamfinConfigEntry
from .const import DOMAIN
from .entity import JamfinEntity, async_add_gated_entities, async_send_command
from .models import Chapters, Track, Tracks

PARALLEL_UPDATES = 1

OPTION_OFF = "Off"


@dataclass(frozen=True, kw_only=True)
class JamfinSelectEntityDescription(SelectEntityDescription):
    """Describes a track select."""

    required_command: str
    subtitles: bool = False
    chapters: bool = False


SELECTS = (
    JamfinSelectEntityDescription(
        key="audio_track",
        translation_key="audio_track",
        required_command="set_audio_track",
        subtitles=False,
    ),
    JamfinSelectEntityDescription(
        key="subtitle_track",
        translation_key="subtitle_track",
        required_command="set_subtitle_track",
        subtitles=True,
    ),
    JamfinSelectEntityDescription(
        key="chapter",
        translation_key="chapter",
        required_command="seek",
        chapters=True,
    ),
)


def track_options(tracks: tuple[Track, ...]) -> dict[str, int]:
    """Label -> Jellyfin stream index; duplicate labels get the index appended."""
    bases = [t.title or t.language or f"Track {t.index}" for t in tracks]
    counts = Counter(bases)
    return {
        (base if counts[base] == 1 else f"{base} (#{track.index})"): track.index
        for base, track in zip(bases, tracks, strict=True)
    }


async def async_setup_entry(
    hass: HomeAssistant,
    entry: JamfinConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the track selects."""
    async_add_gated_entities(
        entry,
        SELECTS,
        lambda d: JamfinChapterSelect(entry, d) if d.chapters else JamfinTrackSelect(entry, d),
        async_add_entities,
    )


def chapter_options(chapters: Chapters) -> dict[str, int]:
    """Label -> chapter index; blank or duplicate names get the chapter number."""
    bases = [c.name or f"Chapter {i + 1}" for i, c in enumerate(chapters.items)]
    counts = Counter(bases)
    return {(base if counts[base] == 1 else f"{base} ({i + 1})"): i for i, base in enumerate(bases)}


class JamfinTrackSelect(JamfinEntity, SelectEntity):
    """Audio track or subtitles of the open player."""

    entity_description: JamfinSelectEntityDescription

    def _tracks(self) -> Tracks | None:
        state = self.jamfin_state
        return state.tracks if state is not None else None

    def _options(self) -> dict[str, int | None]:
        if (tracks := self._tracks()) is None:
            return {}
        if self.entity_description.subtitles:
            return {OPTION_OFF: None, **track_options(tracks.subtitle)}
        return dict(track_options(tracks.audio))

    @property
    def available(self) -> bool:
        """Only while a Jellyfin player with tracks is open."""
        return super().available and self._tracks() is not None

    @property
    def options(self) -> list[str]:
        """Track labels."""
        return list(self._options())

    @property
    def current_option(self) -> str | None:
        """The selected track."""
        if (tracks := self._tracks()) is None:
            return None
        selected = (
            tracks.subtitle_selected if self.entity_description.subtitles else tracks.audio_selected
        )
        for label, index in self._options().items():
            if index == selected:
                return label
        return None

    async def async_select_option(self, option: str) -> None:
        """Switch track."""
        options = self._options()
        if option not in options:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="unknown_track",
                translation_placeholders={"option": option},
            )
        index = options[option]
        args = {"off": True} if index is None else {"index": index}
        await async_send_command(self.jamfin, self.entity_description.required_command, args)


class JamfinChapterSelect(JamfinEntity, SelectEntity):
    """Chapter of the open player; picking one seeks to its start."""

    entity_description: JamfinSelectEntityDescription
    # Up to 200 entries per item: for cards, not for the recorder
    _unrecorded_attributes = frozenset({"chapters"})

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Every chapter of the open item: ``start`` (seconds) and ``name``."""
        chapters = self._chapters()
        return {"chapters": chapters.as_list() if chapters else []}

    def _chapters(self) -> Chapters | None:
        state = self.jamfin_state
        chapters = state.chapters if state is not None else None
        return chapters if chapters is not None and chapters.items else None

    @property
    def available(self) -> bool:
        """Only while the open item has chapters."""
        return super().available and self._chapters() is not None

    @property
    def options(self) -> list[str]:
        """Chapter names."""
        return list(chapter_options(chapters)) if (chapters := self._chapters()) else []

    @property
    def current_option(self) -> str | None:
        """The chapter the position is in."""
        if (chapters := self._chapters()) is None or chapters.current is None:
            return None
        for label, index in chapter_options(chapters).items():
            if index == chapters.current:
                return label
        return None

    async def async_select_option(self, option: str) -> None:
        """Seek to the chapter's start."""
        chapters = self._chapters()
        options = chapter_options(chapters) if chapters else {}
        if chapters is None or option not in options:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="unknown_chapter",
                translation_placeholders={"option": option},
            )
        start = chapters.items[options[option]].start
        await async_send_command(self.jamfin, "seek", {"position": float(start)})
