"""Base entity and shared helpers for Jamfin entities."""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Iterable, Mapping
from typing import TYPE_CHECKING, Any

from homeassistant.core import callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import Entity, EntityDescription
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .api import JamfinCommandError, JamfinNotConnectedError
from .const import DOMAIN, LAUNCH_WAIT, LOGGER, POWER_POKE_INTERVAL, POWER_SETTLE, POWER_WAIT
from .models import Capabilities, JamfinState

if TYPE_CHECKING:
    from . import JamfinConfigEntry
    from .client import JamfinClient

# Command error codes with their own translated message (PROTOCOL.md section 9.2)
COMMAND_ERROR_CODES = frozenset(
    {
        "unknown_command",
        "invalid_args",
        "not_playing",
        "unsupported",
        "not_available",
        "not_found",
        "no_profile",
        "not_in_foreground",
        "busy",
        "rate_limited",
        "timeout",
        "internal",
        "private",
        "not_now",
        # API v1.4
        "busy_other_profile",
        "no_trailer",
        # API v1.4, Jamfin TV 0.9.4: link_account's profile isn't one of the TV's
        "unknown_profile",
    }
)
# (command, code) pairs with a message of their own
_COMMAND_KEYS = {
    ("link_account", "busy"): "link_busy",
    ("link_account", "rate_limited"): "link_rate_limited",
    ("link_account", "not_in_foreground"): "link_not_in_foreground",
    ("link_account", "unknown_profile"): "link_unknown_profile",
    # Jamfin TV 0.9.3 answered an unknown link_account profile with no_profile
    ("link_account", "no_profile"): "link_unknown_profile",
    # API v1.5
    ("notify", "queue_full"): "notify_queue_full",
    ("notify", "rate_limited"): "notify_rate_limited",
    ("notify", "not_in_foreground"): "notify_not_in_foreground",
}
# Commands whose every error carries Jamfin's own message (the rest fall back to command_failed)
_MESSAGE_COMMANDS = frozenset({"link_account"})
# The JamFin Agent's review wrote the foreground error as "not_foreground"; treat both alike.
_CODE_ALIASES = {"not_foreground": "not_in_foreground"}
_VALIDATION_CODES = frozenset({"invalid_args", "unknown_command"})


async def async_send_command(
    client: JamfinClient,
    command: str,
    args: Mapping[str, Any] | None = None,
    *,
    wake: bool = True,
) -> dict[str, Any]:
    """Send a command; turn protocol errors into translated Home Assistant errors.

    With a launch entity set (options): when Jamfin is offline or not in front, start it,
    wait for its next hello (or for it to come to the front, max ``LAUNCH_WAIT`` s) and
    send the command once more; otherwise the original error is raised.

    0.5.2: with a power-on entity set and Jamfin offline, turn the TV on first, wait for it,
    launch (when a launch entity is set) and wait for Jamfin's hello; ``offline`` when the TV
    does not come on in time.

    ``wake=False`` (notify): never turns the TV on or starts Jamfin; the error is raised as is.
    """
    try:
        return await _async_send(client, command, args)
    except (JamfinNotConnectedError, JamfinCommandError) as err:
        if not wake:
            raise _translate(client, command, err) from err
        if isinstance(err, JamfinNotConnectedError) and client.power_entity is not None:
            await async_power_on(client)
        elif not _launchable(client, err) or not await async_launch(client):
            raise _translate(client, command, err) from err
        LOGGER.debug("%s: Jamfin is up; sending %s again", client.name, command)
    try:
        return await _async_send(client, command, args)
    except (JamfinNotConnectedError, JamfinCommandError) as err:
        raise _translate(client, command, err) from err


async def _async_send(
    client: JamfinClient, command: str, args: Mapping[str, Any] | None
) -> dict[str, Any]:
    return await client.async_command(command, args)


def _launchable(client: JamfinClient, err: Exception) -> bool:
    if client.launch_entity is None:
        return False
    if isinstance(err, JamfinNotConnectedError):
        return True
    return isinstance(err, JamfinCommandError) and (
        _CODE_ALIASES.get(err.code, err.code) == "not_in_foreground"
    )


