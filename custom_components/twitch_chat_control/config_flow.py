"""Config flow for Twitch Chat & Channel Points Control (device-code OAuth)."""
from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .auth import (
    DeviceCodeInfo,
    TwitchAuthError,
    TokenInfo,
    async_get_user_by_login,
    async_request_device_code,
    async_wait_for_device_token,
)
from .const import (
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
    OAUTH_SCOPES,
)

_LOGGER = logging.getLogger(__name__)

STEP_USER_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_CLIENT_ID): str,
        vol.Optional(CONF_CLIENT_SECRET, default=""): str,
        vol.Required(CONF_BROADCASTER_LOGIN): str,
    }
)


class TwitchChatControlConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle the config flow, including the Twitch device-code authorization."""

    VERSION = 1

    def __init__(self) -> None:
        self._client_id: str | None = None
        self._client_secret: str | None = None
        self._broadcaster_login: str | None = None
        self._device_info: DeviceCodeInfo | None = None
        self._token: TokenInfo | None = None
        self._task = None
        self._error: str | None = None
        self._reauth_entry: config_entries.ConfigEntry | None = None

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> config_entries.ConfigFlowResult:
        """Handle re-authorization when the stored token is no longer valid."""
        self._reauth_entry = self.hass.config_entries.async_get_entry(
            self.context["entry_id"]
        )
        self._client_id = entry_data[CONF_CLIENT_ID]
        self._client_secret = entry_data.get(CONF_CLIENT_SECRET) or None
        self._broadcaster_login = entry_data[CONF_BROADCASTER_LOGIN]
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        if user_input is None:
            return self.async_show_form(
                step_id="reauth_confirm",
                description_placeholders={"broadcaster_login": self._broadcaster_login},
            )

        session = async_get_clientsession(self.hass)
        try:
            self._device_info = await async_request_device_code(
                session, self._client_id, OAUTH_SCOPES
            )
        except TwitchAuthError as err:
            _LOGGER.error("Failed to request device code: %s", err)
            return self.async_show_form(
                step_id="reauth_confirm", errors={"base": "device_code_request_failed"}
            )

        return await self.async_step_device_auth()

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            self._client_id = user_input[CONF_CLIENT_ID].strip()
            self._client_secret = user_input.get(CONF_CLIENT_SECRET, "").strip() or None
            self._broadcaster_login = user_input[CONF_BROADCASTER_LOGIN].strip().lower()

            session = async_get_clientsession(self.hass)
            try:
                self._device_info = await async_request_device_code(
                    session, self._client_id, OAUTH_SCOPES
                )
            except TwitchAuthError as err:
                _LOGGER.error("Failed to request device code: %s", err)
                errors["base"] = "device_code_request_failed"
            else:
                return await self.async_step_device_auth()

        return self.async_show_form(
            step_id="user", data_schema=STEP_USER_SCHEMA, errors=errors
        )

    async def async_step_device_auth(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        assert self._device_info is not None
        session = async_get_clientsession(self.hass)

        if self._task is None:
            self._task = self.hass.async_create_task(
                async_wait_for_device_token(
                    session,
                    self._client_id,
                    self._client_secret,
                    self._device_info,
                    OAUTH_SCOPES,
                )
            )

        if not self._task.done():
            return self.async_show_progress(
                step_id="device_auth",
                progress_action="waiting_for_authorization",
                description_placeholders={
                    "verification_uri": self._device_info.verification_uri,
                    "user_code": self._device_info.user_code,
                },
                progress_task=self._task,
            )

        try:
            self._token = self._task.result()
        except TwitchAuthError as err:
            _LOGGER.error("Device code authorization failed: %s", err)
            self._error = str(err)
            return self.async_show_progress_done(next_step_id="auth_failed")

        return self.async_show_progress_done(next_step_id="finish")

    async def async_step_auth_failed(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        return self.async_abort(
            reason="auth_failed",
            description_placeholders={"error": self._error or "unknown"},
        )

    async def async_step_finish(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        assert self._token is not None
        session = async_get_clientsession(self.hass)

        try:
            user = await async_get_user_by_login(
                session, self._client_id, self._token.access_token, self._broadcaster_login
            )
        except TwitchAuthError as err:
            _LOGGER.error("Failed to resolve broadcaster user: %s", err)
            return self.async_abort(reason="user_lookup_failed")

        broadcaster_id = user["id"]
        broadcaster_login = user["login"]

        data = {
            CONF_CLIENT_ID: self._client_id,
            CONF_CLIENT_SECRET: self._client_secret,
            CONF_BROADCASTER_LOGIN: broadcaster_login,
            CONF_BROADCASTER_ID: broadcaster_id,
            CONF_ACCESS_TOKEN: self._token.access_token,
            CONF_REFRESH_TOKEN: self._token.refresh_token,
            CONF_TOKEN_EXPIRES_AT: self._token.expires_at,
        }

        if self._reauth_entry is not None:
            return self.async_update_reload_and_abort(self._reauth_entry, data=data)

        await self.async_set_unique_id(broadcaster_id)
        self._abort_if_unique_id_configured()

        return self.async_create_entry(
            title=f"Twitch: {broadcaster_login}",
            data=data,
            options={CONF_COMMAND_PREFIX: DEFAULT_COMMAND_PREFIX},
        )

    @staticmethod
    @callback
    def async_get_options_flow(
        config_entry: config_entries.ConfigEntry,
    ) -> "TwitchChatControlOptionsFlow":
        return TwitchChatControlOptionsFlow(config_entry)


class TwitchChatControlOptionsFlow(config_entries.OptionsFlow):
    """Options flow to change the chat command prefix."""

    def __init__(self, config_entry: config_entries.ConfigEntry) -> None:
        self._config_entry = config_entry

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(data=user_input)

        current = self._config_entry.options.get(
            CONF_COMMAND_PREFIX, DEFAULT_COMMAND_PREFIX
        )
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {vol.Required(CONF_COMMAND_PREFIX, default=current): str}
            ),
        )
