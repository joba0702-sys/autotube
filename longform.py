"""Long-form agent: 15-25 min landscape (1920x1080) explainer for "Smart Money Minute".

Topic -> outline + per-chapter narration (Gemini) -> per-chapter voice (edge-tts) -> landscape stock
clips per chapter (Pexels / Pixabay / generated gradients) -> one ffmpeg render per chapter ->
concat demuxer (-c copy) -> long.mp4 + Pillow thumbnail + YouTube chapter timestamps.
"""
from __future__ import annotations

import json
import re
import subprocess
import zlib
from pathlib import Path

import requests

import gemini
import producer

CHANNEL = "Smart Money Minute"
LONG_NICHE = "how everyday things work AND what they cost / the money behind them"
WPM = 150
MIN_CHAPTERS, MAX_CHAPTERS = 8, 12
CHAPTER_WORDS = (260, 380)
TOTAL_TARGET = (2400, 3600)
EXPAND_BELOW = 2200
MIN_CHAPTER_WORDS, MAX_CHAPTER_WORDS = 150, 520  # hard validation bounds (target is CHAPTER_WORDS)
CLIPS_PER_CHAPTER = 6
CLIP_MAX_SECONDS = 6.0
HEADING_SECONDS = 4
W, H = 1920, 1080
LANDSCAPE_FILTER = f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},setsar=1,fps=30"
DRAWTEXT_FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
THUMB_FONTS = ["/usr/share/fonts/opentype/inter/InterDisplay-Black.otf", DRAWTEXT_FONT]
THUMB_SIZE = (1280, 720)
ACCENT = (46, 229, 157)
GOLD = (255, 196, 61)
WHITE = (255, 255, 255)
DESC_FOOTER = "This video is for educational purposes only. Prices are approximate and vary."

ACCURACY_RULES = (
    "- Factual accuracy is mandatory. Use only well-established, verifiable facts about how things work.\n"
    "- Prices, costs, fees and earnings must be given as approximate figures or ranges, clearly labeled as "
    "rough US averages that vary by region, year, model and provider (say so out loud, e.g. \"roughly\", "
    "\"typically\", \"on average in the US\").\n"
    "- Never invent statistics, studies, surveys, quotes, people or company figures and present them as exact. "
    "If you are not sure about a number, stay general instead of guessing.\n"
    "- No financial, investment, legal or tax advice; no stock/crypto picks; no guarantees. Educational tone.\n"
)

SAMPLE_LONG_SCRIPT = {
    "title": "How an ATM actually works — and how much one costs and earns",
    "description": ("Every ATM withdrawal sets off a chain of messages between machines, networks and banks "
                    "in a few seconds.\n\nWe follow your card from the slot to the bank and back, then open "
                    "the books: what an ATM costs, who refills it, and how the fees are split."),
    "tags": ["atm", "how it works", "banking", "cash", "atm fees", "money", "personal finance", "explainer"],
    "thumbnail_text": "WHO PROFITS FROM ATMS?",
    "chapters": [
        {"heading": heading, "narration": narration, "search_terms": terms}
        for heading, narration, terms in [
            ("The machine on every corner",
             "You tap in four digits and cash slides out in seconds. Behind that moment is a surprisingly "
             "busy business. Let's open it up.", ["atm machine", "cash withdrawal", "city street"]),
            ("Inside the box",
             "An ATM is basically a hardened computer bolted to a safe, with a card reader, a keypad and a "
             "cash dispenser.", ["atm closeup", "metal safe", "computer circuit"]),
            ("From card to bank",
             "Your request travels through a processor and a card network to your bank, which approves or "
             "declines it.", ["credit card", "server room", "network cables"]),
            ("Counting the cash",
             "Cassettes hold stacks of bills, and sensors check each note before it leaves the machine.",
             ["cash counting", "dollar bills", "bank vault"]),
            ("What an ATM costs",
             "A basic machine can cost a few thousand dollars, roughly speaking, and prices vary widely by "
             "model.", ["store owner", "receipt", "calculator"]),
            ("Who refills it",
             "Someone has to load the cash, often the store owner or an armored-car service.",
             ["armored truck", "security guard", "money bag"]),
            ("Where the fees go",
             "Surcharges are typically split between the machine owner and the operator, and they vary.",
             ["paying fee", "coins", "shop counter"]),
            ("Recap",
             "So that's the ATM: a computer, a safe and a small business. Subscribe to Smart Money Minute "
             "for more on how things work and what they cost.", ["person walking", "city night", "smartphone"]),
        ]
    ],
}


