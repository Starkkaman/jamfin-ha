# jamfin-ha

A Home Assistant custom integration (`jamfin`) for **Jamfin TV**, our own Jellyfin client for Android TV
(repo `Starkkaman/Jamfin`). Jamfin runs a small local server on the TV; this integration finds it on the LAN (or
takes its address), pairs with a PIN shown on the TV, and keeps one WebSocket open per TV. Home Assistant gets live
playback state, Jamfin's "moments" (pre-show, movie night, credits, next up, item finished), media segments and
chapters, the active profile, film art and colours, and can send commands (play, pause, seek, skip intro, change
tracks, play a title). From **0.2.0** (with Jamfin TV 0.8.6 or later) Home Assistant can also **browse and search
the TV's library** in the media browser and play what you pick (Jamfin comes to the front), **pick a chapter**, and
**start a movie night**. From **0.3.0** (with Jamfin TV 0.9.1 or later) it **follows movie night** (phase, guests,
matchup, winner) and can **host it from the TV side** (theme and settings, reveal, show now, coin flip, revote,
pause, resume, end, a matchup's trailer); trailers and the pre-show no longer count as playback. From **0.4.0**
(with Jamfin TV 0.9.2 or later) the movie night sensor carries the **matchup's and the champion's posters** (served
by Home Assistant, so they work on a phone away from home) and the **list of themes**, the chapter select lists
**every chapter**, `jamfin.browse` returns **Continue watching** with resume points, `jamfin.play_item` can
**resume or start over**, and Jamfin TV Beta's **intermission** is a segment and a moment. From **0.5.0** (with
Jamfin TV 0.9.3 or later) actions can **pick the TV's profile** (`profile`, `force`), `jamfin.play_item` can play
a **trailer**, `jamfin.link_account` asks the TV to **approve a Jellyfin Quick Connect code**, the media player
(and the profile sensor) list the **profiles** (with pictures), the active one and the **Jellyfin server**, and an optional **launch
entity** brings Jamfin up when an action needs it.

**Status: 0.6.0.** Runs against Jamfin TV's local API (v1; the library, play and movie-night start need API v1.1,
Jamfin TV 0.8.6 / beta 0.8.0-beta10.6; the movie night sensor and host actions need API v1.2, Jamfin TV 0.9.1 /
beta 0.9.0-beta11.1; posters, themes, resume points and the intermission need API v1.3, Jamfin TV 0.9.2 / beta
0.9.0-beta11.2; profiles, trailers and account linking need API v1.4, Jamfin TV 0.9.3 / beta 0.9.0-beta11.3; alerts on the
TV (`jamfin.notify`) need API v1.5, Jamfin TV 0.12.0 / beta 0.12.0-beta14.0). The
test suite uses a fake Jamfin server that implements
[docs/PROTOCOL.md](docs/PROTOCOL.md). Targets Home Assistant
2026.11; the test suite runs on Home Assistant 2026.10.4 (the newest `pytest-homeassistant-custom-component` build).

- [docs/PROTOCOL.md](docs/PROTOCOL.md): the wire contract (discovery, pairing, REST, WebSocket, state, events,
  commands, security).
- [docs/HA-INTEGRATION.md](docs/HA-INTEGRATION.md): the original plan for the Home Assistant side.

## Install

### HACS (custom repository)

1. HACS > three-dot menu > **Custom repositories** > add `https://github.com/Starkkaman/jamfin-ha`, type
   **Integration**. (The repo is local only for now; this works once it is on GitHub.)
2. Install **Jamfin**, then restart Home Assistant.

### By hand

Copy `custom_components/jamfin/` into Home Assistant's `config/custom_components/` and restart.

No extra Python packages: the integration uses only aiohttp and zeroconf, which ship with Home Assistant.

## Set up (pairing)

1. **Open Jamfin on the TV** and leave it on screen. Pairing needs it in the foreground, because the TV shows the PIN.
2. In Home Assistant: **Settings > Devices & services**.
   - If the TV was discovered (zeroconf `_jamfin._tcp`), click **Add** on the discovered "Example TV" card and
     confirm. Only then does the TV show a PIN.
   - Otherwise **Add integration > Jamfin** and enter the TV's address, for example `192.168.20.63`, port `8095`.
     **Discovery (mDNS) does not cross subnets**: on a split network Home Assistant (192.168.1.x) and the TV (192.168.20.x) are
     on different subnets, so manual entry is the normal path unless the router reflects mDNS. Give the TV a DHCP
     reservation so its address stays put.
3. Type the **6-digit PIN** the TV shows. It is valid for 2 minutes and allows 3 tries; after that ask for a new PIN.
   Three failed pairings lock pairing on the TV for 15 minutes.
