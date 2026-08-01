"""Twitch EventSub WebSocket client for channel point redemption events."""
from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable

from aiohttp import ClientSession, ClientWebSocketResponse, WSMsgType

from .const import EVENTSUB_WS_URL, HELIX_URL, RECONNECT_MAX_DELAY, RECONNECT_MIN_DELAY

_LOGGER = logging.getLogger(__name__)

REWARD_REDEMPTION_TYPE = "channel.channel_points_custom_reward_redemption.add"


class TwitchEventSubClient:
    """Connects to Twitch EventSub over WebSocket and subscribes to
    channel-point-redemption events for a single broadcaster."""

    def __init__(
        self,
        session: ClientSession,
        client_id_getter: Callable[[], str],
        access_token_getter: Callable[[], str],
        broadcaster_id: str,
        on_redemption: Callable[[dict], Awaitable[None]],
    ) -> None:
        self._session = session
        self._client_id_getter = client_id_getter
        self._access_token_getter = access_token_getter
        self._broadcaster_id = broadcaster_id
        self._on_redemption = on_redemption
        self._ws: ClientWebSocketResponse | None = None
        self._task: asyncio.Task | None = None
        self._stopped = False
        self._ws_url = EVENTSUB_WS_URL

    def start(self) -> None:
        self._stopped = False
        self._task = asyncio.get_running_loop().create_task(self._run_forever())

    async def stop(self) -> None:
        self._stopped = True
        if self._ws is not None and not self._ws.closed:
            await self._ws.close()
        if self._task is not None:
            self._task.cancel()

    async def _run_forever(self) -> None:
        delay = RECONNECT_MIN_DELAY
        while not self._stopped:
            try:
                await self._connect_and_listen()
                delay = RECONNECT_MIN_DELAY
            except asyncio.CancelledError:
                raise
            except Exception as err:  # noqa: BLE001
                _LOGGER.warning("Twitch EventSub connection error: %s", err)
            if self._stopped:
                return
            self._ws_url = EVENTSUB_WS_URL
            await asyncio.sleep(delay)
            delay = min(delay * 2, RECONNECT_MAX_DELAY)

    async def _connect_and_listen(self) -> None:
        _LOGGER.debug("Connecting to Twitch EventSub at %s", self._ws_url)
        async with self._session.ws_connect(self._ws_url, heartbeat=30) as ws:
            self._ws = ws
            async for msg in ws:
                if msg.type != WSMsgType.TEXT:
                    if msg.type in (WSMsgType.CLOSED, WSMsgType.ERROR):
                        break
                    continue

                payload = json.loads(msg.data)
                metadata = payload.get("metadata", {})
                message_type = metadata.get("message_type")

                if message_type == "session_welcome":
                    session_id = payload["payload"]["session"]["id"]
                    await self._subscribe(session_id)
                elif message_type == "session_reconnect":
                    self._ws_url = payload["payload"]["session"]["reconnect_url"]
                    break
                elif message_type == "notification":
                    await self._handle_notification(payload["payload"])
                elif message_type == "revocation":
                    _LOGGER.warning(
                        "Twitch EventSub subscription revoked: %s",
                        payload.get("payload", {}).get("subscription", {}).get("status"),
                    )
                elif message_type == "session_keepalive":
                    continue
        self._ws = None

    async def _subscribe(self, session_id: str) -> None:
        body = {
            "type": REWARD_REDEMPTION_TYPE,
            "version": "1",
            "condition": {"broadcaster_user_id": self._broadcaster_id},
            "transport": {"method": "websocket", "session_id": session_id},
        }
        async with self._session.post(
            f"{HELIX_URL}/eventsub/subscriptions",
            json=body,
            headers={
                "Client-Id": self._client_id_getter(),
                "Authorization": f"Bearer {self._access_token_getter()}",
                "Content-Type": "application/json",
            },
        ) as resp:
            if resp.status != 202:
                text = await resp.text()
                _LOGGER.error(
                    "Failed to subscribe to channel point redemptions (%s): %s",
                    resp.status,
                    text,
                )

    async def _handle_notification(self, payload: dict) -> None:
        subscription = payload.get("subscription", {})
        if subscription.get("type") != REWARD_REDEMPTION_TYPE:
            return

        event = payload.get("event", {})
        await self._on_redemption(
            {
                "user": event.get("user_name"),
                "user_login": event.get("user_login"),
                "user_id": event.get("user_id"),
                "reward_id": event.get("reward", {}).get("id"),
                "reward_title": event.get("reward", {}).get("title"),
                "reward_cost": event.get("reward", {}).get("cost"),
                "user_input": event.get("user_input", ""),
                "status": event.get("status"),
                "redeemed_at": event.get("redeemed_at"),
            }
        )