# ---------------------------------------------------------------- helpers

def _words(text: str) -> int:
    return len(str(text).split())


def _clean_text(s) -> str:
    """Single line, no angle brackets (YouTube rejects them), collapsed whitespace."""
    s = re.sub(r"[<>]", "", str(s or ""))
    return re.sub(r"\s+", " ", s).strip()


def _clean_narration(s) -> str:
    s = str(s or "")
    s = re.sub(r"\[[^\]]*\]|\([^)]*(?:music|pause|sfx|sound|beat)[^)]*\)", " ", s, flags=re.I)
    s = s.replace("*", "").replace("#", "").replace("_", " ")
    return re.sub(r"\s+", " ", s).strip()


def _truncate(s: str, n: int) -> str:
    if len(s) <= n:
        return s
    return s[: n - 1].rsplit(" ", 1)[0].rstrip(" ,.;:-—") or s[:n]


def _last_sentence(text: str) -> str:
    parts = [p for p in re.split(r"(?<=[.!?])\s+", text.strip()) if p]
    return parts[-1] if parts else ""


def _call(cfg, make_prompt, normalize, attempts: int = 2):
    """Gemini JSON call + validation; on ValueError retry with the error as feedback (like write_script)."""
    feedback = ""
    for i in range(attempts):
        try:
            return normalize(gemini.generate_json(cfg, make_prompt(feedback)))
        except ValueError as e:
            feedback = str(e)
            if i == attempts - 1:
                raise ValueError(f"Could not get valid output after {attempts} attempts: {e}") from None
    raise AssertionError("unreachable")


def _feedback(fb: str) -> str:
    return f"\n\nYour previous answer was rejected: {fb}. Fix it." if fb else ""


# ---------------------------------------------------------------- script: outline

def _outline_prompt(cfg, topic: dict, feedback: str = "") -> str:
    niche = getattr(cfg, "long_niche", "") or LONG_NICHE
    lo, hi = TOTAL_TARGET[0] // WPM, TOTAL_TARGET[1] // WPM
    return (
        f"You are the head writer of \"{CHANNEL}\", a US YouTube channel (English) about {niche}.\n"
        f"Plan a {lo}-{hi} minute long-form landscape explainer, narrated by one voice over stock footage.\n"
        f"Topic: {topic.get('title', '')}\nHook idea: {topic.get('hook', '')}\nAngle: {topic.get('angle', '')}\n\n"
        "Requirements:\n"
        f"- {MIN_CHAPTERS} to {MAX_CHAPTERS} chapters forming one clear story: a hook and why it matters -> "
        "how it works step by step -> the money behind it (costs, who pays, who profits, the economics) -> "
        "surprises and common myths -> recap.\n"
        "- Chapter 1 must open with a strong hook. The final chapter recaps the key takeaways and asks viewers "
        f"to subscribe to {CHANNEL}.\n"
        "- Headings: short (<= 45 chars), specific, no numbering, no emoji.\n"
        "- Each chapter: 3-5 short talking points (facts/ideas to cover) and exactly 3 stock-video search "
        "terms made of concrete visual nouns a stock site would have (e.g. \"atm machine closeup\", "
        "\"cash counting\", \"armored truck\"); no abstract concepts, no brand names, no on-screen text.\n"
        + ACCURACY_RULES +
        "Return ONLY a JSON object with keys:\n"
        "\"title\" (<= 95 chars, curiosity-driven, no clickbait lies, no hashtags), "
        "\"description\" (2-3 short paragraphs separated by blank lines), "
        "\"tags\" (8-15 plain words or short phrases, no #), "
        "\"thumbnail_text\" (<= 5 words, ALL CAPS allowed), "
        "\"chapters\" (array of {\"heading\", \"points\": [3-5 short strings], \"search_terms\": [3 strings]})."
        + _feedback(feedback)
    )


