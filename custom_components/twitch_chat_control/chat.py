"""Minimal Twitch IRC-over-WebSocket chat client.

Implements just enough of the Twitch IRC protocol (tags capability, PING/PONG,
PRIVMSG parsing) to receive chat messages and optionally send them back,
without pulling in a heavy external IRC library.
"""
from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Awaitable, Callable

from aiohttp import ClientSession, ClientWebSocketResponse, WSMsgType

from .const import IRC_WS_URL, RECONNECT_MAX_DELAY, RECONNECT_MIN_DELAY

_LOGGER = logging.getLogger(__name__)

# @badge-info=;display-name=SomeUser;... :someuser!someuser@someuser.tmi.twitch.tv PRIVMSG #channel :message text
_PRIVMSG_RE = re.compile(
    r"^(?:@(?P<tags>\S+) )?:(?P<user>[^!]+)!\S+ PRIVMSG #(?P<channel>\S+) :(?P<message>.*)$"
)


def _parse_tags(raw: str | None) -> dict[str, str]:
    if not raw:
        return {}
    tags: dict[str, str] = {}
    for pair in raw.split(";"):
        if "=" in pair:
            key, _, value = pair.partition("=")
            tags[key] = value
    return tags


class TwitchChatClient:
    """Connects to Twitch chat via the IRC-over-WebSocket endpoint."""

    def __init__(
        self,
        session: ClientSession,
        access_token_getter: Callable[[], str],
        bot_login: str,
        channel_login: str,
        on_message: Callable[[dict], Awaitable[None]],
    ) -> None:
        self._session = session
        self._access_token_getter = access_token_getter
        self._bot_login = bot_login
        self._channel_login = channel_login
        self._on_message = on_message
        self._ws: ClientWebSocketResponse | None = None
        self._task: asyncio.Task | None = None
        self._stopped = False

    def start(self) -> None:
        self._stopped = False
        self._task = asyncio.get_running_loop().create_task(self._run_forever())

    async def stop(self) -> None:
        self._stopped = True
        if self._ws is not None and not self._ws.closed:
            await self._ws.close()
        if self._task is not None:
            self._task.cancel()

    async def send_message(self, message: str) -> None:
        if self._ws is None or self._ws.closed:
            raise RuntimeError("Chat connection is not established")
        # Strip CR/LF to avoid IRC command injection via the message body.
        safe_message = message.replace("\r", " ").replace("\n", " ")
        await self._ws.send_str(
            f"PRIVMSG #{self._channel_login} :{safe_message}"
        )

    async def _run_forever(self) -> None:
        delay = RECONNECT_MIN_DELAY
        while not self._stopped:
            try:
                await self._connect_and_listen()
                delay = RECONNECT_MIN_DELAY
            except asyncio.CancelledError:
                raise
            except Exception as err:  # noqa: BLE001
                _LOGGER.warning("Twitch chat connection error: %s", err)
            if self._stopped:
                return
            await asyncio.sleep(delay)
            delay = min(delay * 2, RECONNECT_MAX_DELAY)

    async def _connect_and_listen(self) -> None:
        _LOGGER.debug("Connecting to Twitch chat as %s", self._bot_login)
        async with self._session.ws_connect(IRC_WS_URL, heartbeat=60) as ws:
            self._ws = ws
            token = self._access_token_getter()
            await ws.send_str("CAP REQ :twitch.tv/tags twitch.tv/commands")
            await ws.send_str(f"PASS oauth:{token}")
            await ws.send_str(f"NICK {self._bot_login}")
            await ws.send_str(f"JOIN #{self._channel_login}")

            async for msg in ws:
                if msg.type == WSMsgType.TEXT:
                    await self._handle_lines(msg.data)
                elif msg.type in (WSMsgType.CLOSED, WSMsgType.ERROR):
                    break
        self._ws = None

    async def _handle_lines(self, data: str) -> None:
        for line in data.split("\r\n"):
            if not line:
                continue
            if line.startswith("PING"):
                if self._ws is not None:
                    await self._ws.send_str(line.replace("PING", "PONG", 1))
                continue

            if "NOTICE" in line and (
                "Login authentication failed" in line
                or "Improperly formatted auth" in line
            ):
                _LOGGER.error("Twitch chat authentication failed: %s", line)
                continue

            match = _PRIVMSG_RE.match(line)
            if not match:
                continue

            tags = _parse_tags(match.group("tags"))
            await self._on_message(
                {
                    "user": tags.get("display-name") or match.group("user"),
                    "user_login": match.group("user"),
                    "message": match.group("message"),
                    "badges": tags.get("badges", ""),
                    "user_id": tags.get("user-id", ""),
                }
            )
