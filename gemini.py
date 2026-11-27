"""Minimal Gemini REST client returning parsed JSON."""
from __future__ import annotations

import os
import json
import re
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


def generate_json(cfg, prompt: str) -> Any:
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"responseMimeType": "application/json", "temperature": 0.9},
    }
    r = requests.post(URL.format(model=MODEL), headers={"x-goog-api-key": cfg.gemini_key}, json=payload, timeout=TIMEOUT)
    try:
        data = r.json()
    except ValueError:
        raise RuntimeError(f"Gemini HTTP {r.status_code}: {r.text[:200]!r}") from None
    if r.status_code != 200 or "error" in data:
        msg = data.get("error", {}).get("message") if isinstance(data.get("error"), dict) else data
        raise RuntimeError(f"Gemini HTTP {r.status_code}: {str(msg)[:200]}")
    try:
        text = data["candidates"][0]["content"]["parts"][0]["text"]
    except (KeyError, IndexError, TypeError):
        raise ValueError(f"Gemini response has no text: {json.dumps(data)[:200]}") from None
    return parse_json_text(text)