def _normalize_outline(data) -> dict:
    if not isinstance(data, dict):
        raise ValueError("outline must be a JSON object")
    title = _truncate(_clean_text(data.get("title")), 95)
    if not title:
        raise ValueError("missing title")
    chapters = []
    for ch in data.get("chapters") or []:
        if not isinstance(ch, dict):
            continue
        heading = _truncate(_clean_text(ch.get("heading")), 60)
        if not heading:
            continue
        points = [_clean_text(p) for p in ch.get("points") or [] if _clean_text(p)][:5]
        terms = [_clean_text(t) for t in ch.get("search_terms") or [] if _clean_text(t)][:3]
        if not terms:
            terms = [heading.lower(), "money", "city street"]
        chapters.append({"heading": heading, "points": points, "search_terms": terms})
    if len(chapters) < MIN_CHAPTERS:
        raise ValueError(f"need {MIN_CHAPTERS}-{MAX_CHAPTERS} chapters, got {len(chapters)}")
    chapters = chapters[:MAX_CHAPTERS]
    tags, seen = [], set()
    for t in data.get("tags") or []:
        t = re.sub(r"[^\w\s'-]", "", str(t)).strip().lower()
        if t and t not in seen and len(t) <= 30:
            seen.add(t)
            tags.append(t)
    tags = tags[:15]
    while tags and len(",".join(tags)) > 450:  # YouTube caps tags at 500 chars total
        tags.pop()
    thumb = " ".join(_clean_text(data.get("thumbnail_text")).split()[:5]) or " ".join(title.split()[:5])
    desc = re.sub(r"[<>]", "", str(data.get("description") or "")).strip()
    desc = re.sub(r"\n{3,}", "\n\n", desc)[:3500]
    return {"title": title, "description": desc, "tags": tags, "thumbnail_text": thumb.upper(),
            "chapters": chapters}


# ---------------------------------------------------------------- script: chapters

def _outline_summary(outline: dict) -> str:
    rows = []
    for i, ch in enumerate(outline["chapters"], 1):
        rows.append(f"{i}. {ch['heading']}: " + "; ".join(ch.get("points") or []))
    return "\n".join(rows)


def _chapter_prompt(outline: dict, idx: int, prev_last: str, feedback: str = "") -> str:
    chapters = outline["chapters"]
    n, ch = len(chapters), chapters[idx]
    lo, hi = CHAPTER_WORDS
    if idx == 0:
        role = ("- This is the OPENING: the first two sentences must be a strong hook (a surprising but true fact, "
                "a sharp question or a concrete everyday scene), then tell the viewer what they will learn "
                "in this video. No channel intro, no \"welcome back\".\n")
    elif idx == n - 1:
        role = ("- This is the FINAL chapter: recap the 3-5 biggest takeaways of the whole video, then end with a "
                f"short, friendly call to subscribe to {CHANNEL} for more videos on how things work and what "
                "they really cost.\n")
    else:
        role = (f"- End with a natural one-sentence bridge into the next chapter (\"{chapters[idx + 1]['heading']}\"). "
                "Do not greet or sign off.\n")
    cont = (f"The previous chapter ended with: \"{prev_last}\" Continue naturally from it without repeating it.\n"
            if prev_last else "")
    return (
        f"You are writing narration for a long-form YouTube explainer on \"{CHANNEL}\" (US audience, English).\n"
        f"Video title: {outline['title']}\nFull outline:\n{_outline_summary(outline)}\n\n"
        f"Write chapter {idx + 1} of {n}: \"{ch['heading']}\". Cover: " + "; ".join(ch.get("points") or [ch["heading"]])
        + ".\n" + cont +
        "Rules:\n"
        f"- {lo}-{hi} words of spoken English for a single narrator read by text-to-speech: conversational but "
        "precise, short and medium sentences, concrete examples.\n"
        "- Plain prose only: no headings, lists, emoji, markdown, stage directions or sound cues; do not "
        "announce chapter numbers or say \"in this chapter\".\n"
        + role + ACCURACY_RULES +
        "Return ONLY a JSON object: {\"narration\": \"...\"}" + _feedback(feedback)
    )


def _normalize_narration(data, min_words: int = MIN_CHAPTER_WORDS) -> str:
    if isinstance(data, dict):
        data = data.get("narration")
    if not isinstance(data, str):
        raise ValueError("expected {\"narration\": string}")
    text = _clean_narration(data)
    n = _words(text)
    if n < min_words:
        raise ValueError(f"narration has {n} words, need {CHAPTER_WORDS[0]}-{CHAPTER_WORDS[1]}")
    if n > MAX_CHAPTER_WORDS:
        raise ValueError(f"narration has {n} words, max {CHAPTER_WORDS[1]}")
    return text


