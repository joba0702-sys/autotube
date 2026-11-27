"""Producer agent: topic choice -> script (Gemini) -> voice (edge-tts) -> stock clips (Pexels) -> ffmpeg render."""
from __future__ import annotations

import json
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path

import requests

import gemini, telegram
import planner

OUT_DIR = Path(__file__).resolve().parent / "out"
PEXELS_URL = "https://api.pexels.com/videos/search"
PIXABAY_URL = "https://pixabay.com/api/videos/"
VOICE = "en-US-AndrewNeural"
MAX_DURATION = 59.0
MAX_WORDS = 140
DISCLAIMER = "For education only. Prices are approximate US figures and vary."
DEADLINE_HOUR_UTC = 9  # 12:00 MSK
FORCE_STYLE = "FontName=DejaVu Sans,FontSize=14,Bold=1,Alignment=2,MarginV=80,Outline=2"
VIDEO_FILTER = "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,setsar=1,fps=30"

SAMPLE_SCRIPT = {
    "title": "Why your credit score drops after paying off a loan",
    "description": "Paying off a loan can briefly lower your credit score. Here's the mechanism and why it's fine.",
    "hashtags": ["#shorts", "#creditscore", "#personalfinance", "#money"],
    "lines": [
        "You paid off your car loan, and your credit score went down.",
        "That's not a glitch.",
        "Part of your score rewards having different kinds of active credit.",
        "When your only installment loan closes, that mix gets thinner.",
        "The dip is usually small and fades within a few months.",
        "So never keep a loan open just to protect your score; interest costs more.",
        "Follow for one money myth busted every day.",
    ],
    "search_terms": ["car keys", "credit card", "person using phone"],
}


# ---------------------------------------------------------------- topic choice

def choose_topic(cfg, st: dict, now_utc: datetime, deadline_utc: datetime) -> dict | None:
    if st.get("chosen"):
        return st["chosen"]
    topics = st.get("topics") or []
    if not topics:
        # The 08:00 produce cron fires together with (or before a delayed) planner run: just wait.
        print("No topics in state yet (planner has not run); waiting.")
        return None
    chosen = None
    choice = telegram.get_choice(cfg, f"pick:{st.get('day', '')}:")
    if choice is not None:
        try:
            idx = int(choice)
            if 0 <= idx < len(topics):
                chosen = topics[idx]
        except ValueError:
            pass
    if chosen is None and now_utc >= deadline_utc:
        chosen = topics[0]
        st["auto_chosen"] = True
    if chosen is not None:
        st["chosen"] = chosen
    return chosen


# ---------------------------------------------------------------- script

def _script_prompt(cfg, topic: dict, feedback: str = "") -> str:
    return (
        f"Write a YouTube Shorts / Instagram Reels voiceover script for a US audience, niche \"{cfg.niche}\".\n"
        f"Topic: {topic.get('title', '')}\nHook idea: {topic.get('hook', '')}\nAngle: {topic.get('angle', '')}\n\n"
        "Requirements:\n"
        "- English, conversational, spoken by one narrator.\n"
        f"- 6 to 9 short sentences in \"lines\", TOTAL at most {MAX_WORDS} words (aim for 100-130).\n"
        "- Line 1 is the hook; the last line is a call to action (follow / comment).\n"
        "- Format: explain in plain words HOW the thing works (the key mechanism, step by step), then WHAT IT COSTS "
        "or the money behind it (price, running cost, who earns what). Use realistic US figures and say "
        "'about'/'roughly' for estimates; never invent exact statistics.\n"
        "- Include at least one genuinely surprising, specific fact. No hype, no financial advice.\n"
        "- Avoid generic filler and cliches.\n"
        "Return ONLY a JSON object with keys:\n"
        "\"title\" (<= 80 chars, curiosity-driven, no hashtags), \"description\" (2-3 sentences), "
        "\"hashtags\" (3-6 strings starting with #, include \"#shorts\"), \"lines\" (array of strings), "
        "\"search_terms\" (exactly 3 short concrete visual queries for stock video showing the thing itself, e.g. \"atm machine\", \"bank vault\", \"cash counting\")."
        + (f"\n\nYour previous answer was rejected: {feedback}. Fix it." if feedback else "")
    )


