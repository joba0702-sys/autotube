"""Publisher agent: upload the rendered video to YouTube Shorts and Instagram Reels."""
from __future__ import annotations

import os
import time
from datetime import datetime

import requests

import state as state_mod
import telegram
from config import redact
from google_auth import access_token

YT_UPLOAD_URL = "https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&part=snippet,status"
GH_API = "https://api.github.com"
GH_UPLOADS = "https://uploads.github.com"
GRAPH = "https://graph.facebook.com/v21.0"

TIMEOUT = 30
UPLOAD_TIMEOUT = 1800
IG_POLL_INTERVAL = 10  # seconds
IG_POLL_TIMEOUT = 300  # seconds (5 minutes)
sleep = time.sleep  # patchable in tests


def _api_error(r: requests.Response) -> str:
    """Best-effort extraction of a human-readable error message from an API response."""
    try:
        data = r.json()
    except ValueError:
        return f"HTTP {r.status_code}: {r.text[:300]}"
    if isinstance(data, dict):
        err = data.get("error")
        if isinstance(err, dict) and err.get("message"):
            return f"HTTP {r.status_code}: {err['message']}"
        if isinstance(err, str):
            return f"HTTP {r.status_code}: {data.get('error_description') or err}"
        if data.get("message"):
            return f"HTTP {r.status_code}: {data['message']}"
    return f"HTTP {r.status_code}: {str(data)[:300]}"


def _check(r: requests.Response, what: str) -> requests.Response:
    if not 200 <= r.status_code < 300:
        raise RuntimeError(f"{what} failed: {_api_error(r)}")
    return r


# ---------------------------------------------------------------- YouTube

def _shorts_title(title: str) -> str:
    suffix = " #shorts"
    base = (title or "").strip()
    if base.lower().endswith("#shorts"):
        base = base[: -len("#shorts")].rstrip()
    return base[: 100 - len(suffix)].rstrip() + suffix


def _yt_clean(text: str) -> str:
    """YouTube rejects titles/descriptions containing '<' or '>' (invalidTitle / invalidDescription)."""
    return (text or "").replace("<", "").replace(">", "")


def _long_title(title: str) -> str:
    return (title or "").strip()[:100]


def upload_youtube(cfg, video: dict) -> str:
    hashtags = list(video.get("hashtags") or [])
    is_long = video.get("kind") == "long"
    title = _yt_clean(video.get("title", ""))
    tags = video.get("tags") or [h.lstrip("#") for h in hashtags if h.lstrip("#")]
    body = {
        "snippet": {
            "title": _long_title(title) if is_long else _shorts_title(title),
            "description": _yt_clean((video.get("description") or "") + "\n\n" + " ".join(hashtags))[:5000],
            "tags": [str(t)[:60] for t in tags][:15],
            "categoryId": "27",
            "defaultLanguage": "en",
        },
        "status": {"privacyStatus": "public", "selfDeclaredMadeForKids": False},
    }
    path = video["path"]
    size = os.path.getsize(path)
    token = access_token(cfg)
    r = requests.post(YT_UPLOAD_URL, json=body, timeout=TIMEOUT, headers={
        "Authorization": f"Bearer {token}",
        "X-Upload-Content-Type": "video/mp4",
        "X-Upload-Content-Length": str(size),
    })
    _check(r, "YouTube upload init")
    location = r.headers.get("Location")
    if not location:
        raise RuntimeError("YouTube upload init failed: no Location header in response")
    with open(path, "rb") as f:
        r = requests.put(location, data=f, timeout=UPLOAD_TIMEOUT, headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "video/mp4",
            "Content-Length": str(size),
        })
    _check(r, "YouTube upload")
    vid = r.json().get("id")
    if not vid:
        raise RuntimeError(f"YouTube upload failed: no id in response {r.text[:300]}")
    return vid


# ---------------------------------------------------------------- Instagram

def host_for_instagram(cfg, path) -> str:
    """Upload the video as a GitHub Release asset and return its public download URL.

    The Instagram Graph API fetches the video from a URL, so it must be publicly
    reachable: this only works if `cfg.github_repo` is a PUBLIC repository
    (assets of private repos require auth and Instagram cannot download them).
    Uses release tag `media-YYYY-MM-DD` (Moscow date), created as a prerelease if missing.
    """
    repo = cfg.github_repo
    headers = {"Authorization": f"Bearer {cfg.github_token}", "Accept": "application/vnd.github+json"}
    tag = f"media-{state_mod.today()}"
    r = requests.get(f"{GH_API}/repos/{repo}/releases/tags/{tag}", headers=headers, timeout=TIMEOUT)
    if r.status_code == 404:
        r = requests.post(f"{GH_API}/repos/{repo}/releases", headers=headers, timeout=TIMEOUT,
                          json={"tag_name": tag, "name": tag, "prerelease": True})
        _check(r, "GitHub release create")
    else:
        _check(r, "GitHub release lookup")
    release_id = r.json()["id"]
    name = f"short-{datetime.now(state_mod.MSK).strftime('%H%M%S')}.mp4"
    with open(path, "rb") as f:
        r = requests.post(f"{GH_UPLOADS}/repos/{repo}/releases/{release_id}/assets", params={"name": name},
                          data=f, timeout=UPLOAD_TIMEOUT,
                          headers={**headers, "Content-Type": "video/mp4"})
    _check(r, "GitHub asset upload")
    return r.json()["browser_download_url"]


