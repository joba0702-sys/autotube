"""CLI: python main.py {analyze,plan,short,long,report} [--dry-run]"""
from __future__ import annotations

import argparse
import sys
import traceback

import config, state, telegram

STEPS = {
    "analyze": [],
    "plan": ["TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID", "GEMINI_API_KEY"],
    "short": ["TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID", "GEMINI_API_KEY"],
    "produce": ["TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID", "GEMINI_API_KEY"],  # old name for "short"
    "long": ["TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID", "GEMINI_API_KEY"],
    "report": ["TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID"],
}


def _slot_done(slot: dict) -> bool:
    import producer
    return bool(slot.get("published")) and not producer._publish_pending(slot)


def _ensure_plan(cfg, st: dict, dry_run: bool) -> dict:
    import planner
    if not st.get("slots"):
        print("No plan for today yet; planning now.")
        planner.plan_day(cfg, st, dry_run=dry_run)
    return st["slots"]


def _apply_swaps(cfg, st: dict) -> None:
    """Replace topics the owner tapped 🔄 for, as long as that slot hasn't started production."""
    import planner
    try:
        names = telegram.get_choices(cfg, f"swap:{st.get('day', '')}:")
    except Exception as e:
        print("Could not read Telegram swaps:", e)
        return
    for name in dict.fromkeys(names):
        slot = st["slots"].get(name)
        if not slot or slot.get("swapped") or any(slot.get(k) for k in ("script", "video", "published")):
            continue
        slot["chosen"] = planner.replace_topic(cfg, st, name)
        slot["swapped"] = True
        try:
            telegram.send(cfg, f"🔄 {planner.SLOT_LABELS[name]}: yangi mavzu — {slot['chosen']['title']}")
        except Exception:
            pass


def _run_slot(cfg, st: dict, name: str, dry_run: bool) -> None:
    import longform, planner, producer, publisher
    slot = st["slots"][name]
    is_long = name == planner.LONG_SLOT
    video = (longform if is_long else producer).run(cfg, slot, dry_run=dry_run)
    if video is None or dry_run:
        return
    state.save(st)  # keep progress even if publishing fails
    if not is_long and not slot.get("preview_sent"):
        try:
            telegram.send_video(cfg, video["path"], f"🎬 {planner.SLOT_LABELS[name]}: {video.get('title', '')}")
            if not cfg.ig_token:  # Instagram not connected: hand the owner a ready-to-paste caption
                caption = "\n\n".join(x for x in (video.get("title", ""), video.get("description", ""),
                                                   " ".join(video.get("hashtags") or [])) if x)
                telegram.send(cfg, "📸 Instagram Reels uchun matn (nusxalab qo'ying):")
                telegram.send(cfg, caption[:2200])
            slot["preview_sent"] = True
            state.save(st)
        except Exception as e:
            print("Telegram preview failed:", e)
    publisher.run(cfg, slot)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="autotube")
    p.add_argument("step", choices=list(STEPS))
    p.add_argument("--dry-run", action="store_true")
    args = p.parse_args(argv)

    cfg = config.load([] if args.dry_run else STEPS[args.step])
    st = state.load()
    try:
        if args.step == "analyze":
            import analyst
            analyst.run(cfg, st, dry_run=args.dry_run)
        elif args.step == "plan":
            import planner
            if st.get("slots") and not args.dry_run:
                print("Today's plan already sent; skipping.")
            else:
                planner.plan_day(cfg, st, dry_run=args.dry_run)
        elif args.step in ("short", "produce"):
            import planner
            _ensure_plan(cfg, st, args.dry_run)
            if not args.dry_run and cfg.telegram_token:
                _apply_swaps(cfg, st)
            pending = [n for n in planner.SHORT_SLOTS if not _slot_done(st["slots"][n])]
            if not pending:
                print("All 4 Shorts for today are done.")
            else:
                print("Producing", pending[0])
                _run_slot(cfg, st, pending[0], args.dry_run)
        elif args.step == "long":
            import planner
            _ensure_plan(cfg, st, args.dry_run)
            if not args.dry_run and cfg.telegram_token:
                _apply_swaps(cfg, st)
            if _slot_done(st["slots"][planner.LONG_SLOT]):
                print("Long video for today is done.")
            else:
                _run_slot(cfg, st, planner.LONG_SLOT, args.dry_run)
        elif args.step == "report":
            import reporter
            reporter.run(cfg, st, dry_run=args.dry_run)
    except Exception as e:  # report failure to the owner, keep state
        traceback.print_exc()
        msg = config.redact(cfg, e)
        st.setdefault("errors", []).append(f"{args.step}: {msg}")
        if not args.dry_run and cfg.telegram_token:
            try:
                telegram.send(cfg, f"⚠️ AutoTube xato ({args.step}): {msg}")
            except Exception:
                pass
        if not args.dry_run:
            state.save(st)
        return 1
    if not args.dry_run:
        state.save(st)
    return 0


if __name__ == "__main__":
    sys.exit(main())