def _expand_prompt(outline: dict, idx: int, narration: str) -> str:
    ch = outline["chapters"][idx]
    return (
        f"This narration for chapter {idx + 1} (\"{ch['heading']}\") of the {CHANNEL} video "
        f"\"{outline['title']}\" is too short ({_words(narration)} words).\n"
        f"Rewrite and expand it to 330-{CHAPTER_WORDS[1]} words: add concrete detail, a vivid example and "
        "clearer step-by-step explanation; keep the same opening and ending role, tone and flow.\n"
        f"Points to cover: {'; '.join(ch.get('points') or [ch['heading']])}\n"
        + ACCURACY_RULES +
        f"Current narration:\n\"\"\"{narration}\"\"\"\n"
        "Return ONLY a JSON object: {\"narration\": \"...\"}"
    )


def _expand_short_chapters(cfg, outline: dict, narrations: list[str]) -> list[str]:
    """One extra round: expand the shortest chapters until the projected total reaches the target."""
    narrations = list(narrations)
    total = sum(_words(x) for x in narrations)
    order = sorted(range(len(narrations)), key=lambda i: _words(narrations[i]))
    projected = total
    for i in order:
        if projected >= TOTAL_TARGET[0]:
            break
        before = _words(narrations[i])
        try:
            new = _normalize_narration(gemini.generate_json(cfg, _expand_prompt(outline, i, narrations[i])))
        except (ValueError, RuntimeError) as e:
            print(f"Expansion of chapter {i + 1} failed ({e}); keeping original")
            continue
        if _words(new) > before:
            narrations[i] = new
            projected += _words(new) - before
    return narrations


def write_long_script(cfg, topic: dict) -> dict:
    outline = _call(cfg, lambda fb: _outline_prompt(cfg, topic, fb), _normalize_outline)
    narrations: list[str] = []
    prev_last = ""
    for idx in range(len(outline["chapters"])):
        text = _call(cfg, lambda fb, i=idx, p=prev_last: _chapter_prompt(outline, i, p, fb),
                     _normalize_narration)
        narrations.append(text)
        prev_last = _last_sentence(text)
    total = sum(_words(x) for x in narrations)
    if total < EXPAND_BELOW:
        print(f"Script has {total} words (< {EXPAND_BELOW}); expanding the shortest chapters")
        narrations = _expand_short_chapters(cfg, outline, narrations)
    total = sum(_words(x) for x in narrations)
    print(f"Long script: {len(narrations)} chapters, {total} words (~{total / WPM:.1f} min)")
    return {
        "title": outline["title"], "description": outline["description"], "tags": outline["tags"],
        "thumbnail_text": outline["thumbnail_text"],
        "chapters": [{"heading": ch["heading"], "narration": text, "search_terms": ch["search_terms"]}
                     for ch, text in zip(outline["chapters"], narrations)],
    }


# ---------------------------------------------------------------- TTS

def tts_chapters(chapters, out_dir) -> list[tuple[Path, float]]:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    result = []
    for i, ch in enumerate(chapters, 1):
        text = ch.get("narration", "") if isinstance(ch, dict) else str(ch)
        txt, mp3 = out_dir / f"chapter{i:02d}.txt", out_dir / f"chapter{i:02d}.mp3"
        if mp3.exists() and mp3.stat().st_size > 0 and txt.exists() and txt.read_text(encoding="utf-8") == text:
            result.append((mp3, producer._probe_duration(mp3)))  # already synthesized on this runner
            continue
        txt.write_text(text, encoding="utf-8")
        cmd = ["edge-tts", "--voice", producer.VOICE, "--rate", "+8%", "--file", str(txt),
               "--write-media", str(mp3)]
        for attempt in range(2):  # edge-tts is a free web service and occasionally drops connections
            try:
                subprocess.run(cmd, check=True, capture_output=True, text=True, timeout=600)
                break
            except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
                if attempt == 1:
                    raise
                print(f"edge-tts failed for chapter {i}; retrying once")
        result.append((mp3, producer._probe_duration(mp3)))
    return result


# ---------------------------------------------------------------- stock clips