def upload_instagram(cfg, video_url: str, caption: str) -> str:
    r = requests.post(f"{GRAPH}/{cfg.ig_user_id}/media", timeout=TIMEOUT, data={
        "media_type": "REELS",
        "video_url": video_url,
        "caption": (caption or "")[:2200],
        "share_to_feed": "true",
        "access_token": cfg.ig_token,
    })
    _check(r, "Instagram container create")
    creation_id = r.json()["id"]

    waited = 0
    status = {}
    while True:
        r = requests.get(f"{GRAPH}/{creation_id}", timeout=TIMEOUT, params={
            "fields": "status_code,status", "access_token": cfg.ig_token})
        _check(r, "Instagram container status")
        status = r.json()
        code = status.get("status_code")
        if code == "FINISHED":
            break
        if code in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"Instagram processing failed: {code} {status.get('status', '')}".strip())
        if waited >= IG_POLL_TIMEOUT:
            raise RuntimeError(f"Instagram processing timed out after {IG_POLL_TIMEOUT}s: "
                               f"{code} {status.get('status', '')}".strip())
        sleep(IG_POLL_INTERVAL)
        waited += IG_POLL_INTERVAL

    r = requests.post(f"{GRAPH}/{cfg.ig_user_id}/media_publish", timeout=TIMEOUT, data={
        "creation_id": creation_id, "access_token": cfg.ig_token})
    _check(r, "Instagram publish")
    return r.json()["id"]


# ---------------------------------------------------------------- agent

def _ig_caption(video: dict) -> str:
    parts = [video.get("title") or "", video.get("description") or "", " ".join(video.get("hashtags") or [])]
    return "\n\n".join(p for p in parts if p.strip())


YT_THUMB_URL = "https://www.googleapis.com/upload/youtube/v3/thumbnails/set"


def set_thumbnail(cfg, video_id: str, path: str) -> None:
    """Custom thumbnails need a phone-verified channel; failures are reported, not fatal."""
    with open(path, "rb") as f:
        r = requests.post(YT_THUMB_URL, params={"videoId": video_id}, data=f, timeout=120, headers={
            "Authorization": f"Bearer {access_token(cfg)}", "Content-Type": "image/jpeg"})
    _check(r, "YouTube thumbnail")


def _publish_youtube(cfg, video: dict) -> dict:
    if not (cfg.yt_client_id and cfg.yt_client_secret and cfg.yt_refresh_token):
        return {"skipped": "credentials not set"}
    vid = upload_youtube(cfg, video)
    is_long = video.get("kind") == "long"
    url = f"https://youtu.be/{vid}" if is_long else f"https://youtube.com/shorts/{vid}"
    result = {"id": vid, "url": url}
    if is_long and video.get("thumbnail") and os.path.exists(video["thumbnail"]):
        try:
            set_thumbnail(cfg, vid, video["thumbnail"])
        except Exception as e:
            result["thumbnail_error"] = redact(cfg, e)
    try:
        label = "uzun video" if is_long else "Short"
        telegram.send(cfg, f"✅ YouTube ({label}): {video.get('title', '')}\n{url}")
    except Exception:
        pass
    return result


def _publish_instagram(cfg, video: dict) -> dict:
    if video.get("kind") == "long":
        return {"skipped": "long video (YouTube only)"}
    if not (cfg.ig_user_id and cfg.ig_token and cfg.github_token and cfg.github_repo):
        return {"skipped": "credentials not set"}
    url = host_for_instagram(cfg, video["path"])
    return {"id": upload_instagram(cfg, url, _ig_caption(video)), "video_url": url}


def run(cfg, st: dict, dry_run: bool = False) -> dict:
    video = st.get("video")
    if not video:
        return {}
    published = st.setdefault("published", {})
    if dry_run:
        for p in ("youtube", "instagram"):
            print(f"[dry-run] would publish {video.get('path')} to {p}")
        result = {"youtube": {"skipped": "dry-run"}, "instagram": {"skipped": "dry-run"}}
        for p, v in result.items():  # never clobber a real upload id
            if not (isinstance(published.get(p), dict) and published[p].get("id")):
                published[p] = v
        return result

    for platform, fn in (("youtube", _publish_youtube), ("instagram", _publish_instagram)):
        prev = published.get(platform)
        if isinstance(prev, dict) and prev.get("id"):
            continue
        try:
            published[platform] = fn(cfg, video)
        except Exception as e:  # one platform's failure must not stop the other
            published[platform] = {"error": redact(cfg, e)}
    return published