async def async_launch(client: JamfinClient) -> bool:
    """Start Jamfin with the launch entity; True once it answered within ``LAUNCH_WAIT`` s."""
    entity_id = client.launch_entity
    if entity_id is None:
        return False
    hass = client.hass
    domain = entity_id.split(".", 1)[0]
    data: dict[str, Any] = {"entity_id": entity_id}
    if domain in ("button", "input_button"):
        service_name = "press"
    elif domain in ("select", "input_select"):
        option = client.launch_option or _jamfin_option(hass.states.get(entity_id))
        if option is None:
            LOGGER.warning("%s: %s has no Jamfin option to launch", client.name, entity_id)
            return False
        service_name, data["option"] = "select_option", option
    elif domain == "script":
        service_name = "turn_on"
    else:
        domain, service_name = "homeassistant", "turn_on"
    client.async_arm_launch()
    try:
        await hass.services.async_call(domain, service_name, data, blocking=True)
    except HomeAssistantError as err:
        LOGGER.warning("%s: launching Jamfin with %s failed: %s", client.name, entity_id, err)
        return False
    return await client.async_wait_front(LAUNCH_WAIT)


_POWER_SERVICES = {
    "switch": "turn_on",
    "media_player": "turn_on",
    "button": "press",
    "script": "turn_on",
}
# A switch / media_player in one of these states is not on yet
_NOT_ON = frozenset({"off", "standby", "unavailable", "unknown"})


async def async_power_on(client: JamfinClient) -> None:
    """Turn the TV on with the power-on entity, then launch Jamfin and wait for its hello.

    Raises ``offline`` when the TV does not come on (``POWER_WAIT`` s for a switch or
    media_player to report on) or Jamfin does not answer after it (``LAUNCH_WAIT`` s).
    """
    entity_id = client.power_entity
    assert entity_id is not None
    hass = client.hass
    domain = entity_id.split(".", 1)[0]
    service_name = _POWER_SERVICES.get(domain)
    if service_name is None:
        domain, service_name = "homeassistant", "turn_on"
    client.async_arm_launch()
    try:
        await hass.services.async_call(
            domain, service_name, {"entity_id": entity_id}, blocking=True
        )
    except HomeAssistantError as err:
        LOGGER.warning("%s: turning the TV on with %s failed: %s", client.name, entity_id, err)
        raise _offline(client) from err
    # The reconnect backoff may be long by now: keep trying every few seconds while the TV boots
    poke = hass.async_create_background_task(
        _async_poke(client), f"jamfin {client.name} power-on reconnect"
    )
    try:
        await _async_wait_up(client, domain, entity_id)
    finally:
        poke.cancel()


async def _async_poke(client: JamfinClient) -> None:
    while True:
        client.async_reconnect_now()
        await asyncio.sleep(POWER_POKE_INTERVAL)


async def _async_wait_up(client: JamfinClient, domain: str, entity_id: str) -> None:
    """After the power-on call: wait for the TV, launch Jamfin, wait for its hello."""
    if domain in ("switch", "media_player"):
        if not await _async_wait_on(client, entity_id, POWER_WAIT):
            LOGGER.warning("%s: %s did not turn on", client.name, entity_id)
            raise _offline(client)
    else:
        # No state to watch: give the TV time to boot (Jamfin may come up by itself)
        await client.async_wait_front(POWER_SETTLE)
    if client.connected:
        return
    if client.launch_entity is not None:
        up = await async_launch(client)
    else:
        up = await client.async_wait_front(LAUNCH_WAIT)
    if not up:
        raise _offline(client)


async def _async_wait_on(client: JamfinClient, entity_id: str, timeout: float) -> bool:
    """Wait for the entity to report on (or for Jamfin to answer); False on timeout."""
    try:
        async with asyncio.timeout(timeout):
            while True:
                state = client.hass.states.get(entity_id)
                if client.connected or (state is not None and state.state not in _NOT_ON):
                    return True
                await asyncio.sleep(0.2)
    except TimeoutError:
        return False


def _offline(client: JamfinClient) -> HomeAssistantError:
    return HomeAssistantError(
        translation_domain=DOMAIN,
        translation_key="offline",
        translation_placeholders={"name": client.name, "entity": client.power_entity or ""},
    )


def _jamfin_option(state: Any) -> str | None:
    """Return the app-launch select's Jamfin entry (the first option naming Jamfin)."""
    options = state.attributes.get("options") if state is not None else None
    if not isinstance(options, list):
        return None
    return next((o for o in options if isinstance(o, str) and "jamfin" in o.lower()), None)


