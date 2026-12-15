"""Constants for the Jamfin integration."""

from __future__ import annotations

import logging
from typing import Final

DOMAIN: Final = "jamfin"
LOGGER = logging.getLogger(__package__)

ZEROCONF_TYPE: Final = "_jamfin._tcp.local."
DEFAULT_PORT: Final = 8095
API_VERSION: Final = 1
SUPPORTED_API_VERSIONS: Final = frozenset({1})

# Config entry data keys
CONF_JAMFIN_ID: Final = "jamfin_id"
CONF_CLIENT_ID: Final = "client_id"
CONF_CLIENT_KEY: Final = "client_key"
CONF_ZEROCONF_NAME: Final = "zeroconf_name"
CONF_MODEL: Final = "model"
CONF_APP_VERSION: Final = "app_version"
CONF_CAPABILITIES: Final = "capabilities"
CONF_PIN: Final = "pin"
# 0.5.2: the last Jellyfin server ({id, name, url, addresses}) and profiles ([{id, name}]) the
# TV reported, served while Jamfin is offline (never a token; no pictures, they need the TV)
CONF_CACHED_SERVER: Final = "server"
CONF_CACHED_PROFILES: Final = "profiles"

# Options
CONF_MEDIA_PLAYER: Final = "media_player"
# 0.5.0: an entity that starts Jamfin on the TV (a button, or an app-launch select) and the
# select's option; used to retry a command once when Jamfin is offline or not in front
CONF_LAUNCH_ENTITY: Final = "launch_entity"
CONF_LAUNCH_OPTION: Final = "launch_option"
LAUNCH_DOMAINS: Final = ("button", "input_button", "select", "input_select", "script")
# How long a launch may take before the command's own error is raised (seconds)
LAUNCH_WAIT: Final = 15.0
# 0.5.2: an entity that powers the TV on, used before the launch when Jamfin is offline
CONF_POWER_ENTITY: Final = "power_entity"
POWER_DOMAINS: Final = ("switch", "media_player", "button", "script")
# How long a switch / media_player may take to report "on" (seconds)
POWER_WAIT: Final = 20.0
# A button or script has no state to watch: give the TV this long to boot (seconds)
POWER_SETTLE: Final = 8.0
# While the TV boots, try the socket again this often (seconds)
POWER_POKE_INTERVAL: Final = 2.0

# Home Assistant bus event fired for every Jamfin moment and derived transition
EVENT_JAMFIN: Final = "jamfin_event"

# Protocol events shown by the event entity (and offered as device triggers)
MOMENT_EVENTS: Final = (
    "preshow",
    "movienight",
    "movienight_winner",
    "movienight_lobby",
    "movienight_round",
    "credits_started",
    "next_up",
    "item_finished",
    # API v1.3 documents it; only Jamfin TV Beta sends it (Cinema extras)
    "intermission",
    # API v1.4: the outcome of jamfin.link_account (approved, declined, timeout, ...)
    "link_account",
)
# Protocol events that are device triggers / bus events only (too frequent for the entity)
TRIGGER_ONLY_EVENTS: Final = ("segment_started", "chapter_changed")
PROTOCOL_EVENTS: Final = MOMENT_EVENTS + TRIGGER_ONLY_EVENTS
# Triggers derived in Home Assistant from player state transitions
DERIVED_TRIGGERS: Final = (
    "started_playing",
    "paused",
    "resumed",
    "stopped",
    "turned_off",
)

PLAYER_STATES: Final = ("idle", "playing", "paused", "buffering", "stopped", "unknown")
ACTIVE_PLAYER_STATES: Final = frozenset({"playing", "paused", "buffering"})
MEDIA_KINDS: Final = ("film", "episode", "trailer", "preshow")
# player.preview (API v1, additive): a trailer / extra or the pre-show, never the main player state
PREVIEW_KINDS: Final = ("trailer", "preshow")
PREVIEW_STATES: Final = ("idle", "playing", "paused", "buffering")
# The state's movienight object (API v1.2); "idle" = no night open
MOVIENIGHT_PHASES: Final = (
    "idle",
    "lobby",
    "reveal",
    "match",
    "countdown",
    "tie",
    "bracket",
    "champion",
)
MOVIENIGHT_CONTROLS: Final = (
    "reveal",
    "show_now",
    "flip_now",
    "revote",
    "pause",
    "resume",
    "end",
)
MOVIENIGHT_RATINGS: Final = ("any", "G", "PG", "PG-13", "R", "NC-17")
# "intermission" (API v1.3): Jamfin TV Beta's intermission card holds the film (start = end)
SEGMENT_KINDS: Final = ("intro", "recap", "credits", "preview", "commercial", "intermission")
APP_STATES: Final = ("foreground", "background")
PRIVATE: Final = "private"

FEATURE_IMAGES: Final = "images"
FEATURE_COLORS: Final = "colors"
FEATURE_DISC_RELAY: Final = "disc_relay"
FEATURE_MOVIENIGHT: Final = "movienight"
# API v1.4 (Jamfin TV 0.9.3): profiles in the state, profile / force / trailer, link_account
FEATURE_PROFILES: Final = "profiles"
# API v1.5: notify (Home Assistant's alerts as a card on the TV)
FEATURE_NOTIFY: Final = "notify"

# HA-proxied pictures (movie night posters, jamfin.browse tiles)
ART_VIEW_URL: Final = "/api/jamfin/{entry_id}/art/{kind}/{item_id}"
ART_BROWSE_MAX: Final = 500

IMAGE_KINDS: Final = ("poster", "backdrop", "thumb", "logo", "banner", "chapter")

# Connection behaviour (PROTOCOL.md sections 6.3 and 10.1)
BACKOFF_STEPS: Final = (1.0, 2.0, 4.0, 8.0, 16.0, 30.0, 60.0)
BACKOFF_JITTER: Final = 0.2
BACKOFF_RESET_AFTER: Final = 60.0
RESOLVE_AFTER_FAILURES: Final = 3
# Close 4000 ("replaced"): usually our own reconnect racing the old socket, or an app restart.
# Retry after this delay; give up only after REPLACED_MAX_IN_A_ROW replaces in a row.
REPLACED_RETRY_DELAY: Final = 60.0
REPLACED_MAX_IN_A_ROW: Final = 5
CONNECT_TIMEOUT: Final = 10.0
HELLO_TIMEOUT: Final = 10.0
DEFAULT_PING_INTERVAL: Final = 20.0
DEFAULT_PONG_TIMEOUT: Final = 10.0
COMMAND_TIMEOUT: Final = 15.0
REST_TIMEOUT: Final = 10.0
SETUP_FIRST_CONNECT_WAIT: Final = 5.0
CLOCK_SKEW_IGNORE: Final = 1.0
ART_MAX_BYTES: Final = 5 * 1024 * 1024
DIRECT_ART_TIMEOUT: Final = 5.0
DIRECT_ART_RETRY_AFTER: Final = 600.0