def _pick_landscape_file(files: list[dict]) -> dict | None:
    files = [f for f in files or [] if f.get("link")]
    if not files:
        return None
    wide = [f for f in files if (f.get("width") or 0) >= (f.get("height") or 0) and (f.get("width") or 0) >= 1280]
    if wide:
        return min(wide, key=lambda f: abs((f.get("width") or 0) - W))
    return max(files, key=lambda f: (f.get("height") or 0) * (f.get("width") or 0))


def _search_pexels(cfg, query: str) -> list[tuple[int, str]]:
    r = requests.get(producer.PEXELS_URL, params={"query": query, "orientation": "landscape", "per_page": 8},
                     headers={"Authorization": cfg.pexels_key}, timeout=30)
    r.raise_for_status()
    out = []
    for v in r.json().get("videos") or []:
        f = _pick_landscape_file(v.get("video_files"))
        if f:
            out.append((v.get("id"), f["link"]))
    return out


def _search_pixabay(cfg, query: str) -> list[tuple[int, str]]:
    r = requests.get(producer.PIXABAY_URL, params={"key": cfg.pixabay_key, "q": query[:100], "per_page": 10,
                                                   "safesearch": "true"}, timeout=30)
    if r.status_code >= 400:
        raise RuntimeError(f"Pixabay HTTP {r.status_code}")  # no URL: it contains the key
    out = []
    for hit in r.json().get("hits") or []:
        vids = hit.get("videos") or {}
        med = vids.get("medium") or {}
        if (med.get("width") or 0) < (med.get("height") or 0) or not med.get("width"):
            continue  # portrait (or unknown size): skip for a 16:9 video
        cands = [(s, vids.get(s) or {}) for s in ("large", "medium", "small")]
        cands = [(s, v) for s, v in cands if v.get("url")]
        good = [c for c in cands if (c[1].get("width") or 0) >= 1280]
        pick = min(good, key=lambda c: abs((c[1].get("width") or 0) - W)) if good else (cands[0] if cands else None)
        if pick:
            out.append((hit.get("id"), pick[1]["url"]))
    return out


def _search(cfg, query: str) -> list[tuple[int, str]]:
    try:
        if cfg.pexels_key:
            return _search_pexels(cfg, query)
        if cfg.pixabay_key:
            return _search_pixabay(cfg, query)
    except (requests.RequestException, RuntimeError, ValueError) as e:
        print(f"Stock search failed for {query!r}: {type(e).__name__}")
    return []


def generate_landscape_backgrounds(n: int, out_dir: Path, seconds: int = 6, offset: int = 0) -> list[Path]:
    """Slowly moving 1920x1080 colour gradients; cached per colour pair in out_dir."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    grads = producer.GRADIENTS
    paths = []
    for i in range(n):
        k = (i + offset) % len(grads)
        c0, c1 = grads[k]
        dest = out_dir / f"lbg{k}_{seconds}s.mp4"
        if not (dest.exists() and dest.stat().st_size > 0):
            subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i",
                            f"gradients=s={W}x{H}:c0={c0}:c1={c1}:speed=0.015:d={seconds}:r=30",
                            "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p", str(dest)],
                           check=True, capture_output=True)
        paths.append(dest)
    return paths


def fetch_landscape_clips(cfg, terms, n, out_dir, prefix, exclude: set | None = None) -> list[Path]:
    """Download up to n landscape clips for the terms. `exclude` (optional, mutated) holds stock ids
    already used by earlier chapters so the same clip isn't repeated across the video."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    seen = exclude if exclude is not None else set()
    offset = zlib.crc32(str(prefix).encode()) % len(producer.GRADIENTS)

    def collect(queries):
        per_term = [_search(cfg, q) for q in queries]
        picked = []
        for rank in range(max((len(p) for p in per_term), default=0)):
            for results in per_term:
                if rank < len(results) and results[rank][0] not in seen and len(picked) < n:
                    seen.add(results[rank][0])
                    picked.append(results[rank][1])
        return picked

    if not (cfg.pexels_key or cfg.pixabay_key):
        return generate_landscape_backgrounds(n, out_dir, offset=offset)
    links = collect(list(terms)) or collect(["money", "city street"])
    paths = []
    for i, url in enumerate(links):
        try:
            paths.append(producer._download(url, out_dir / f"{prefix}clip{i}.mp4"))
        except (requests.RequestException, OSError) as e:
            print(f"Clip download failed: {type(e).__name__}")
    if not paths:
        print("No stock videos found; using generated backgrounds.")
        return generate_landscape_backgrounds(n, out_dir, offset=offset)
    return paths


