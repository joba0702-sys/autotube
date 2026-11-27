"""Per-day JSON state stored in state/YYYY-MM-DD.json (Moscow date)."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

STATE_DIR = Path(__file__).resolve().parent / "state"
MSK = timezone(timedelta(hours=3))


def today() -> str:
    return datetime.now(MSK).strftime("%Y-%m-%d")


def _path(day: str | None) -> Path:
    return STATE_DIR / f"{day or today()}.json"


def load(day: str | None = None) -> dict:
    p = _path(day)
    if p.exists():
        return json.loads(p.read_text(encoding="utf-8"))
    return {"day": day or today()}


def save(st: dict, day: str | None = None) -> Path:
    p = _path(day or st.get("day"))
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(st, ensure_ascii=False, indent=2), encoding="utf-8")
    return p
