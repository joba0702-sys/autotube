"""Analyst agent: collect YouTube + Instagram channel statistics into state."""
from __future__ import annotations

import requests

import google_auth
from config import redact

YT_API = "https://www.googleapis.com/youtube/v3"
IG_API = "https://graph.facebook.com/v21.0"
TIMEOUT = 30


def _get(url: str, *, params: dict | None = None, headers: dict | None = None) -> dict:
    """GET JSON; raise RuntimeError with the API's message (never the URL, which may hold a token)."""
    r = requests.get(url, params=params, headers=headers, timeout=TIMEOUT)
    try:
        data = r.json()
    except ValueError:
        data = {}
    if r.status_code >= 400 or (isinstance(data, dict) and "error" in data):
        err = data.get("error") if isinstance(data, dict) else None
        msg = err.get("message") if isinstance(err, dict) else err
        raise RuntimeError(f"HTTP {r.status_code}: {msg or 'request failed'}")
    return data


def _int(v) -> int:
    try:
        return int(v)
    except (TypeError, ValueError):
        return 0


def youtube_stats(cfg) -> dict:
    headers = {"Authorization": f"Bearer {google_auth.access_token(cfg)}"}
    ch = _get(f"{YT_API}/channels", params={"part": "statistics,snippet", "mine": "true"}, headers=headers)
    items = ch.get("items") or []
    if not items:
        raise RuntimeError("no YouTube channel for this account")
    stats, snippet = items[0].get("statistics", {}), items[0].get("snippet", {})
    out = {
        "title": snippet.get("title", ""),
        "subscribers": _int(stats.get("subscriberCount")),
        "views": _int(stats.get("viewCount")),
        "video_count": _int(stats.get("videoCount")),
        "videos": [],
    }
    search = _get(f"{YT_API}/search", headers=headers, params={
        "part": "id", "forMine": "true", "type": "video", "order": "date", "maxResults": 10})
    ids = [it["id"]["videoId"] for it in search.get("items", []) if it.get("id", {}).get("videoId")]
    if ids:
        vids = _get(f"{YT_API}/videos", headers=headers,
                    params={"part": "statistics,snippet", "id": ",".join(ids)})
        for v in vids.get("items", []):
            s, sn = v.get("statistics", {}), v.get("snippet", {})
            out["videos"].append({
                "id": v.get("id", ""),
                "title": sn.get("title", ""),
                "views": _int(s.get("viewCount")),
                "likes": _int(s.get("likeCount")),
                "comments": _int(s.get("commentCount")),
                "published": sn.get("publishedAt", ""),
            })
    return out


def instagram_stats(cfg) -> dict:
    base = f"{IG_API}/{cfg.ig_user_id}"
    prof = _get(base, params={"fields": "followers_count,media_count,username", "access_token": cfg.ig_token})
    media = _get(f"{base}/media", params={
        "fields": "id,caption,like_count,comments_count,timestamp,permalink",
        "limit": 10, "access_token": cfg.ig_token})
    return {
        "username": prof.get("username", ""),
        "followers": _int(prof.get("followers_count")),
        "media_count": _int(prof.get("media_count")),
        "media": [{
            "id": m.get("id", ""),
            "caption": (m.get("caption") or "")[:200],
            "likes": _int(m.get("like_count")),
            "comments": _int(m.get("comments_count")),
            "timestamp": m.get("timestamp", ""),
            "permalink": m.get("permalink", ""),
        } for m in media.get("data", [])],
    }


def _collect(fn, cfg, has_creds: bool, dry_run: bool) -> dict:
    if dry_run:
        return {"skipped": "dry-run"}
    if not has_creds:
        return {"skipped": "credentials not set"}
    try:
        return fn(cfg)
    except Exception as e:  # one platform failing must not stop the other
        return {"error": redact(cfg, e)}


def run(cfg, st: dict, dry_run: bool = False) -> dict:
    yt_creds = bool(cfg.yt_client_id and cfg.yt_client_secret and cfg.yt_refresh_token)
    ig_creds = bool(cfg.ig_user_id and cfg.ig_token)
    yt = _collect(youtube_stats, cfg, yt_creds, dry_run)
    ig = _collect(instagram_stats, cfg, ig_creds, dry_run)
    videos = yt.get("videos") or []
    best = max(videos, key=lambda v: v.get("views", 0)) if videos else None
    st["stats"] = {"youtube": yt, "instagram": ig, "best": best}
    if dry_run:
        print("[dry-run] analyst: would fetch YouTube + Instagram stats")
    return st["stats"]