# ---------------------------------------------------------------- render

def escape_drawtext(text: str) -> str:
    """Escape text for drawtext's text= option inside a -filter_complex graph.

    Three levels: drawtext's own %-expansion (\\ and %), the option-value parser (\\ ' :),
    and the filtergraph parser (\\ ' [ ] , ;).
    """
    s = re.sub(r"\s+", " ", str(text)).strip()
    s = s.replace("\\", "\\\\").replace("%", "\\%")  # drawtext expansion
    s = s.replace("\\", "\\\\").replace("'", "\\'").replace(":", "\\:")  # option value
    s = s.replace("\\", "\\\\").replace("'", "\\'")  # filtergraph
    for ch in "[],;":
        s = s.replace(ch, "\\" + ch)
    return s


def _clip_sequence(durations: list[float], total: float, cap: int = 200) -> tuple[list[tuple[int, float]], float]:
    seq, covered, i = [], 0.0, 0
    while covered < total + 0.5 and len(seq) < cap:
        idx = i % len(durations)
        length = max(min(durations[idx], CLIP_MAX_SECONDS), 0.5)
        seq.append((idx, length))
        covered += length
        i += 1
    return seq, covered


def build_segment_cmd(clips: list[Path], clip_durations: list[float], heading: str, audio: Path,
                      duration: float, out: Path) -> list[str]:
    seq, covered = _clip_sequence(clip_durations, duration)
    cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error"]
    for idx, length in seq:
        cmd += ["-t", f"{length:.3f}", "-i", str(clips[idx])]
    cmd += ["-i", str(audio)]
    parts = [f"[{k}:v]{LANDSCAPE_FILTER}[v{k}]" for k in range(len(seq))]
    parts.append("".join(f"[v{k}]" for k in range(len(seq))) + f"concat=n={len(seq)}:v=1:a=0[vcat]")
    pad = max(0.0, duration - covered) + 1.0  # safety: hold the last frame if clips fall short
    font = producer._escape_filter_path(Path(DRAWTEXT_FONT))
    parts.append(
        f"[vcat]tpad=stop_mode=clone:stop_duration={pad:.2f},"
        f"drawtext=fontfile={font}:text={escape_drawtext(heading)}:fontsize=56:fontcolor=white:"
        "box=1:boxcolor=black@0.6:boxborderw=26:x=90:y=h-th-150:"
        f"enable=lt(t\\,{HEADING_SECONDS})[vout]")
    cmd += ["-filter_complex", ";".join(parts), "-map", "[vout]", "-map", f"{len(seq)}:a:0",
            "-t", f"{duration:.3f}",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-pix_fmt", "yuv420p", "-r", "30", "-g", "60",
            "-c:a", "aac", "-b:a", "128k", "-ar", "44100", "-ac", "2", "-movflags", "+faststart", str(out)]
    return cmd


def _probe_ok(path: Path) -> float | None:
    try:
        d = producer._probe_duration(path)
        return d if d > 0 else None
    except (subprocess.CalledProcessError, ValueError, OSError):
        return None


def render_long(chapters_media, out) -> Path:
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    seg_dir = out.parent / f"{out.stem}_segments"
    seg_dir.mkdir(parents=True, exist_ok=True)
    segments = []
    for i, ch in enumerate(chapters_media, 1):
        pairs = [(Path(c), _probe_ok(Path(c))) for c in ch.get("clips") or []]
        pairs = [(c, d) for c, d in pairs if d]  # drop corrupt / unreadable downloads
        if not pairs:
            pairs = [(p, float(CLIP_MAX_SECONDS)) for p in generate_landscape_backgrounds(1, seg_dir, offset=i)]
        seg = seg_dir / f"seg{i:02d}.mp4"
        cmd = build_segment_cmd([c for c, _ in pairs], [d for _, d in pairs], ch.get("heading", ""),
                                Path(ch["audio"]), float(ch["duration"]), seg)
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode != 0:
            raise RuntimeError(f"ffmpeg failed on chapter {i} ({r.returncode}): {r.stderr[-1500:]}")
        segments.append(seg)
    if not segments:
        raise ValueError("render_long needs at least one chapter")
    lst = seg_dir / "concat.txt"
    lst.write_text("".join("file '" + str(s.resolve()).replace("'", "'\\''") + "'\n" for s in segments),
                   encoding="utf-8")
    r = subprocess.run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-f", "concat", "-safe", "0",
                        "-i", str(lst), "-c", "copy", "-movflags", "+faststart", str(out)],
                       capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"ffmpeg concat failed ({r.returncode}): {r.stderr[-1500:]}")
    return out