def _translate(client: JamfinClient, command: str, err: Exception) -> HomeAssistantError:
    if not isinstance(err, JamfinCommandError):
        return HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="not_connected",
            translation_placeholders={"name": client.name},
        )
    code = _CODE_ALIASES.get(err.code, err.code)
    key = _COMMAND_KEYS.get((command, code)) or (
        f"command_{code}"
        if code in COMMAND_ERROR_CODES and command not in _MESSAGE_COMMANDS
        else "command_failed"
    )
    error_cls = ServiceValidationError if code in _VALIDATION_CODES else HomeAssistantError
    placeholders = {
        "name": client.name,
        "command": command,
        "code": err.code,
        "message": err.message or "",
    }
    if code == "busy_other_profile":
        # who plays what (the title is withheld for a private profile)
        position = err.data.get("position_s")
        placeholders |= {
            "profile_name": str(err.data.get("profile_name") or "Another profile"),
            "title": str(err.data.get("title") or "something"),
            "position": _clock(position) if isinstance(position, (int, float)) else "?",
        }
    error = error_cls(
        translation_domain=DOMAIN, translation_key=key, translation_placeholders=placeholders
    )
    # The details for automations / the add-on (``err.__cause__.data`` has them too)
    error.jamfin_code = err.code  # type: ignore[attr-defined]
    error.jamfin_data = dict(err.data)  # type: ignore[attr-defined]
    return error


def _clock(seconds: float) -> str:
    total = int(seconds)
    hours, rest = divmod(total, 3600)
    return f"{hours}:{rest // 60:02d}:{rest % 60:02d}" if hours else f"{rest // 60}:{rest % 60:02d}"


def requirements_met(capabilities: Capabilities | None, description: EntityDescription) -> bool:
    """Whether the TV offers what an entity description needs."""
    feature: str | None = getattr(description, "required_feature", None)
    command: str | None = getattr(description, "required_command", None)
    if feature is None and command is None:
        return True
    if capabilities is None:
        return False
    if feature is not None and feature not in capabilities.features:
        return False
    return command is None or command in capabilities.commands


@callback
def async_add_gated_entities[D: EntityDescription](
    entry: JamfinConfigEntry,
    descriptions: Iterable[D],
    factory: Callable[[D], Entity],
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add entities whose requirements are met now, and the rest once a hello offers them.

    Entities are never removed when a capability disappears; they turn unavailable.
    """
    client = entry.runtime_data
    descriptions = tuple(descriptions)
    added: set[str] = set()

    @callback
    def _async_add_new() -> None:
        new = []
        for description in descriptions:
            if description.key in added:
                continue
            if not requirements_met(client.capabilities, description):
                continue
            added.add(description.key)
            new.append(factory(description))
        if new:
            async_add_entities(new)

    _async_add_new()
    entry.async_on_unload(client.async_add_capabilities_listener(_async_add_new))


class JamfinEntity(Entity):
    """An entity of one Jamfin TV."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(
        self, entry: JamfinConfigEntry, description: EntityDescription | None = None
    ) -> None:
        """Initialise."""
        self.jamfin = entry.runtime_data
        if description is not None:
            self.entity_description = description
            self._attr_unique_id = f"{self.jamfin.jamfin_id}_{description.key}"
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, self.jamfin.jamfin_id)})

    @property
    def available(self) -> bool:
        """Available while the socket is up and the TV offers what this entity needs."""
        if not self.jamfin.connected:
            return False
        description = getattr(self, "entity_description", None)
        return description is None or requirements_met(self.jamfin.capabilities, description)

    @property
    def jamfin_state(self) -> JamfinState | None:
        """The current state, ``None`` while disconnected."""
        return self.jamfin.state if self.jamfin.connected else None

    async def async_added_to_hass(self) -> None:
        """Follow the client."""
        await super().async_added_to_hass()
        self.async_on_remove(self.jamfin.async_add_listener(self._handle_client_update))

    @callback
    def _handle_client_update(self) -> None:
        self.async_write_ha_state()


def profile_attributes(state: JamfinState | None, client: JamfinClient) -> dict[str, Any]:
    """Return the TV's profiles (pictures as HA URLs), the active one, the server (API v1.4).

    0.5.2: offline (``state`` is ``None``) the last server and profiles the TV reported
    (id and name; pictures need the TV), no active profile, ``jamfin_online: false``.
    """
    if state is None:
        return {
            "profiles": [
                {"id": p["id"], "name": p["name"], "picture": None}
                for p in client.cached_profiles or ()
            ],
            "active_profile": None,
            "server": dict(client.cached_server) if client.cached_server else None,
            "jamfin_online": False,
        }
    active = state.active_profile
    return {
        "profiles": [
            {
                "id": p.id,
                "name": p.name,
                "picture": client.art_url("profile", p.id) if p.picture is not None else None,
            }
            for p in state.profiles
        ],
        "active_profile": {"id": active.id, "name": active.name} if active is not None else None,
        "server": state.server.as_dict() if state.server is not None else None,
        "jamfin_online": True,
    }
