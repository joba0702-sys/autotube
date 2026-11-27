"""CLI: python -m autotube {analyze,plan,produce,report} [--dry-run]"""
from __future__ import annotations

import argparse
import sys
import traceback

from autotube import config, state, telegram

STEPS = {
    "analyze": [],
    "plan": ["TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID", "GEMINI_API_KEY"],
    "produce": ["TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID", "GEMINI_API_KEY", "PEXELS_API_KEY"],
    "report": ["TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID"],
}


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="autotube")
    p.add_argument("step", choices=list(STEPS))
    p.add_argument("--dry-run", action="store_true")
    args = p.parse_args(argv)

    cfg = config.load([] if args.dry_run else STEPS[args.step])
    st = state.load()
    try:
        if args.step == "analyze":
            from autotube.agents import analyst
            analyst.run(cfg, st, dry_run=args.dry_run)
        elif args.step == "plan":
            from autotube.agents import planner
            if st.get("topics") and not args.dry_run:
                print("Topics already sent today; skipping.")
            else:
                planner.run(cfg, st, dry_run=args.dry_run)
        elif args.step == "produce":
            from autotube.agents import producer, publisher
            video = producer.run(cfg, st, dry_run=args.dry_run)
            if video is None:
                print("Waiting for topic choice in Telegram.")
            else:
                state.save(st)  # keep progress even if publishing fails
                publisher.run(cfg, st, dry_run=args.dry_run)
        elif args.step == "report":
            from autotube.agents import reporter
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
        state.save(st)
        return 1
    state.save(st)
    return 0


if __name__ == "__main__":
    sys.exit(main())
