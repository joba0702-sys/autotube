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


# ---------------------------------------------------------------- daily plan (4 Shorts + 1 long video)

SHORT_SLOTS = ["s1", "s2", "s3", "s4"]
LONG_SLOT = "long"
SLOT_LABELS = {"s1": "Short 1 (14:00)", "s2": "Short 2 (17:00)", "s3": "Short 3 (20:00)",
               "s4": "Short 4 (23:00)", "long": "Uzun video (18:00)"}

SAMPLE_DAY = {
    "shorts": [
        {"title": "How an ATM knows your PIN (and what one costs)", "hook": "Your ATM never actually stores your PIN.",
         "angle": "PIN check via encrypted network; an ATM costs about $2,000-$8,000 and earns on fees."},
        {"title": "How a digital thermometer reads your temperature", "hook": "There's a tiny resistor doing all the work.",
         "angle": "Thermistor resistance changes with heat; costs cents to make, sells for ~$10."},
        {"title": "How a $100 bill is printed", "hook": "Each $100 bill costs about 9 cents to make.",
         "angle": "Cotton-linen paper, intaglio printing, security thread; cost vs face value."},
        {"title": "How a gas pump knows when to stop", "hook": "No electronics stop your tank from overflowing.",
         "angle": "Venturi vacuum shut-off; station margins are only cents per gallon."},
    ],
    "long": {"title": "How Gold Is Mined: From Rock to a $70,000 Bar",
             "hook": "Tons of rock for one wedding ring.",
             "angle": "Exploration, open-pit vs underground, cyanide leaching, refining, costs per ounce, who profits."},
}


def build_day_prompt(cfg, st: dict) -> str:
    recent = _recent_videos(st.get("stats"))
    history = json.dumps(recent, ensure_ascii=False) if recent else "none yet (new channel)"
    return (
        f"You are the content strategist of the YouTube channel \"Smart Money Minute\" (also on Instagram Reels). "
        f"Niche: {cfg.niche}. Audience: USA, English. Format: explain HOW an everyday thing, machine, service or "
        "industry works, and WHAT IT COSTS / the money behind it (price, running cost, who earns what).\n"
        f"Recent uploads with performance: {history}\n\n"
        "Plan today's content:\n"
        "- 4 different Shorts (60 s each): each a concrete everyday object/service/process "
        "(e.g. ATM, contactless card payment, thermometer, vending machine, toll road, gas pump, printing money).\n"
        "- 1 long video (15-25 min) that goes deep on one bigger process or industry "
        "(e.g. how gold is mined, how a credit card payment travels, how a car factory works).\n"
        "Winning formula on this channel (use it for every Short): an everyday machine or service people use without "
        "thinking + the hidden money behind it + one exact surprising number in the title "
        "(e.g. 'How Coinstar Actually Sorts Coins (And Takes 12%)'). Lean further into whatever the performance data "
        "above shows is getting the most views.\n"
        "Rules: no repeats of recent titles; topics must differ from each other; specific and surprising, not generic; "
        "factually accurate; prices as approximate US figures; no financial advice.\n"
        "Return ONLY JSON: {\"shorts\": [4 x {\"title\" (<=70 chars), \"hook\" (<=20 words), \"angle\" (1-2 sentences)}], "
        "\"long\": {\"title\" (<=90 chars), \"hook\", \"angle\" (2-3 sentences: what chapters will cover)}}"
    )


def _clean_topic(t) -> dict:
    if not isinstance(t, dict) or not str(t.get("title", "")).strip():
        raise ValueError("bad topic")
    return {k: str(t.get(k, "")).strip() for k in ("title", "hook", "angle")}


def _validate_day(data) -> dict:
    if not isinstance(data, dict):
        raise ValueError("day plan must be a JSON object")
    shorts = [_clean_topic(t) for t in (data.get("shorts") or [])][:4]
    if len(shorts) < 4:
        raise ValueError(f"need 4 shorts, got {len(shorts)}")
    return {"shorts": shorts, "long": _clean_topic(data.get("long"))}


def day_message(slots: dict) -> str:
    lines = ["🗓 Bugungi reja (Moskva vaqti):", ""]
    for name in SHORT_SLOTS + [LONG_SLOT]:
        t = (slots.get(name) or {}).get("chosen") or {}
        lines.append(f"{'📺' if name == LONG_SLOT else '📱'} {SLOT_LABELS[name]}: {t.get('title', '—')}")
    lines += ["", "Mavzu yoqmasa, 🔄 tugmasini bosing: robot uni o'z vaqtidan oldin boshqasiga almashtiradi.",
              "Hech narsa bosmasangiz, reja o'zi bajariladi."]
    return "\n".join(lines)


def plan_day(cfg, st: dict, dry_run: bool = False) -> dict:
    if dry_run and not cfg.gemini_key:
        day = json.loads(json.dumps(SAMPLE_DAY))
    else:
        day = None
        for attempt in range(2):
            try:
                day = _validate_day(gemini.generate_json(cfg, build_day_prompt(cfg, st)))
                break
            except ValueError:
                if attempt == 1:
                    raise
    d = st.get("day", "")
    slots = {name: {"chosen": t, "day": f"{d}-{name}"} for name, t in zip(SHORT_SLOTS, day["shorts"])}
    slots[LONG_SLOT] = {"chosen": day["long"], "day": f"{d}-{LONG_SLOT}"}
    st["slots"] = slots
    text = day_message(slots)
    buttons = [(f"🔄 {SLOT_LABELS[n].split(' (')[0]}", f"swap:{d}:{n}") for n in SHORT_SLOTS + [LONG_SLOT]]
    if dry_run:
        print("[dry-run] would send:\n" + text)
        print("[dry-run] buttons:", buttons)
    else:
        st["plan_message_id"] = telegram.send(cfg, text, buttons)
    return slots


def replace_topic(cfg, st: dict, name: str) -> dict:
    """Ask Gemini for one fresh topic for slot `name`, different from all of today's topics."""
    taken = [((s or {}).get("chosen") or {}).get("title", "") for s in (st.get("slots") or {}).values()]
    kind = "a 15-25 minute deep-dive long video" if name == LONG_SLOT else "a 60-second Short"
    prompt = (build_day_prompt(cfg, st) + f"\n\nIGNORE the format above. Give ONE new topic for {kind}. "
              f"It must differ from: {json.dumps(taken)}. Return ONLY JSON {{\"title\",\"hook\",\"angle\"}}.")
    return _clean_topic(gemini.generate_json(cfg, prompt))
