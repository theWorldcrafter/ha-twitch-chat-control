"""The Twitch Chat & Channel Points Control integration.

Connects to Twitch chat (IRC over WebSocket) and Twitch EventSub
(WebSocket) for a single broadcaster channel, and fires Home Assistant
bus events whenever:

  * a chat command (message starting with the configured prefix) is sent
  * any chat message is sent
  * a channel points custom reward is redeemed

Automations can trigger on these events (event_type
``twitch_chat_control_command`` / ``twitch_chat_control_message`` /
``twitch_chat_control_reward_redeemed``) to control anything in Home
Assistant.
"""
from __future__ import annotations

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field

import voluptuous as vol
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import async_call_later

from .auth import TwitchAuthError, async_refresh_access_token
from .chat import TwitchChatClient
from .const import (
    ATTR_CONFIG_ENTRY_ID,
    ATTR_MESSAGE,
    CONF_ACCESS_TOKEN,
    CONF_BROADCASTER_ID,
    CONF_BROADCASTER_LOGIN,
    CONF_CLIENT_ID,
    CONF_CLIENT_SECRET,
    CONF_COMMAND_PREFIX,
    CONF_REFRESH_TOKEN,
    CONF_TOKEN_EXPIRES_AT,
    DEFAULT_COMMAND_PREFIX,
    DOMAIN,
    EVENT_CHAT_COMMAND,
    EVENT_CHAT_MESSAGE,
    EVENT_REWARD_REDEEMED,
    SERVICE_SEND_MESSAGE,
    TOKEN_REFRESH_MAX_RETRIES,
    TOKEN_REFRESH_RETRY_BASE_DELAY,
    TOKEN_REFRESH_RETRY_MAX_DELAY,
    TOKEN_REFRESH_SAFETY_MARGIN,
)
from .eventsub import TwitchEventSubClient

_LOGGER = logging.getLogger(__name__)

SEND_MESSAGE_SCHEMA = vol.Schema(
    {
        vol.Required(ATTR_MESSAGE): cv.string,
        vol.Optional(ATTR_CONFIG_ENTRY_ID): cv.string,
    }
)