def _fmt_time(sec: float) -> str:
    s = int(sec)
    h, m, s = s // 3600, (s % 3600) // 60, s % 60
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


def chapter_timestamps(chapters_media) -> str:
    lines, t = [], 0.0
    for ch in chapters_media:
        lines.append(f"{_fmt_time(t)} {_clean_text(ch.get('heading', ''))}")
        t += float(ch.get("duration") or 0)
    return "\n".join(lines)


# ---------------------------------------------------------------- thumbnail

def _thumb_font(size: int):
    from PIL import ImageFont
    for f in THUMB_FONTS:
        if Path(f).exists():
            return ImageFont.truetype(f, size)
    return ImageFont.load_default()


def _gradient(size) -> "Image.Image":
    from PIL import Image
    w, h = size
    img = Image.new("RGB", size)
    top, bot = (12, 22, 38), (18, 62, 72)
    px = img.load()
    for y in range(h):
        f = y / max(h - 1, 1)
        row = tuple(int(top[c] + (bot[c] - top[c]) * f) for c in range(3))
        for x in range(w):
            px[x, y] = row
    return img


def _cover(img, size):
    from PIL import Image
    w, h = size
    scale = max(w / img.width, h / img.height)
    img = img.convert("RGB").resize((max(w, round(img.width * scale)), max(h, round(img.height * scale))),
                                    Image.LANCZOS)
    left, top = (img.width - w) // 2, (img.height - h) // 2
    return img.crop((left, top, left + w, top + h))


def _layouts(words: list[str]):
    """All ways to split words into 1-3 consecutive lines."""
    n = len(words)
    yield [" ".join(words)]
    for a in range(1, n):
        yield [" ".join(words[:a]), " ".join(words[a:])]
    for a in range(1, n):
        for b in range(a + 1, n):
            yield [" ".join(words[:a]), " ".join(words[a:b]), " ".join(words[b:])]


def make_thumbnail(text: str, bg_frame, out) -> Path:
    from PIL import Image, ImageDraw, ImageEnhance
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    tw, th = THUMB_SIZE
    img = None
    if bg_frame and Path(bg_frame).exists():
        try:
            with Image.open(bg_frame) as src:
                img = ImageEnhance.Brightness(_cover(src, THUMB_SIZE)).enhance(0.45)
        except OSError:
            img = None
    if img is None:
        img = _gradient(THUMB_SIZE)
    # left-side dark shade so text pops on busy frames
    shade = Image.new("L", THUMB_SIZE)
    sp = shade.load()
    for x in range(tw):
        a = int(150 * max(0.0, 1 - x / (tw * 0.85)))
        for y in range(th):
            sp[x, y] = a
    img = Image.composite(Image.new("RGB", THUMB_SIZE, (0, 0, 0)), img, shade)
    draw = ImageDraw.Draw(img)

    words = (_clean_text(text) or CHANNEL).upper().split()[:6]
    max_w, max_h, margin = tw - 140, th - 170, 70
    best = None
    for lines in _layouts(words):
        lo, hi = 20, 260
        while lo < hi:  # largest font size that fits
            mid = (lo + hi + 1) // 2
            font = _thumb_font(mid)
            widths = [draw.textlength(ln, font=font) for ln in lines]
            height = len(lines) * mid * 1.05
            if max(widths) <= max_w and height <= max_h:
                lo = mid
            else:
                hi = mid - 1
        if best is None or lo > best[0] or (lo == best[0] and len(lines) < len(best[1])):
            best = (lo, lines)
    size, lines = best
    font = _thumb_font(size)
    colours = [WHITE, ACCENT, GOLD] if len(lines) == 3 else ([WHITE, GOLD] if len(lines) == 2 else [WHITE])
    line_h = int(size * 1.05)
    y = (th - line_h * len(lines)) // 2
    draw.rectangle([margin - 30, y + 10, margin - 16, y + line_h * len(lines) - 10], fill=ACCENT)
    for ln, colour in zip(lines, colours):
        if any(ch.isdigit() or ch == "$" for ch in ln) and colour == WHITE:
            colour = GOLD
        draw.text((margin, y), ln, font=font, fill=colour, stroke_width=max(2, size // 22), stroke_fill=(0, 0, 0))
        y += line_h
    for q in (90, 80, 70, 55):
        img.save(out, "JPEG", quality=q, optimize=True)
        if out.stat().st_size < 2 * 1024 * 1024:
            break
    return out


def _extract_frame(clip: Path, out: Path) -> Path | None:
    try:
        t = producer._probe_duration(clip) * 0.3
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-ss", f"{t:.2f}", "-i", str(clip), "-frames:v", "1",
                        "-q:v", "2", str(out)], check=True, capture_output=True, timeout=120)
        return out if out.exists() and out.stat().st_size > 0 else None
    except (subprocess.SubprocessError, ValueError, OSError):
        return None


