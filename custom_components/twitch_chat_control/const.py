"""Constants for the Twitch Chat & Channel Points Control integration."""
from __future__ import annotations

DOMAIN = "twitch_chat_control"

PLATFORMS: list[str] = []

# Config entry keys
CONF_CLIENT_ID = "client_id"
CONF_CLIENT_SECRET = "client_secret"
CONF_ACCESS_TOKEN = "access_token"
CONF_REFRESH_TOKEN = "refresh_token"
CONF_TOKEN_EXPIRES_AT = "token_expires_at"
CONF_BROADCASTER_LOGIN = "broadcaster_login"
CONF_BROADCASTER_ID = "broadcaster_id"
CONF_COMMAND_PREFIX = "command_prefix"

DEFAULT_COMMAND_PREFIX = "!"

# Events fired on the HA event bus
EVENT_CHAT_COMMAND = "twitch_chat_control_command"
EVENT_CHAT_MESSAGE = "twitch_chat_control_message"
EVENT_REWARD_REDEEMED = "twitch_chat_control_reward_redeemed"

# Twitch endpoints
DEVICE_CODE_URL = "https://id.twitch.tv/oauth2/device"
TOKEN_URL = "https://id.twitch.tv/oauth2/token"
VALIDATE_URL = "https://id.twitch.tv/oauth2/validate"
HELIX_URL = "https://api.twitch.tv/helix"
IRC_WS_URL = "wss://irc-ws.chat.twitch.tv:443"
EVENTSUB_WS_URL = "wss://eventsub.wss.twitch.tv/ws"

# Scopes requested during the device-code OAuth flow.
# chat:read / chat:edit  -> read & send chat messages via IRC
# channel:read:redemptions -> receive channel point redemption events via EventSub
OAUTH_SCOPES = "chat:read chat:edit channel:read:redemptions"

# Reconnect / retry tuning
RECONNECT_MIN_DELAY = 5
RECONNECT_MAX_DELAY = 120
TOKEN_REFRESH_SAFETY_MARGIN = 300  # refresh this many seconds before expiry

# How many times a failed background token refresh is retried (with
# exponential backoff) before giving up and asking the user to
# re-authorize. Avoids treating a single transient network error as a
# reason to prompt for re-authorization.
TOKEN_REFRESH_MAX_RETRIES = 4
TOKEN_REFRESH_RETRY_BASE_DELAY = 30  # seconds, doubles each retry
TOKEN_REFRESH_RETRY_MAX_DELAY = 900  # cap backoff at 15 minutes

SERVICE_SEND_MESSAGE = "send_message"
ATTR_MESSAGE = "message"
ATTR_CONFIG_ENTRY_ID = "config_entry_id"
