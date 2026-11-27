"""Minimal Telegram Bot API client."""
from __future__ import annotations

import json
from pathlib import Path

import requests

API = "https://api.telegram.org/bot{token}/{method}"
TIMEOUT = 30


def _call(cfg, method: str, **kwargs) -> dict:
    r = requests.post(API.format(token=cfg.telegram_token, method=method), timeout=TIMEOUT, **kwargs)
    data = r.json()
    if not data.get("ok"):
        raise RuntimeError(f"Telegram {method} failed: {data.get('description')}")
    return data["result"]


def send(cfg, text: str, buttons: list[tuple[str, str]] | None = None) -> int:
    payload = {"chat_id": cfg.telegram_chat_id, "text": text[:4096], "disable_web_page_preview": True}
    if buttons:
        payload["reply_markup"] = json.dumps(
            {"inline_keyboard": [[{"text": label[:64], "callback_data": data}] for label, data in buttons]}
        )
    return _call(cfg, "sendMessage", data=payload)["message_id"]


def send_video(cfg, path: str | Path, caption: str = "") -> int:
    with open(path, "rb") as f:
        res = _call(cfg, "sendVideo", data={"chat_id": cfg.telegram_chat_id, "caption": caption[:1024]},
                    files={"video": f})
    return res["message_id"]


def get_choice(cfg, prefix: str) -> str | None:
    """Return suffix of the latest callback_query whose data starts with `prefix`, from our chat."""
    updates = _call(cfg, "getUpdates", data={"allowed_updates": json.dumps(["callback_query"])})
    choice = None
    for u in updates:
        cq = u.get("callback_query")
        if not cq:
            continue
        chat_id = str(cq.get("message", {}).get("chat", {}).get("id", ""))
        data = cq.get("data", "")
        if chat_id == str(cfg.telegram_chat_id) and data.startswith(prefix):
            choice = data[len(prefix):]
            try:
                _call(cfg, "answerCallbackQuery", data={"callback_query_id": cq["id"], "text": "Qabul qilindi ✅"})
            except Exception:
                pass
    return choice


def get_choices(cfg, prefix: str) -> list[str]:
    """All callback suffixes (in order) from our chat whose data starts with `prefix`."""
    updates = _call(cfg, "getUpdates", data={"allowed_updates": json.dumps(["callback_query"])})
    out = []
    for u in updates:
        cq = u.get("callback_query")
        if not cq:
            continue
        chat_id = str(cq.get("message", {}).get("chat", {}).get("id", ""))
        data = cq.get("data", "")
        if chat_id == str(cfg.telegram_chat_id) and data.startswith(prefix):
            out.append(data[len(prefix):])
            try:
                _call(cfg, "answerCallbackQuery", data={"callback_query_id": cq["id"], "text": "Qabul qilindi ✅"})
            except Exception:
                pass
    return out
