"""Planner agent: asks Gemini for 3 Shorts ideas and sends them to Telegram as buttons."""
from __future__ import annotations

import json

import gemini, telegram

SAMPLE_TOPICS = [
    {"title": "The 50/30/20 rule breaks in high-rent cities",
     "hook": "If rent eats 45% of your paycheck, the classic budget rule is lying to you.",
     "angle": "Show a realistic 60/20/20 split for renters and where to cut instead."},
    {"title": "Why your credit score drops after paying off a loan",
     "hook": "You paid off your car loan and your credit score went DOWN. Here's why.",
     "angle": "Explain credit mix and account age with a concrete example."},
    {"title": "The $5 bank fee that costs you $300 a year",
     "hook": "That tiny monthly maintenance fee adds up faster than you think.",
     "angle": "Compare fees vs. free online banks and how to ask for a waiver."},
]


def _recent_videos(stats: dict | None) -> list[dict]:
    """Extract [{"title","views"}] from whatever analyst stored; tolerant of missing/errored data."""
    out: list[dict] = []
    if not isinstance(stats, dict):
        return out
    for platform in ("youtube", "instagram"):
        p = stats.get(platform)
        if not isinstance(p, dict):
            continue
        for v in p.get("videos") or p.get("media") or []:
            if not isinstance(v, dict):
                continue
            title = v.get("title") or v.get("caption") or ""
            views = v.get("views", v.get("view_count", v.get("like_count")))
            if title:
                out.append({"platform": platform, "title": str(title)[:120], "views": views})
    return out[:20]


def build_prompt(cfg, st: dict) -> str:
    recent = _recent_videos(st.get("stats"))
    history = json.dumps(recent, ensure_ascii=False) if recent else "none yet (new channel)"
    return (
        f"You are a content strategist for a YouTube Shorts / Instagram Reels channel in the niche "
        f"\"{cfg.niche}\" for a US audience.\n"
        f"Recent uploads with performance (title, views/likes): {history}\n\n"
        "Propose exactly 3 NEW Shorts ideas. Rules:\n"
        "- Do not repeat or closely paraphrase any recent title; lean into the themes/formats that performed best.\n"
        "- Each topic must be specific and original (a concrete situation, number, rule, or misconception), "
        "not a generic templated listicle like '5 money tips'.\n"
        "- Factually accurate for the US (2025-2026 rules); no financial guarantees, no 'get rich quick', "
        "no specific stock/crypto picks.\n"
        "- The three ideas must differ from each other in subject and angle.\n"
        "Return ONLY a JSON array of 3 objects with keys: "
        "\"title\" (<= 70 chars), \"hook\" (first spoken sentence, <= 20 words), \"angle\" (1-2 sentences: "
        "the unique insight the video delivers)."
    )


def _validate(topics) -> list[dict]:
    if isinstance(topics, dict):  # sometimes wrapped: {"ideas": [...]}
        topics = next((v for v in topics.values() if isinstance(v, list)), topics)
    if not isinstance(topics, list):
        raise ValueError(f"Expected a JSON list of topics, got {type(topics).__name__}")
    clean = []
    for t in topics:
        if isinstance(t, dict) and str(t.get("title", "")).strip():
            clean.append({k: str(t.get(k, "")).strip() for k in ("title", "hook", "angle")})
    if len(clean) < 3:
        raise ValueError(f"Expected 3 topics, got {len(clean)}")
    return clean[:3]


def message_text(topics: list[dict]) -> str:
    lines = ["🎬 Bugungi video uchun 3 ta mavzu taklifi. Bittasini tanlang:", ""]
    for i, t in enumerate(topics):
        lines.append(f"{i + 1}. {t['title']}")
        if t.get("hook"):
            lines.append(f"   Hook: {t['hook']}")
        if t.get("angle"):
            lines.append(f"   G'oya: {t['angle']}")
        lines.append("")
    lines.append("Agar 1 soat ichida tanlanmasa, 1-mavzu avtomatik tanlanadi.")
    return "\n".join(lines)


def run(cfg, st: dict, dry_run: bool = False) -> list[dict]:
    if dry_run and not cfg.gemini_key:
        topics = [dict(t) for t in SAMPLE_TOPICS]
    else:
        topics = _validate(gemini.generate_json(cfg, build_prompt(cfg, st)))
    st["topics"] = topics
    text = message_text(topics)
    day = st.get("day", "")
    buttons = [(f"{i + 1}. {t['title']}", f"pick:{day}:{i}") for i, t in enumerate(topics)]
    if dry_run:
        print("[dry-run] would send Telegram message:\n" + text)
        print("[dry-run] buttons:", buttons)
    else:
        st["plan_message_id"] = telegram.send(cfg, text, buttons)
    return topics