def _normalize_script(cfg, data) -> dict:
    if not isinstance(data, dict):
        raise ValueError("script must be a JSON object")
    lines = [str(x).strip() for x in data.get("lines") or [] if str(x).strip()]
    if not 6 <= len(lines) <= 9:
        raise ValueError(f"need 6-9 lines, got {len(lines)}")
    words = sum(len(x.split()) for x in lines)
    if words > MAX_WORDS:
        raise ValueError(f"script has {words} words, max {MAX_WORDS}")
    title = str(data.get("title") or "").strip()
    if not title:
        raise ValueError("missing title")
    if len(title) > 90:
        title = title[:89].rsplit(" ", 1)[0].rstrip(" ,.;:-") or title[:90]
    tags = []
    for h in data.get("hashtags") or []:
        h = "#" + re.sub(r"[^\w]", "", str(h)).lower()
        if len(h) > 1 and h not in tags:
            tags.append(h)
    if "#shorts" not in tags:
        tags.insert(0, "#shorts")
    terms = [str(t).strip() for t in data.get("search_terms") or [] if str(t).strip()][:3]
    if not terms:
        terms = ["money", "wallet cash", "city street"]
    desc = str(data.get("description") or "").strip()
    parts = [desc] if desc else []
    if cfg.affiliate_text:
        parts.append(cfg.affiliate_text.strip())
    parts.append(DISCLAIMER)
    return {"title": title, "description": "\n\n".join(parts), "hashtags": tags[:8],
            "lines": lines, "search_terms": terms}


def write_script(cfg, topic: dict, attempts: int = 3) -> dict:
    feedback = ""
    for i in range(attempts):
        try:
            return _normalize_script(cfg, gemini.generate_json(cfg, _script_prompt(cfg, topic, feedback)))
        except ValueError as e:
            feedback = str(e)
            if i == attempts - 1:
                raise ValueError(f"Could not get a valid script after {attempts} attempts: {e}") from None
    raise AssertionError("unreachable")


# ---------------------------------------------------------------- TTS + subtitles

_TS_RE = re.compile(r"(?:(\d+):)?(\d{1,2}):(\d{2})[.,](\d{1,3})")


def _fmt_ts(m: re.Match) -> str:
    h, mnt, s, ms = m.group(1) or "0", m.group(2), m.group(3), m.group(4)
    return f"{int(h):02d}:{int(mnt):02d}:{int(s):02d},{ms.ljust(3, '0')}"


def subs_to_srt(text: str) -> str:
    """Convert edge-tts subtitle output (WebVTT or SRT, '.' or ',' millis) to clean SRT."""
    text = text.replace("\r\n", "\n").replace("﻿", "")
    cues, num = [], 0
    for block in re.split(r"\n\s*\n", text.strip()):
        rows = [r for r in block.split("\n") if r.strip()]
        ti = next((i for i, r in enumerate(rows) if "-->" in r), None)
        if ti is None:
            continue  # WEBVTT header, NOTE, etc.
        start, _, end = rows[ti].partition("-->")
        ms, me = _TS_RE.search(start), _TS_RE.search(end)
        body = [r.strip() for r in rows[ti + 1:]]
        if not (ms and me and body):
            continue
        num += 1
        cues.append(f"{num}\n{_fmt_ts(ms)} --> {_fmt_ts(me)}\n" + "\n".join(body))
    return "\n\n".join(cues) + "\n"


def tts(lines: list[str], out_dir: Path) -> tuple[Path, Path]:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    txt, mp3 = out_dir / "script.txt", out_dir / "voice.mp3"
    raw_subs, srt = out_dir / "voice.vtt", out_dir / "voice.srt"
    txt.write_text("\n".join(lines), encoding="utf-8")
    subprocess.run(["edge-tts", "--voice", VOICE, "--rate", "+8%", "--file", str(txt),
                    "--write-media", str(mp3), "--write-subtitles", str(raw_subs)],
                   check=True, capture_output=True, text=True, timeout=180)
    srt.write_text(subs_to_srt(raw_subs.read_text(encoding="utf-8")), encoding="utf-8")
    return mp3, srt


# ---------------------------------------------------------------- Pexels

def _pick_file(files: list[dict]) -> dict | None:
    files = [f for f in files or [] if f.get("link")]
    if not files:
        return None
    tall = [f for f in files if (f.get("height") or 0) >= 1280]
    if tall:
        return min(tall, key=lambda f: abs((f.get("height") or 0) - 1920))
    return max(files, key=lambda f: (f.get("height") or 0) * (f.get("width") or 0))