4. Done. The TV keeps the pairing under Jamfin Settings > Home Assistant, where it can be revoked. If it is revoked
   (or Jamfin is reinstalled), Home Assistant asks to **re-authenticate**: open Jamfin and type the new PIN; the old
   key is replaced, not added.

Deleting the integration entry unpairs from the TV (best effort; the TV may be off).

**Options**: *Media player* on/off. It defaults to **off** when the core **Jellyfin** integration is set up (that one
already shows Jamfin's session as a media player), otherwise on. Everything else is there either way.

## Entities

One device per TV ("Example TV", model and Jamfin version from the TV).

| Entity | Example id | Notes |
|---|---|---|
| Media player (optional) | `media_player.example_tv` | `off` = TV unreachable, `on` = Jamfin in the background (or a disc before beta 5b), `idle`, `playing`, `paused`, `buffering`. Title, series, season/episode, position, duration, poster. Play/pause/stop/seek, next/previous = chapters. **Media browser** (Continue watching, Next up, Recently added, Movies, Shows → seasons → episodes, Collections, Live TV channels, My list) and **search** (films, series, episodes, people), with posters; picking an item plays it in Jamfin and brings Jamfin to the front. `play_media` also takes a Jellyfin item id. |
| Playback | `sensor.example_tv_playback` | `idle`, `playing`, `paused`, `buffering`, `stopped` (`unknown` for a disc before beta 5b). Attributes `private`, `title`, `kind`, `series`, `source`, `app_state`, and `preview_state`, `preview_kind`, `preview_title` while a trailer, extra or the pre-show plays as a preview (the state stays as it was, usually `idle`, so lights don't change for trailers). |
| Profile | `sensor.example_tv_profile` | Active Jellyfin profile name, `private`, or unknown (profile picker). Attribute `profile_id`. |
| Media kind | `sensor.example_tv_media_kind` | `film`, `episode`, `trailer`, `preshow`, `none`, `private` (`trailer` / `preshow` also while only a preview plays). |
| Movie night | `sensor.example_tv_movie_night` | `idle`, `lobby`, `bracket`, `match`, `countdown`, `tie`, `reveal`, `champion`. Attributes `countdown_kind`, `countdown_ends_at`, `theme`, `picks_per_player`, `auto_advance`, `host`, `round`, `round_name`, `match` (number), `matches_in_round`, `players` (`name`, `emoji`, `colour`, `picked`, `of`, `away`, `host`), `matchup` (`a` / `b` films with `id`, `title`, `year`, `poster`; `voted` names; `winner`, `votes_a`, `votes_b`, `coin_flip` only at the reveal), `champion` (same film shape), `themes` (`id`, `name`, `group`: what `jamfin.start_movie_night` takes as `theme`), `join_url` (**sensitive**, see Privacy). `poster` is a Home Assistant URL (`/api/jamfin/…/art/poster/<id>?token=…`, usable as an `<img>` source anywhere Home Assistant is reachable) or `null`. Needs Jamfin TV 0.9.1+; posters and themes 0.9.2+. |
| Chapter | `sensor.example_tv_chapter` | Current chapter name; attributes `index`, `start`, `count`. |
| Segment | `sensor.example_tv_segment` | `intro`, `recap`, `credits`, `preview`, `commercial`, `intermission` (Jamfin TV Beta), `none`; attributes `start`, `end`, `action`. |
| Film colour | `sensor.example_tv_film_colour` | State = dominant colour `#rrggbb`; attributes `accent`, `palette`, `dominant_rgb`, `accent_rgb`, `source`. Needs the TV's `colors` feature. |
| Poster, Backdrop | `image.example_tv_poster`, `image.example_tv_backdrop` | Art of the current item (during the pre-show: of the film). Loaded from Jellyfin directly, through the TV's art proxy when Home Assistant can't reach Jellyfin. |
| Thumbnail, Logo, Banner, Chapter image | `image.example_tv_…` | Disabled by default. |
| In disc menu | `binary_sensor.example_tv_in_disc_menu` | Appears once Jamfin offers the disc relay (beta 5b). |
| Jamfin moments | `event.example_tv_jamfin_moments` | Event types `preshow`, `movienight`, `movienight_winner`, `movienight_lobby` (a guest joins, leaves or is taken out), `movienight_round` (a matchup opens), `credits_started`, `next_up`, `item_finished`, with the event's data as attributes. |
| Skip segment, Next chapter, Previous chapter, Go home | `button.example_tv_…` | Same behaviour as the TV remote. |
| Start movie night | `button.example_tv_start_movie_night` | Opens movie night's lobby on the TV (Jamfin TV 0.8.6+). |
| Audio track, Subtitles | `select.example_tv_audio_track`, `select.example_tv_subtitles` | Tracks of the open player ("Off" for subtitles); unavailable without a Jellyfin player. |
| Chapter | `select.example_tv_chapter` | Chapters of the open item; picking one seeks to its start. Attribute `chapters` (`start` in seconds, `name`) lists them all. Unavailable without chapters. |

Entities other than the media player are **unavailable while the TV is unreachable**; the media player shows **off**.
When Android stops Jamfin in the background, that is what Home Assistant sees until Jamfin starts again (Jamfin has
no foreground service, by decision).

### Device triggers

In the automation editor, pick the TV device: *Pre-show started*, *Movie night vote opened*, *Movie night winner
picked*, *Movie night guest joined or left*, *Movie night matchup opened*, *Credits started*, *Next up shown*, *Item finished*, *Intermission started or ended* (Jamfin TV Beta), *Media segment started* (optionally one kind),
*Chapter changed*, and the playback transitions *Started playing*, *Paused*, *Resumed*, *Stopped*, *Turned off
(unreachable)*.

All of these are also fired on the bus as `jamfin_event` with `device_id`, `jamfin_id`, `event`, `data`, `derived`
(true for the playback transitions) and, for segments, `kind`.

### Actions

- `jamfin.play_item`: `config_entry_id`, `jellyfin_item_id`, optional `start_position` (seconds; leave out to resume,
  `0` from the start) or `from_start` (`true` from the beginning, `false` resume). With Jamfin TV 0.8.6+ Jamfin is brought to the front first and a series plays its next
  episode; older versions need Jamfin on screen. A disc item opens its film page.
- `jamfin.seek`: `config_entry_id`, `position` (seconds).
- `jamfin.browse` (returns a response): `config_entry_id`, optional `path` (`continue` = Continue watching; empty =
  the root folders), `start`, `limit`. Returns `{path, title, start, total, items}`; each item has `id`, `kind`,
  `title`, `subtitle`, `year`, `playable`, `path`, `is_disc`, `position` (resume point, seconds), `runtime`
  (seconds), `played` and `poster` / `thumb` / `backdrop` as Home Assistant URLs. Jamfin TV 0.9.2+ for the resume
  points.
- `jamfin.start_movie_night`: `config_entry_id`, optional `theme` (id or name), `picks_per_player` (1-5), `max_rating`
  (`any`, `G` … `NC-17`), `max_minutes` (30-600, `0` = no limit), `unwatched_only`. Jamfin TV 0.9.1+ applies them in the
  lobby; 0.8.6 opens the lobby only.
- `jamfin.movienight_control`: `config_entry_id`, `command` = `reveal` (Start in the lobby, end the round in a
  matchup), `show_now`, `flip_now`, `revote`, `pause`, `resume`, `end`. Home Assistant acts as the host on the TV
  side; it never votes. "Doesn't fit movie night's current step" when the step doesn't allow it.
- `jamfin.movienight_trailer`: `config_entry_id`, `side` (`a` / `b`): the trailer of that film in the current matchup,
  as a preview (Playback stays `idle`, so no playing scene).
- Profiles (Jamfin TV 0.9.3+): `jamfin.play_item` and `jamfin.start_movie_night` take an optional `profile` (a
  Jellyfin user id from the media player's `profiles` attribute) and `force`. Jamfin switches to that profile first, as the
  picker does, but never away from another profile's playback unless `force` is on: "Robin is watching … on
  Example TV" otherwise. `jamfin.play_item` with `trailer: true` plays the item's trailer as a preview.
- `jamfin.link_account` (Jamfin TV 0.9.3+, returns a response): `config_entry_id`, `code` (a Jellyfin Quick Connect
  code), `profile`, optional `requester` (defaults to your Home Assistant user name). The TV asks "Link Home
  Assistant user … to …?" (Cancel focused); only **Link** approves the code with that profile. Returns
  `{status: "prompted", timeout_s: 60}`; the outcome is the `link_account` moment (`approved`, `declined`,
  `timeout`, `busy`, `rate_limited`, `error`). Refused while something plays and after 3 requests in 10 minutes.
  A refusal includes Jamfin's own message; an id that isn't one of the TV's profiles says "That Jellyfin profile
  isn't signed in on …". Profile ids may be dashed or not, in any case (Jamfin TV 0.9.4+).
- `jamfin.notify` (API v1.5, returns a response): `config_entry_id`, `title` (up to 80 characters), `message` (up
  to 300), optional `image_url` (http(s) from this Home Assistant or the Jellyfin server, up to 2 MB, fetched by the
  TV; e.g. a camera proxy URL), `pause`, `urgent`, `timeout_s` (3-120, default 10). A card top right over whatever
  Jamfin shows; `pause` pauses playback until OK; quiet during movie night unless `urgent`. Up to 3 on screen or
  waiting and 10 a minute. Never turns the TV on or starts Jamfin. Returns `{status: "shown" | "queued" | "quiet",
  id, image}`.

**Launch entity** (option): a button, script, or an app select (for example the Android TV integration's) that
starts Jamfin. When an action fails because Jamfin isn't on screen or the TV is offline, it is triggered (a select
picks its option naming Jamfin, or the *Launch option* you set), Home Assistant waits up to 15 s for Jamfin and
tries once more; otherwise the original error stays.

**Power-on entity** (option, 0.5.2): a switch, media player, button or script that turns the TV on. When an action
finds Jamfin offline, Home Assistant turns the TV on first (`switch.turn_on`, `media_player.turn_on`,
`button.press` or `script.turn_on`), waits up to 20 s for a switch or media player to report on (8 s for a button
or script), runs the launch entity, waits up to 15 s for Jamfin's hello and tries once more. If the TV or Jamfin
doesn't come up in time, the action fails with "… didn't come on".

**While the TV is off** (0.5.2): the media player and the profile sensor keep the last `server`
(`{id, name, url, addresses}`) and `profiles` (`[{id, name}]`, no pictures) the TV reported, with
`active_profile: null` and `jamfin_online: false`; online they show the live values and `jamfin_online: true`.

**`can_launch`** (0.5.3): media player attribute, `true` when a launch or power-on entity is set in the options.
Both are cached in the config entry (written only when they change), so they survive a restart. No tokens are
cached or shown.

Errors come back as readable messages, for example "Jamfin has to be on screen on Example TV for this" when
`play_item` or *Go home* is used while Jamfin is in the background (pause, seek, skip and tracks work as long as a
player is open).

## Example automations

Tint the living room to the film's accent colour when a film starts:

```yaml
alias: The lounge takes on the film's colour
triggers:
  - trigger: state
    entity_id: sensor.example_tv_playback
    to: playing
conditions:
  - condition: state
    entity_id: sensor.example_tv_media_kind
    state: film
  - condition: template
    value_template: "{{ state_attr('sensor.example_tv_film_colour', 'accent_rgb') is not none }}"
actions:
  - action: light.turn_on
    target:
      area_id: lounge
    data:
      rgb_color: "{{ state_attr('sensor.example_tv_film_colour', 'accent_rgb') }}"
      brightness_pct: 15
      transition: 3
mode: restart
```

Raise the lights when the credits start:

```yaml
alias: Lights up for the credits
triggers:
  - trigger: state
    entity_id: event.example_tv_jamfin_moments
    not_from: unavailable
conditions:
  - condition: state
    entity_id: event.example_tv_jamfin_moments
    attribute: event_type
    state: credits_started
actions:
  - action: light.turn_on
    target:
      area_id: lounge
    data:
      brightness_pct: 60
      transition: 8
mode: single
```

(The same works with the device trigger *Credits started* picked in the automation editor.)

## Privacy

Jamfin has a per-profile switch, **"Tell Home Assistant what's playing"**. Pairing Home Assistant does not switch it
on for anyone. With it **off** for the active profile, the TV only tells Home Assistant the playback state:

- Playback still shows `playing` / `paused` / `stopped` (with attribute `private: true`), so lights can follow it;
- Profile and Media kind show `private`; title, ids, chapters, segment, tracks, art and colours are cleared;
- no moments, segment or chapter events fire;
- the media browser and search answer "private" and show no titles;
- the movie night sensor keeps its phase and guests, but the matchup's films have no titles, ids or posters;
- commands still work.

With it **on**, everything above is sent. The connection is plain `ws://` on the LAN, protected by the pairing key
and a LAN-only check on the TV: the same exposure as Jellyfin's own HTTP on that network.

**The movie night sensor's `join_url` holds the night's random token**: anyone on the LAN with it can join the
night. jamfin-ha keeps it out of the recorder's history; keep it off public dashboards, logs and notifications too (use a
QR card only on a private dashboard).

**Poster URLs** (`matchup.a.poster`, `champion.poster`, `jamfin.browse` pictures) carry a random token jamfin-ha
makes at each start, like a media player's `entity_picture`: never the TV's key or a Jellyfin token. They only
serve the night's current posters and recently browsed pictures, and stop working when Home Assistant restarts.

## Development

```bash
python3.14 -m venv .venv      # or: uv venv --python 3.14 .venv
.venv/bin/pip install -r requirements_test.txt
.venv/bin/ruff check custom_components tests
.venv/bin/pytest -q
```

The tests run a fake Jamfin TV (`tests/fake_jamfin.py`, aiohttp on 127.0.0.1) and use the JSON examples of
PROTOCOL.md as shared fixtures (`tests/fixtures/`), so Jamfin can test its server against the same data.
