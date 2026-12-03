"""Home Assistant's own art proxy for Jamfin pictures (API v1.3).

Movie night's posters and the tiles ``jamfin.browse`` returns are served from Home Assistant
(``/api/jamfin/<entry>/art/<kind>/<id>?token=…``), so a dashboard on a phone outside the LAN
shows them. The token is this integration's own per-run secret, like a media player's
``entity_picture``: never the TV's client key or a Jellyfin token. Only the pictures in the
state now (the night's films) or recently browsed are served, never arbitrary items.
"""

from __future__ import annotations

import hmac
from http import HTTPStatus

from aiohttp import web

from homeassistant.config_entries import ConfigEntryState
from homeassistant.helpers.http import KEY_AUTHENTICATED, KEY_HASS, HomeAssistantView

from .const import ART_VIEW_URL, DOMAIN


class JamfinArtView(HomeAssistantView):
    """Serve a Jamfin picture through Home Assistant."""

    url = ART_VIEW_URL
    name = "api:jamfin:art"
    # The token in the URL authorises the picture (an <img> can't send a bearer header)
    requires_auth = False

    async def get(
        self, request: web.Request, entry_id: str, kind: str, item_id: str
    ) -> web.Response:
        """Return the picture's bytes."""
        hass = request.app[KEY_HASS]
        entry = hass.config_entries.async_get_entry(entry_id)
        if entry is None or entry.domain != DOMAIN or entry.state is not ConfigEntryState.LOADED:
            return web.Response(status=HTTPStatus.NOT_FOUND)
        client = entry.runtime_data
        token = request.query.get("token", "")
        if not request.get(KEY_AUTHENTICATED) and not hmac.compare_digest(
            token.encode(), client.art_token.encode()
        ):
            return web.Response(status=HTTPStatus.UNAUTHORIZED)
        if (ref := client.art_ref(kind, item_id)) is None:
            return web.Response(status=HTTPStatus.NOT_FOUND)
        if (fetched := await client.async_fetch_image(ref)) is None:
            return web.Response(status=HTTPStatus.NOT_FOUND)
        content, content_type = fetched
        return web.Response(
            body=content,
            content_type=(content_type or "image/jpeg").split(";")[0].strip(),
            headers={"Cache-Control": "private, max-age=3600"},
        )