def _search_pexels(cfg, query: str) -> list[tuple[int, str]]:
    r = requests.get(PEXELS_URL, params={"query": query, "orientation": "portrait", "per_page": 5},
                     headers={"Authorization": cfg.pexels_key}, timeout=30)
    r.raise_for_status()
    out = []
    for v in r.json().get("videos") or []:
        f = _pick_file(v.get("video_files"))
        if f:
            out.append((v.get("id"), f["link"]))
    return out


def _search_pixabay(cfg, query: str) -> list[tuple[int, str]]:
    r = requests.get(PIXABAY_URL, params={"key": cfg.pixabay_key, "q": query[:100], "per_page": 5,
                                          "safesearch": "true"}, timeout=30)
    if r.status_code >= 400:
        raise RuntimeError(f"Pixabay HTTP {r.status_code}")  # no URL: it contains the key
    out = []
    for hit in r.json().get("hits") or []:
        vids = hit.get("videos") or {}
        for size in ("medium", "large", "small"):
            url = (vids.get(size) or {}).get("url")
            if url:
                out.append((hit.get("id"), url))
                break
    return out


def _search(cfg, query: str) -> list[tuple[int, str]]:
    if cfg.pexels_key:
        return _search_pexels(cfg, query)
    if cfg.pixabay_key:
        return _search_pixabay(cfg, query)
    return []


GRADIENTS = [("0x0f2027", "0x2c5364"), ("0x1d4350", "0xa43931"), ("0x134e5e", "0x71b280"),
             ("0x232526", "0x414345"), ("0x42275a", "0x734b6d"), ("0x0b486b", "0xf56217")]


