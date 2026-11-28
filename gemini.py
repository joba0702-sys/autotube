"""Minimal Gemini REST client returning parsed JSON."""
from __future__ import annotations

import os
import json
import re
import time
from typing import Any

import requests

MODEL = os.environ.get("GEMINI_MODEL", "").strip() or "gemini-3.8-flash"
URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
TIMEOUT = 240

_FENCE_RE = re.compile(r"^\s*```(?:json|JSON)?\s*\n?(.*?)\n?\s*```\s*$", re.DOTALL)


def parse_json_text(text: str) -> Any:
    """Strip optional ```json fences and parse. Raises ValueError with a snippet on failure."""
    raw = text or ""
    m = _FENCE_RE.match(raw)
    body = m.group(1) if m else raw.strip()
    try:
        return json.loads(body)
    except (json.JSONDecodeError, TypeError) as e:
        raise ValueError(f"Gemini returned invalid JSON ({e}): {raw[:200]!r}") from None


RETRY_STATUS = {429, 500, 502, 503, 504}
RETRY_WAITS = [15, 40, 80]  # per model; several models are tried in turn
FALLBACK_MODELS = ["gemini-flash-latest", "gemini-flash-lite-latest", "gemini-3.8-flash-lite"]
sleep = time.sleep


def _post(cfg, model: str, payload: dict):
    """POST with retries on overload/timeouts. Returns (status, data)."""
    last = None
    for attempt in range(len(RETRY_WAITS) + 1):
        try:
            r = requests.post(URL.format(model=model), headers={"x-goog-api-key": cfg.gemini_key},
                              json=payload, timeout=TIMEOUT)
            try:
                data = r.json()
            except ValueError:
                data = {"error": {"message": r.text[:200]}}
            if r.status_code == 200 and "error" not in data:
                return 200, data
            msg = data.get("error", {}).get("message") if isinstance(data.get("error"), dict) else data
            last = RuntimeError(f"Gemini HTTP {r.status_code}: {str(msg)[:200]}")
            if r.status_code not in RETRY_STATUS:
                raise last
        except (requests.Timeout, requests.ConnectionError) as e:
            last = RuntimeError(f"Gemini network error: {type(e).__name__}")
        if attempt < len(RETRY_WAITS):
            print(f"Gemini busy ({last}); retry in {RETRY_WAITS[attempt]}s")
            sleep(RETRY_WAITS[attempt])
    raise last


def generate_json(cfg, prompt: str) -> Any:
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"responseMimeType": "application/json", "temperature": 0.9},
    }
    try:
        _, data = _post(cfg, MODEL, payload)
    except RuntimeError as e:
        if any(f"HTTP {c}" in str(e) for c in (400, 401, 403)):
            raise  # bad key/request: another model won't help
        data = None
        for fb in FALLBACK_MODELS:
            if fb == MODEL:
                continue
            try:
                print(f"Primary model failed ({e}); trying {fb}")
                _, data = _post(cfg, fb, payload)
                break
            except RuntimeError:
                continue
        if data is None:
            raise e
    try:
        text = data["candidates"][0]["content"]["parts"][0]["text"]
    except (KeyError, IndexError, TypeError):
        raise ValueError(f"Gemini response has no text: {json.dumps(data)[:200]}") from None
    return parse_json_text(text)
