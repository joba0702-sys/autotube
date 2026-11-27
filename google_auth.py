"""Exchange the long-lived YouTube refresh token for a short-lived access token."""
from __future__ import annotations

import requests

TOKEN_URL = "https://oauth2.googleapis.com/token"
_cache: dict[str, str] = {}


def access_token(cfg) -> str:
    if cfg.yt_refresh_token in _cache:
        return _cache[cfg.yt_refresh_token]
    r = requests.post(TOKEN_URL, data={
        "client_id": cfg.yt_client_id,
        "client_secret": cfg.yt_client_secret,
        "refresh_token": cfg.yt_refresh_token,
        "grant_type": "refresh_token",
    }, timeout=30)
    data = r.json()
    if "access_token" not in data:
        raise RuntimeError(f"Google token refresh failed: {data.get('error_description') or data}")
    _cache[cfg.yt_refresh_token] = data["access_token"]
    return data["access_token"]
