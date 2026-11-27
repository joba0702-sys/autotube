"""Reporter agent: daily Uzbek-language summary sent to Telegram."""
from __future__ import annotations

import telegram


def _n(v) -> str:
    try:
        return f"{int(v):,}".replace(",", " ")
    except (TypeError, ValueError):
        return "—"


def _platform_line(name: str, data, fmt) -> str:
    if not isinstance(data, dict) or not data:
        return f"{name}: ma'lumot yo'q"
    if data.get("error"):
        return f"{name}: ❌ Xato — {data['error']}"
    if data.get("skipped"):
        return f"{name}: o'tkazib yuborildi ({data['skipped']})"
    return f"{name}: {fmt(data)}"


def build(st: dict) -> str:
    st = st if isinstance(st, dict) else {}
    stats = st.get("stats") or {}
    published = st.get("published") or {}
    video = st.get("video") or {}
    lines = [f"📊 Kunlik hisobot — {st.get('day', '')}".rstrip(" —"), ""]

    lines.append(_platform_line("▶️ YouTube", stats.get("youtube"), lambda d: (
        f"{_n(d.get('subscribers'))} obunachi, {_n(d.get('views'))} ko'rish, {_n(d.get('video_count'))} video")))
    lines.append(_platform_line("📸 Instagram", stats.get("instagram"), lambda d: (
        f"{_n(d.get('followers'))} obunachi, {_n(d.get('media_count'))} post")))
    lines.append("")

    slots = st.get("slots") or {}
    if slots:
        from planner import LONG_SLOT, SHORT_SLOTS, SLOT_LABELS
        lines.append("🗓 Bugungi videolar:")
        for name in SHORT_SLOTS + [LONG_SLOT]:
            slot = slots.get(name) or {}
            title = (slot.get("video") or {}).get("title") or (slot.get("chosen") or {}).get("title") or "—"
            pub = slot.get("published") or {}
            yt, ig = pub.get("youtube") or {}, pub.get("instagram") or {}
            if yt.get("id"):
                mark = f"✅ {yt.get('url') or 'https://youtu.be/' + yt['id']}"
            elif yt.get("error"):
                mark = f"❌ Xato — {yt['error']}"
            elif slot.get("video"):
                mark = "⏳ tayyor, joylanmagan"
            else:
                mark = "⏳ navbatda"
            lines.append(f"{'📺' if name == LONG_SLOT else '📱'} {SLOT_LABELS[name]}: {title}")
            lines.append(f"   YouTube: {mark}")
            if ig.get("id"):
                lines.append("   Instagram: joylandi ✅")
            elif ig.get("error"):
                lines.append(f"   Instagram: ❌ Xato — {ig['error']}")
    else:
        title = video.get("title")
        lines.append(f"🎯 Bugungi mavzu: {title}" if title else "🎯 Bugungi mavzu: tanlanmagan")
        if published:
            lines.append("🚀 Bugun joylangan video:")
            yt, ig = published.get("youtube") or {}, published.get("instagram") or {}
            if yt.get("id"):
                lines.append(f"  YouTube: https://youtube.com/shorts/{yt['id']}")
            elif yt.get("error"):
                lines.append(f"  YouTube: ❌ Xato — {yt['error']}")
            if ig.get("id"):
                lines.append("  Instagram: joylandi ✅")
            elif ig.get("error"):
                lines.append(f"  Instagram: ❌ Xato — {ig['error']}")
        else:
            lines.append("🚀 Bugun video joylanmadi")

    best = stats.get("best")
    if isinstance(best, dict) and best.get("title"):
        lines += ["", f"🏆 Eng yaxshi video: {best['title']} — {_n(best.get('views'))} ko'rish"]
        if best.get("id"):
            lines.append(f"  https://youtube.com/shorts/{best['id']}")
    errors = st.get("errors") or []
    if errors:
        lines += ["", "⚠️ Bugungi xatolar:"] + [f"  ❌ Xato — {e}" for e in errors[-5:]]
    return "\n".join(lines)


def run(cfg, st: dict, dry_run: bool = False) -> str:
    text = build(st)
    if dry_run:
        print(text)
    else:
        telegram.send(cfg, text)
    return text