# ---------------------------------------------------------------- run

def _valid_script(s) -> bool:
    return isinstance(s, dict) and bool(s.get("chapters")) and all(
        isinstance(c, dict) and c.get("narration") for c in s["chapters"])


def _hashtags(tags: list[str]) -> list[str]:
    out = []
    for t in tags:
        h = "#" + re.sub(r"[^\w]", "", t)
        if len(h) > 1 and h not in out:
            out.append(h)
    return out[:5]


def run(cfg, slot: dict, dry_run: bool = False) -> dict | None:
    if slot.get("video"):
        path = slot["video"].get("path")
        if dry_run or not producer._publish_pending(slot) or (path and Path(path).exists()):
            print("Long video already produced:", path)
            return slot["video"]
        print("Long video file missing on this runner; re-rendering for publish retry:", path)
        del slot["video"]
    topic = slot.get("chosen")
    if not topic:
        print("No long-form topic chosen yet; waiting.")
        return None

    if dry_run:
        script = write_long_script(cfg, topic) if cfg.gemini_key else json.loads(json.dumps(SAMPLE_LONG_SCRIPT))
        words = sum(_words(c["narration"]) for c in script["chapters"])
        print("[dry-run] topic:", topic.get("title"))
        print("[dry-run] script:", json.dumps(script, ensure_ascii=False, indent=2))
        print(f"[dry-run] {len(script['chapters'])} chapters, {words} words (~{words / WPM:.1f} min)")
        print(f"[dry-run] would run edge-tts per chapter, fetch {CLIPS_PER_CHAPTER} landscape clips per chapter, "
              "render one ffmpeg segment per chapter, concat to long.mp4 and make a thumbnail")
        return {"dry_run": True, "topic": topic, **script}

    script = slot.get("script") if _valid_script(slot.get("script")) else write_long_script(cfg, topic)
    slot["script"] = script  # cache before media work so a failure doesn't spend more Gemini calls
    work = producer.OUT_DIR / slot["day"]
    work.mkdir(parents=True, exist_ok=True)
    audio = tts_chapters(script["chapters"], work)
    used: set = set()
    media = []
    for i, (ch, (mp3, dur)) in enumerate(zip(script["chapters"], audio), 1):
        clips = fetch_landscape_clips(cfg, ch.get("search_terms") or ["money"], CLIPS_PER_CHAPTER,
                                      work / "clips", f"ch{i:02d}_", exclude=used)
        media.append({"heading": ch["heading"], "audio": mp3, "duration": dur, "clips": clips})
    path = render_long(media, work / "long.mp4")
    frame = _extract_frame(Path(media[0]["clips"][0]), work / "thumb_frame.jpg") if media[0]["clips"] else None
    thumb = make_thumbnail(script.get("thumbnail_text") or script["title"], frame, work / "thumbnail.jpg")
    timestamps = chapter_timestamps(media)
    description = f"{script.get('description', '')}\n\nChapters:\n{timestamps}\n\n{DESC_FOOTER}".strip()
    slot["video"] = {"kind": "long", "path": str(path), "title": script["title"], "description": description,
                     "hashtags": _hashtags(script.get("tags") or []), "tags": script.get("tags") or [],
                     "thumbnail": str(thumb)}
    return slot["video"]