def generate_backgrounds(n: int, out_dir: Path, seconds: int = 8) -> list[Path]:
    """No stock-video key: render slowly moving colour gradients as backgrounds."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = []
    for i in range(n):
        c0, c1 = GRADIENTS[i % len(GRADIENTS)]
        dest = out_dir / f"bg{i}.mp4"
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i",
                        f"gradients=s=1080x1920:c0={c0}:c1={c1}:speed=0.015:d={seconds}:r=30",
                        "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p", str(dest)],
                       check=True, capture_output=True)
        paths.append(dest)
    return paths


def _download(url: str, dest: Path) -> Path:
    with requests.get(url, stream=True, timeout=120) as r:
        r.raise_for_status()
        with open(dest, "wb") as fh:
            for chunk in r.iter_content(chunk_size=1 << 20):
                if chunk:
                    fh.write(chunk)
    return dest


def fetch_clips(cfg, terms: list[str], n: int, out_dir: Path) -> list[Path]:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    def collect(queries):
        per_term = [_search(cfg, q) for q in queries]
        picked, seen = [], set()
        # interleave so every search term contributes before repeating one
        for rank in range(max((len(p) for p in per_term), default=0)):
            for results in per_term:
                if rank < len(results) and results[rank][0] not in seen and len(picked) < n:
                    seen.add(results[rank][0])
                    picked.append(results[rank][1])
        return picked

    if not (cfg.pexels_key or cfg.pixabay_key):
        return generate_backgrounds(n, out_dir)
    links = collect(list(terms))
    if not links:
        links = collect(["money"])
    if not links:
        print("No stock videos found; using generated backgrounds.")
        return generate_backgrounds(n, out_dir)
    return [_download(url, out_dir / f"clip{i}.mp4") for i, url in enumerate(links)]


# ---------------------------------------------------------------- render

def _probe_duration(path: Path) -> float:
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                        "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
                       check=True, capture_output=True, text=True)
    return float(r.stdout.strip())


def _escape_filter_path(p: Path) -> str:
    """Escape a path for use as an unquoted filter option value inside a filtergraph (two levels)."""
    s = str(Path(p).resolve())
    lvl1 = s.replace("\\", "\\\\").replace("'", "\\'").replace(":", "\\:")
    out = lvl1.replace("\\", "\\\\").replace("'", "\\'")
    for ch in "[],;":
        out = out.replace(ch, "\\" + ch)
    return out


def build_render_cmd(clips: list[Path], audio: Path, srt: Path, out: Path, duration: float,
                     clip_durations: list[float]) -> list[str]:
    # Build a sequence of clip segments (looping the clip list) that covers the audio duration.
    seq: list[int] = []
    total, i = 0.0, 0
    while total < duration + 0.5 and len(seq) < 60:
        idx = i % len(clips)
        seq.append(idx)
        total += max(clip_durations[idx], 0.5)
        i += 1
    cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error"]
    for idx in seq:
        cmd += ["-i", str(clips[idx])]
    cmd += ["-i", str(audio)]
    parts = [f"[{k}:v]{VIDEO_FILTER}[v{k}]" for k in range(len(seq))]
    concat_in = "".join(f"[v{k}]" for k in range(len(seq)))
    parts.append(f"{concat_in}concat=n={len(seq)}:v=1:a=0[vcat]")
    parts.append(f"[vcat]subtitles=filename={_escape_filter_path(srt)}:force_style='{FORCE_STYLE}'[vout]")
    cmd += ["-filter_complex", ";".join(parts),
            "-map", "[vout]", "-map", f"{len(seq)}:a:0",
            "-t", f"{duration:.3f}",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", str(out)]
    return cmd


def render(clips: list[Path], audio: Path, srt: Path, out: Path) -> Path:
    if not clips:
        raise ValueError("render needs at least one clip")
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    duration = min(_probe_duration(audio), MAX_DURATION)
    durations = [_probe_duration(c) for c in clips]
    cmd = build_render_cmd([Path(c) for c in clips], Path(audio), Path(srt), out, duration, durations)
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"ffmpeg failed ({r.returncode}): {r.stderr[-1500:]}")
    return out


# ---------------------------------------------------------------- run

def deadline_for(now_utc: datetime) -> datetime:
    return now_utc.astimezone(timezone.utc).replace(hour=DEADLINE_HOUR_UTC, minute=0, second=0, microsecond=0)


def _publish_pending(st: dict) -> bool:
    published = st.get("published") or {}
    for p in ("youtube", "instagram"):
        prev = published.get(p)
        if not (isinstance(prev, dict) and (prev.get("id") or prev.get("skipped"))):
            return True
    return False


def run(cfg, st: dict, dry_run: bool = False, now_utc: datetime | None = None) -> dict | None:
    if st.get("video"):
        path = st["video"].get("path")
        if dry_run or not _publish_pending(st) or (path and Path(path).exists()):
            print("Video already produced:", path)
            return st["video"]
        # out/ is not persisted between GitHub Actions runs: re-render (script is cached in state)
        # so the publisher can retry the platforms that failed last time.
        print("Video file missing on this runner; re-rendering for publish retry:", path)
        del st["video"]
    now_utc = now_utc or datetime.now(timezone.utc)
    deadline = deadline_for(now_utc)

    if dry_run:
        work = json.loads(json.dumps(st))  # don't mutate real state in dry-run
        if not work.get("topics"):
            work["topics"] = [dict(t) for t in planner.SAMPLE_TOPICS]
        topic = (choose_topic(cfg, work, now_utc, deadline) if cfg.telegram_token
                 else work.get("chosen") or work["topics"][0])
        if topic is None:
            print("[dry-run] no choice yet and before deadline -> would wait")
            return None
        script = write_script(cfg, topic) if cfg.gemini_key else dict(SAMPLE_SCRIPT)
        print("[dry-run] topic:", topic["title"])
        print("[dry-run] script:", json.dumps(script, ensure_ascii=False, indent=2))
        print("[dry-run] would run edge-tts, Pexels download, ffmpeg render")
        return {"dry_run": True, "topic": topic, **script}

    topic = choose_topic(cfg, st, now_utc, deadline)
    if topic is None:
        print("No topic chosen yet; waiting until", deadline.isoformat())
        return None
    script = st.get("script") or write_script(cfg, topic)
    st["script"] = script  # cache so a later failure doesn't spend another Gemini call
    work_dir = OUT_DIR / st.get("day", now_utc.strftime("%Y-%m-%d"))
    audio, srt = tts(script["lines"], work_dir)
    clips = fetch_clips(cfg, script["search_terms"], 4, work_dir)
    path = render(clips, audio, srt, work_dir / "short.mp4")
    st["video"] = {"path": str(path), "title": script["title"], "description": script["description"],
                   "hashtags": script["hashtags"], "script": script["lines"]}
    return st["video"]
