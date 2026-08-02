"""Twitch OAuth (device code grant) and Helix helpers."""
from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass
from typing import Any

from aiohttp import ClientSession

from .const import DEVICE_CODE_URL, HELIX_URL, TOKEN_URL, VALIDATE_URL


class TwitchAuthError(Exception):
    """Raised when a Twitch auth call fails."""


class TwitchAuthPending(Exception):
    """Raised while the user has not yet approved the device code."""


@dataclass
class DeviceCodeInfo:
    device_code: str
    user_code: str
    verification_uri: str
    expires_in: int
    interval: int


@dataclass
class TokenInfo:
    access_token: str
    refresh_token: str
    expires_at: float  # unix timestamp


async def async_request_device_code(
    session: ClientSession, client_id: str, scopes: str
) -> DeviceCodeInfo:
    """Start the device-code grant flow."""
    async with session.post(
        DEVICE_CODE_URL,
        data={"client_id": client_id, "scopes": scopes},
    ) as resp:
        payload = await resp.json()
        if resp.status != 200:
            raise TwitchAuthError(payload.get("message", "device_code_request_failed"))
        return DeviceCodeInfo(
            device_code=payload["device_code"],
            user_code=payload["user_code"],
            verification_uri=payload["verification_uri"],
            expires_in=payload["expires_in"],
            interval=payload.get("interval", 5),
        )


async def async_poll_device_token(
    session: ClientSession,
    client_id: str,
    client_secret: str | None,
    device_code: str,
    scopes: str,
) -> TokenInfo:
    """Poll once for the token tied to a device code.

    Raises TwitchAuthPending while the user hasn't approved yet, and
    TwitchAuthError on any other failure (expired, denied, ...).
    """
    data = {
        "client_id": client_id,
        "device_code": device_code,
        "scopes": scopes,
        "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
    }
    if client_secret:
        data["client_secret"] = client_secret

    async with session.post(TOKEN_URL, data=data) as resp:
        payload = await resp.json()
        if resp.status == 200:
            return TokenInfo(
                access_token=payload["access_token"],
                refresh_token=payload["refresh_token"],
                expires_at=time.time() + payload.get("expires_in", 3600),
            )
        message = payload.get("message", "")
        if resp.status == 400 and "authorization_pending" in message:
            raise TwitchAuthPending()
        raise TwitchAuthError(message or f"token_poll_failed_{resp.status}")


async def async_wait_for_device_token(
    session: ClientSession,
    client_id: str,
    client_secret: str | None,
    info: DeviceCodeInfo,
    scopes: str,
) -> TokenInfo:
    """Poll until the user approves the device code, or it expires."""
    deadline = time.time() + info.expires_in
    interval = info.interval
    while time.time() < deadline:
        await asyncio.sleep(interval)
        try:
            return await async_poll_device_token(
                session, client_id, client_secret, info.device_code, scopes
            )
        except TwitchAuthPending:
            continue
    raise TwitchAuthError("device_code_expired")


async def async_refresh_access_token(
    session: ClientSession,
    client_id: str,
    client_secret: str | None,
    refresh_token: str,
) -> TokenInfo:
    """Exchange a refresh token for a new access token."""
    data = {
        "client_id": client_id,
        "grant_type": "refresh_token",
        "refresh_token": refresh_token,
    }
    if client_secret:
        data["client_secret"] = client_secret

    async with session.post(TOKEN_URL, data=data) as resp:
        payload = await resp.json()
        if resp.status != 200:
            raise TwitchAuthError(payload.get("message", "token_refresh_failed"))
        return TokenInfo(
            access_token=payload["access_token"],
            refresh_token=payload.get("refresh_token", refresh_token),
            expires_at=time.time() + payload.get("expires_in", 3600),
        )


async def async_validate_token(session: ClientSession, access_token: str) -> dict[str, Any]:
    """Validate a token and return its metadata (login, user_id, scopes, ...)."""
    async with session.get(
        VALIDATE_URL,
        headers={"Authorization": f"OAuth {access_token}"},
    ) as resp:
        payload = await resp.json()
        if resp.status != 200:
            raise TwitchAuthError(payload.get("message", "token_invalid"))
        return payload


async def async_get_user_by_login(
    session: ClientSession, client_id: str, access_token: str, login: str
) -> dict[str, Any]:
    """Look up a Twitch user by login name via Helix."""
    async with session.get(
        f"{HELIX_URL}/users",
        params={"login": login},
        headers={
            "Client-Id": client_id,
            "Authorization": f"Bearer {access_token}",
        },
    ) as resp:
        payload = await resp.json()
        if resp.status != 200:
            raise TwitchAuthError(payload.get("message", "user_lookup_failed"))
        data = payload.get("data") or []
        if not data:
            raise TwitchAuthError("user_not_found")
        return data[0]
