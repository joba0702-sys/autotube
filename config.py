"""Configuration loaded from environment variables (GitHub Secrets)."""
from __future__ import annotations

import os
from dataclasses import dataclass, fields


class ConfigError(RuntimeError):
    pass


# dataclass field -> env var
ENV_MAP = {
    "telegram_token": "TELEGRAM_BOT_TOKEN",
    "telegram_chat_id": "TELEGRAM_CHAT_ID",
    "gemini_key": "GEMINI_API_KEY",
    "pexels_key": "PEXELS_API_KEY",
    "pixabay_key": "PIXABAY_API_KEY",
    "yt_client_id": "YT_CLIENT_ID",
    "yt_client_secret": "YT_CLIENT_SECRET",
    "yt_refresh_token": "YT_REFRESH_TOKEN",
    "ig_user_id": "IG_USER_ID",
    "ig_token": "IG_ACCESS_TOKEN",
    "github_token": "GITHUB_TOKEN",
    "github_repo": "GITHUB_REPOSITORY",
    "affiliate_text": "AFFILIATE_TEXT",
}

DEFAULT_NICHE = "how everyday things work and what they really cost (the money behind them)"


@dataclass
class Config:
    niche: str = DEFAULT_NICHE
    telegram_token: str = ""
    telegram_chat_id: str = ""
    gemini_key: str = ""
    pexels_key: str = ""
    pixabay_key: str = ""
    yt_client_id: str = ""
    yt_client_secret: str = ""
    yt_refresh_token: str = ""
    ig_user_id: str = ""
    ig_token: str = ""
    github_token: str = ""
    github_repo: str = ""
    affiliate_text: str = ""


SECRET_FIELDS = ("telegram_token", "gemini_key", "pexels_key", "yt_client_secret", "yt_refresh_token",
                 "ig_token", "github_token")


def redact(cfg, text) -> str:
    """Remove secret values from text before it goes to state (committed to git) or Telegram.

    requests' ConnectionError messages include the request URL, which can hold tokens
    (Telegram bot token in the path, access_token/key query params).
    """
    s = str(text)
    for f in SECRET_FIELDS:
        v = getattr(cfg, f, "") or ""
        if len(v) >= 6:
            s = s.replace(v, "***")
    return s


def load(required: list[str] | None = None) -> Config:
    """Build Config from env. `required` is a list of ENV var names that must be set."""
    for var in required or []:
        if not os.environ.get(var, "").strip():
            raise ConfigError(f"Missing env var: {var}")
    kwargs = {f: os.environ.get(env, "").strip() for f, env in ENV_MAP.items()}
    kwargs["niche"] = os.environ.get("NICHE", "").strip() or DEFAULT_NICHE
    return Config(**kwargs)