@dataclass
class TwitchRuntimeData:
    """Live objects for a single configured Twitch channel."""

    chat_client: TwitchChatClient
    eventsub_client: TwitchEventSubClient
    unsub_refresh: Callable[[], None] | None = field(default=None)


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up Twitch Chat & Channel Points Control from a config entry."""
    session = async_get_clientsession(hass)
    hass.data.setdefault(DOMAIN, {})

    async def ensure_fresh_token() -> str:
        expires_at = entry.data.get(CONF_TOKEN_EXPIRES_AT, 0)
        if time.time() < expires_at - TOKEN_REFRESH_SAFETY_MARGIN:
            return entry.data[CONF_ACCESS_TOKEN]
        return await _async_refresh_token(hass, entry)

    # Validate / refresh once up front so a stale token fails fast during setup.
    try:
        await ensure_fresh_token()
    except TwitchAuthError as err:
        raise ConfigEntryAuthFailed(f"Twitch authorization expired: {err}") from err

    async def on_chat_message(payload: dict) -> None:
        hass.bus.async_fire(EVENT_CHAT_MESSAGE, {**payload, "entry_id": entry.entry_id})

        prefix = entry.options.get(CONF_COMMAND_PREFIX, DEFAULT_COMMAND_PREFIX)
        message = payload["message"]
        if not message.startswith(prefix):
            return

        parts = message[len(prefix):].strip().split()
        if not parts:
            return
        command, args = parts[0].lower(), parts[1:]

        hass.bus.async_fire(
            EVENT_CHAT_COMMAND,
            {
                **payload,
                "command": command,
                "args": args,
                "entry_id": entry.entry_id,
            },
        )

    async def on_redemption(payload: dict) -> None:
        hass.bus.async_fire(
            EVENT_REWARD_REDEEMED, {**payload, "entry_id": entry.entry_id}
        )

    chat_client = TwitchChatClient(
        session=session,
        access_token_getter=lambda: entry.data[CONF_ACCESS_TOKEN],
        bot_login=entry.data[CONF_BROADCASTER_LOGIN],
        channel_login=entry.data[CONF_BROADCASTER_LOGIN],
        on_message=on_chat_message,
    )
    eventsub_client = TwitchEventSubClient(
        session=session,
        client_id_getter=lambda: entry.data[CONF_CLIENT_ID],
        access_token_getter=lambda: entry.data[CONF_ACCESS_TOKEN],
        broadcaster_id=entry.data[CONF_BROADCASTER_ID],
        on_redemption=on_redemption,
    )

    chat_client.start()
    eventsub_client.start()

    runtime = TwitchRuntimeData(chat_client=chat_client, eventsub_client=eventsub_client)
    hass.data[DOMAIN][entry.entry_id] = runtime

    def schedule_refresh() -> None:
        """Schedule the next refresh based on when the current token expires."""
        expires_at = entry.data.get(CONF_TOKEN_EXPIRES_AT, time.time() + 3600)
        delay = max(60, expires_at - time.time() - TOKEN_REFRESH_SAFETY_MARGIN)
        runtime.unsub_refresh = async_call_later(hass, delay, _make_refresh_attempt(0))

    def _make_refresh_attempt(retry_count: int) -> Callable:
        async def _attempt(_now) -> None:
            try:
                await _async_refresh_token(hass, entry)
            except TwitchAuthError as err:
                if retry_count < TOKEN_REFRESH_MAX_RETRIES:
                    backoff = min(
                        TOKEN_REFRESH_RETRY_MAX_DELAY,
                        TOKEN_REFRESH_RETRY_BASE_DELAY * (2**retry_count),
                    )
                    _LOGGER.warning(
                        "Twitch token refresh failed (attempt %s/%s), retrying in %ss: %s",
                        retry_count + 1,
                        TOKEN_REFRESH_MAX_RETRIES,
                        backoff,
                        err,
                    )
                    runtime.unsub_refresh = async_call_later(
                        hass, backoff, _make_refresh_attempt(retry_count + 1)
                    )
                else:
                    _LOGGER.error(
                        "Twitch token refresh failed after %s attempts, "
                        "starting re-authorization: %s",
                        TOKEN_REFRESH_MAX_RETRIES,
                        err,
                    )
                    entry.async_start_reauth(hass)
                    # Do not reschedule: a successful reauth reloads the entry
                    # (which calls schedule_refresh() again on fresh setup).
                    # Rescheduling here would keep spawning a new reauth flow
                    # every retry interval instead of prompting once.
                return
            schedule_refresh()

        return _attempt

    schedule_refresh()

    async def handle_send_message(call: ServiceCall) -> None:
        target_entry_id = call.data.get(ATTR_CONFIG_ENTRY_ID)
        if target_entry_id:
            target = hass.data[DOMAIN].get(target_entry_id)
            if target is None:
                raise HomeAssistantError(f"Unknown config_entry_id: {target_entry_id}")
        else:
            entries = list(hass.data[DOMAIN].values())
            if len(entries) != 1:
                raise HomeAssistantError(
                    "Multiple Twitch channels configured; specify config_entry_id"
                )
            target = entries[0]
        await target.chat_client.send_message(call.data[ATTR_MESSAGE])

    if not hass.services.has_service(DOMAIN, SERVICE_SEND_MESSAGE):
        hass.services.async_register(
            DOMAIN, SERVICE_SEND_MESSAGE, handle_send_message, schema=SEND_MESSAGE_SCHEMA
        )

    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    runtime: TwitchRuntimeData | None = hass.data.get(DOMAIN, {}).pop(entry.entry_id, None)
    if runtime is not None:
        if runtime.unsub_refresh is not None:
            runtime.unsub_refresh()
        await runtime.chat_client.stop()
        await runtime.eventsub_client.stop()

    if not hass.data.get(DOMAIN):
        hass.services.async_remove(DOMAIN, SERVICE_SEND_MESSAGE)

    return True


async def _async_update_listener(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Reload the entry when its options (e.g. command prefix) change."""
    await hass.config_entries.async_reload(entry.entry_id)


async def _async_refresh_token(hass: HomeAssistant, entry: ConfigEntry) -> str:
    """Refresh the stored Twitch access token and persist it on the entry."""
    session = async_get_clientsession(hass)
    token = await async_refresh_access_token(
        session,
        entry.data[CONF_CLIENT_ID],
        entry.data.get(CONF_CLIENT_SECRET) or None,
        entry.data[CONF_REFRESH_TOKEN],
    )
    hass.config_entries.async_update_entry(
        entry,
        data={
            **entry.data,
            CONF_ACCESS_TOKEN: token.access_token,
            CONF_REFRESH_TOKEN: token.refresh_token,
            CONF_TOKEN_EXPIRES_AT: token.expires_at,
        },
    )
    return token.access_token
