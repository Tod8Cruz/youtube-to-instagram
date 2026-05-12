#!/usr/bin/env python3
"""
Extract a subtitle-defined clip from a YouTube video for Instagram card creation.

Inputs : YouTube URL + start/end markers (subtitle text or explicit timestamps).
Outputs: prints a JSON report to stdout; saves frame JPEGs + subtitle VTT under output_dir/<slug>/.

External dependencies: `yt-dlp`, `ffmpeg`, `ffprobe` (system CLIs). Python stdlib only.
"""

from __future__ import annotations

import argparse
import difflib
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Optional


# ---------- helpers ----------------------------------------------------------

def video_id_from_url(url: str) -> str:
    m = re.search(r"(?:v=|youtu\.be/|/embed/|/v/|/shorts/)([A-Za-z0-9_-]{11})", url)
    if not m:
        raise SystemExit(f"Could not extract video_id from URL: {url}")
    return m.group(1)


def slugify(text: str, maxlen: int = 40) -> str:
    text = re.sub(r"[^\w\s-]", "", text, flags=re.UNICODE).strip().lower()
    text = re.sub(r"[\s_-]+", "-", text)
    return text[:maxlen].strip("-") or "clip"


def normalize(text: str) -> str:
    text = re.sub(r"<[^>]+>", "", text)
    text = re.sub(r"\[.*?\]", "", text)
    text = re.sub(r"[^\w\s]", " ", text, flags=re.UNICODE)
    text = re.sub(r"\s+", " ", text)
    return text.lower().strip()


def parse_timestamp(ts: str) -> float:
    """Parse mm:ss, hh:mm:ss, or a raw seconds float."""
    if re.match(r"^\d+(\.\d+)?$", ts):
        return float(ts)
    parts = [float(p) for p in ts.split(":")]
    if len(parts) == 2:
        return parts[0] * 60 + parts[1]
    if len(parts) == 3:
        return parts[0] * 3600 + parts[1] * 60 + parts[2]
    raise ValueError(f"Cannot parse timestamp: {ts}")


# ---------- VTT parsing ------------------------------------------------------

TS_RE = re.compile(
    r"(\d+):(\d+):(\d+)\.(\d+)\s+-->\s+(\d+):(\d+):(\d+)\.(\d+)"
)


def parse_vtt(path: Path) -> list[dict]:
    """Return list of {start, end, text} cues from a WebVTT file."""
    raw = path.read_text(encoding="utf-8", errors="replace")
    blocks = re.split(r"\n\s*\n", raw)
    cues: list[dict] = []
    for block in blocks:
        lines = [
            ln for ln in block.splitlines()
            if ln.strip()
            and not ln.startswith("WEBVTT")
            and not ln.startswith("NOTE")
            and not ln.startswith("STYLE")
            and not ln.startswith("Kind:")
            and not ln.startswith("Language:")
        ]
        if not lines:
            continue
        ts_match = None
        ts_idx = None
        for i, ln in enumerate(lines):
            tm = TS_RE.search(ln)
            if tm:
                ts_match = tm
                ts_idx = i
                break
        if ts_match is None or ts_idx is None:
            continue
        h1, m1, s1, ms1, h2, m2, s2, ms2 = map(int, ts_match.groups())
        start = h1 * 3600 + m1 * 60 + s1 + ms1 / 1000
        end = h2 * 3600 + m2 * 60 + s2 + ms2 / 1000
        body = " ".join(lines[ts_idx + 1 :])
        body = re.sub(r"<[^>]+>", "", body)
        body = re.sub(r"\s+", " ", body).strip()
        if not body:
            continue
        cues.append({"start": start, "end": end, "text": body})

    return dedupe_rolling_overlap(cues)


def dedupe_rolling_overlap(cues: list[dict]) -> list[dict]:
    """Collapse YouTube's rolling-window auto-caption overlap.

    YouTube auto-captions emit successive cues like:
        cue[0]: "the mission statement is not"
        cue[1]: "the mission statement is not the mission"
        cue[2]: "is not the mission. The map is"
    where each cue keeps several trailing words from the previous one. Naively joining cues
    triples the transcript text and breaks fuzzy matching. We compute, for each pair, the
    longest suffix of the previous cue's words that is a prefix of the current cue's words,
    and drop that overlap.

    The timestamp on the kept cue is the original (start, end) of the cue that *introduced*
    the new words, so segment boundaries still line up with when words were actually spoken.
    """
    if not cues:
        return cues
    result: list[dict] = [{"start": cues[0]["start"], "end": cues[0]["end"], "text": cues[0]["text"]}]
    for cue in cues[1:]:
        prev_words = result[-1]["text"].split()
        curr_words = cue["text"].split()
        if not curr_words:
            continue
        # Find longest k such that the last k words of prev == first k words of curr.
        overlap = 0
        max_check = min(len(prev_words), len(curr_words))
        for k in range(max_check, 0, -1):
            if prev_words[-k:] == curr_words[:k]:
                overlap = k
                break
        new_words = curr_words[overlap:]
        if new_words:
            result.append({
                "start": cue["start"],
                "end": cue["end"],
                "text": " ".join(new_words),
            })
        else:
            # Cue added no new words; just extend the previous cue's end-time.
            result[-1]["end"] = cue["end"]
    return result


# ---------- fuzzy marker matching --------------------------------------------

MAX_WINDOW = 4  # join up to N consecutive cues when comparing


def find_marker(cues: list[dict], marker: str) -> tuple[int, int, float, list]:
    """Find the best cue window matching `marker`.

    Three-tier scoring, applied to every window of 1..MAX_WINDOW consecutive cues:

      1. **Direct substring** of normalized marker inside normalized window: score 2.x
         (tighter windows score slightly higher). The clearest possible match.
      2. **Token coverage**: all of the marker's non-trivial content tokens (length ≥ 3)
         appear in the window. Score 1 + tightness, where tightness = #marker_tokens /
         span_of_first_to_last_token. This handles spoken transcripts where filler words
         get sprinkled between the marker's keywords ("superorganism of the thing we're
         birthing" still matches the marker "Superorganism birthing").
      3. **difflib ratio** as a graceful fallback for badly noisy cases.

    Returns (window_start_idx, window_end_idx_inclusive, score, top5_candidates).
    """
    norm_marker = normalize(marker)
    if not norm_marker:
        return -1, -1, 0.0, []
    marker_tokens = [t for t in norm_marker.split() if len(t) >= 3]

    candidates: list[tuple[int, int, float, str]] = []
    for i in range(len(cues)):
        for w in range(1, MAX_WINDOW + 1):
            if i + w > len(cues):
                break
            joined = " ".join(cues[j]["text"] for j in range(i, i + w))
            norm_joined = normalize(joined)
            if not norm_joined:
                continue

            if norm_marker in norm_joined:
                score = 2.0 + len(norm_marker) / max(len(norm_joined), 1)
                candidates.append((i, i + w - 1, score, joined))
                continue

            if marker_tokens:
                window_tokens = norm_joined.split()
                window_set = set(window_tokens)
                if all(t in window_set for t in marker_tokens):
                    # Estimate tightness via first-occurrence positions (cheap and adequate).
                    positions = [window_tokens.index(t) for t in marker_tokens]
                    span = max(positions) - min(positions) + 1
                    tightness = len(marker_tokens) / max(span, 1)
                    score = 1.0 + tightness
                    candidates.append((i, i + w - 1, score, joined))
                    continue

            score = difflib.SequenceMatcher(None, norm_marker, norm_joined).ratio()
            candidates.append((i, i + w - 1, score, joined))

    if not candidates:
        return -1, -1, 0.0, []
    candidates.sort(key=lambda c: c[2], reverse=True)
    best = candidates[0]
    return best[0], best[1], best[2], candidates[:5]


# ---------- yt-dlp wrappers --------------------------------------------------

def yt_dlp_metadata_and_subs(url: str, work_dir: Path) -> dict:
    """Fetch metadata + English subs (required). Korean is attempted separately as best-effort.

    English subs are required for fuzzy text matching; Korean is a nice-to-have, so any failure
    fetching it (HTTP 429 from YouTube, missing track, etc.) is logged to stderr and ignored.
    """
    en_cmd = [
        "yt-dlp",
        "--skip-download",
        "--write-subs",
        "--write-auto-subs",
        "--sub-langs", "en.*,en",
        "--sub-format", "vtt/best",
        "--convert-subs", "vtt",
        "--print-json",
        "--no-warnings",
        "-o", str(work_dir / "subs.%(ext)s"),
        url,
    ]
    r = subprocess.run(en_cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise SystemExit(f"yt-dlp metadata/EN-subs fetch failed:\n{r.stderr}")

    meta_json = None
    for line in r.stdout.splitlines():
        line = line.strip()
        if line.startswith("{") and line.endswith("}"):
            meta_json = line
    if not meta_json:
        raise SystemExit("yt-dlp did not return metadata JSON")

    # Best-effort Korean subs (a separate call so YouTube rate-limits or missing tracks
    # don't fail the whole pipeline).
    ko_cmd = [
        "yt-dlp",
        "--skip-download",
        "--write-subs",
        "--write-auto-subs",
        "--sub-langs", "ko.*,ko",
        "--sub-format", "vtt/best",
        "--convert-subs", "vtt",
        "--no-warnings",
        "--ignore-no-formats-error",
        "-o", str(work_dir / "subs.%(ext)s"),
        url,
    ]
    rko = subprocess.run(ko_cmd, capture_output=True, text=True)
    if rko.returncode != 0:
        sys.stderr.write(f"info: Korean subtitles not available (continuing without them).\n")

    return json.loads(meta_json)


def find_subtitle_files(work_dir: Path) -> dict[str, Path]:
    """Map base-lang ('en', 'ko') → preferred VTT path (manual > auto)."""
    found: dict[str, Path] = {}
    for path in work_dir.glob("subs.*.vtt"):
        lang_part = path.name[len("subs.") : -len(".vtt")]
        base = lang_part.split("-")[0].split(".")[0]
        is_auto = any(tag in lang_part.lower() for tag in ("auto", "orig"))
        if base not in found:
            found[base] = path
            continue
        existing = found[base].name
        existing_is_auto = any(tag in existing.lower() for tag in ("auto", "orig"))
        if existing_is_auto and not is_auto:
            found[base] = path
    return found


def download_clip_section(url: str, start: float, end: float, output_path: Path) -> Path:
    """Download just [start, end] of the video, return resolved clip path."""
    section = f"*{start:.2f}-{end:.2f}"
    cmd = [
        "yt-dlp",
        "--download-sections", section,
        "-f", "bv*[height<=1080]+ba/b[height<=1080]/bv*+ba/b",
        "--merge-output-format", "mp4",
        "--no-warnings",
        "-o", str(output_path.with_suffix(".%(ext)s")),
        url,
    ]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise SystemExit(f"yt-dlp clip section download failed:\n{r.stderr}")
    # Resolve actual file (may be .mp4, .mkv, .webm)
    base = output_path.with_suffix("")
    for ext in (".mp4", ".mkv", ".webm"):
        cand = base.with_suffix(ext)
        if cand.exists():
            return cand
    raise SystemExit(f"Clip downloaded but file not found at {output_path.parent}")


# ---------- ffmpeg frame extraction ------------------------------------------

def probe_duration(path: Path) -> float:
    r = subprocess.run(
        [
            "ffprobe", "-v", "error",
            "-show_entries", "format=duration",
            "-of", "csv=p=0",
            str(path),
        ],
        capture_output=True, text=True,
    )
    if r.returncode != 0:
        raise SystemExit(f"ffprobe failed:\n{r.stderr}")
    return float(r.stdout.strip())


def extract_frames(clip_path: Path, n_frames: int, frames_dir: Path) -> list[Path]:
    frames_dir.mkdir(parents=True, exist_ok=True)
    duration = probe_duration(clip_path)
    out: list[Path] = []
    for i in range(n_frames):
        t = duration * (i + 0.5) / n_frames
        target = frames_dir / f"frame_{i + 1:02d}.jpg"
        r = subprocess.run(
            [
                "ffmpeg", "-y",
                "-ss", f"{t:.2f}",
                "-i", str(clip_path),
                "-frames:v", "1",
                "-q:v", "2",
                "-loglevel", "error",
                str(target),
            ],
            capture_output=True, text=True,
        )
        if r.returncode == 0 and target.exists():
            out.append(target)
        else:
            sys.stderr.write(f"warn: frame at {t:.2f}s failed: {r.stderr}\n")
    return out


# ---------- main -------------------------------------------------------------

def main() -> None:
    ap = argparse.ArgumentParser(
        description="Extract a subtitle-bounded YouTube clip for Instagram card creation.",
    )
    ap.add_argument("url", help="YouTube video URL")
    ap.add_argument("--start", help="Start subtitle text (fuzzy match)")
    ap.add_argument("--end", help="End subtitle text (fuzzy match)")
    ap.add_argument("--start-time", help="Explicit start time (mm:ss / hh:mm:ss / seconds)")
    ap.add_argument("--end-time", help="Explicit end time (mm:ss / hh:mm:ss / seconds)")
    ap.add_argument("--output-dir", default="output", help="Base output directory")
    ap.add_argument("--frame-count", type=int, default=3, help="Frames to extract")
    ap.add_argument("--match-threshold", type=float, default=0.55,
                    help="Min fuzzy match score for text markers")
    args = ap.parse_args()

    if not args.start and not args.start_time:
        raise SystemExit("Need --start (subtitle text) or --start-time")
    if not args.end and not args.end_time:
        raise SystemExit("Need --end (subtitle text) or --end-time")

    video_id = video_id_from_url(args.url)
    base = Path(args.output_dir)
    base.mkdir(parents=True, exist_ok=True)
    work_dir = base / f"_work_{video_id}"
    work_dir.mkdir(parents=True, exist_ok=True)

    meta = yt_dlp_metadata_and_subs(args.url, work_dir)
    title = meta.get("title") or video_id
    channel = meta.get("channel") or meta.get("uploader") or "Unknown"
    uploader_url = meta.get("channel_url") or meta.get("uploader_url") or ""
    duration = meta.get("duration") or 0

    sub_files = find_subtitle_files(work_dir)
    en_sub = sub_files.get("en")
    ko_sub = sub_files.get("ko")

    cues: list[dict] = parse_vtt(en_sub) if en_sub else []

    start_seconds: Optional[float] = None
    end_seconds: Optional[float] = None
    matched_start_cue: Optional[str] = None
    matched_end_cue: Optional[str] = None

    # Explicit timestamps win if provided.
    if args.start_time:
        start_seconds = parse_timestamp(args.start_time)
    if args.end_time:
        end_seconds = parse_timestamp(args.end_time)

    needs_text_match = (args.start and start_seconds is None) or (args.end and end_seconds is None)
    if needs_text_match and not cues:
        raise SystemExit(
            "No English subtitles available — cannot fuzzy-match text markers. "
            "Re-run with --start-time / --end-time instead."
        )

    if args.start and start_seconds is None:
        si, ei, score, top = find_marker(cues, args.start)
        if score < args.match_threshold:
            sys.stderr.write(
                f"\n[start-marker] fuzzy match score {score:.2f} < threshold {args.match_threshold}\n"
                f"Top candidates (score / start_sec / text):\n"
            )
            for ti, _te, ts, tx in top:
                sys.stderr.write(f"  {ts:.2f}  {cues[ti]['start']:.1f}s  {tx[:140]}\n")
            sys.exit(2)
        start_seconds = cues[si]["start"]
        matched_start_cue = " ".join(cues[j]["text"] for j in range(si, ei + 1))

    if args.end and end_seconds is None:
        si, ei, score, top = find_marker(cues, args.end)
        if score < args.match_threshold:
            sys.stderr.write(
                f"\n[end-marker] fuzzy match score {score:.2f} < threshold {args.match_threshold}\n"
                f"Top candidates (score / start_sec / text):\n"
            )
            for ti, _te, ts, tx in top:
                sys.stderr.write(f"  {ts:.2f}  {cues[ti]['start']:.1f}s  {tx[:140]}\n")
            sys.exit(2)
        end_seconds = cues[ei]["end"]
        matched_end_cue = " ".join(cues[j]["text"] for j in range(si, ei + 1))

    if start_seconds is None or end_seconds is None:
        raise SystemExit("Could not determine start/end seconds")
    if end_seconds <= start_seconds:
        raise SystemExit(f"end ({end_seconds}) must be after start ({start_seconds})")

    slug = f"{slugify(title, 40)}-{int(start_seconds)}-{int(end_seconds)}"
    clip_dir = base / slug
    clip_dir.mkdir(parents=True, exist_ok=True)

    # Carry over subs into the clip dir + build segment subtitle text
    subtitle_text_en: Optional[str] = None
    subtitle_text_ko: Optional[str] = None
    if en_sub:
        (clip_dir / "subtitles.en.vtt").write_bytes(en_sub.read_bytes())
        seg = [c for c in cues if c["end"] >= start_seconds and c["start"] <= end_seconds]
        subtitle_text_en = " ".join(c["text"] for c in seg).strip() or None
    if ko_sub:
        (clip_dir / "subtitles.ko.vtt").write_bytes(ko_sub.read_bytes())
        ko_cues = parse_vtt(ko_sub)
        seg_ko = [c for c in ko_cues if c["end"] >= start_seconds and c["start"] <= end_seconds]
        subtitle_text_ko = " ".join(c["text"] for c in seg_ko).strip() or None

    # Pad section a tad so frames at the edges aren't truncated.
    pad = 1.0
    section_start = max(0.0, start_seconds - pad)
    section_end = end_seconds + pad

    clip_path = download_clip_section(args.url, section_start, section_end, clip_dir / "clip.mp4")
    frame_paths = extract_frames(clip_path, args.frame_count, clip_dir / "frames")

    share_url = f"https://youtu.be/{video_id}?t={int(start_seconds)}"

    shutil.rmtree(work_dir, ignore_errors=True)

    result = {
        "video_id": video_id,
        "title": title,
        "channel": channel,
        "uploader_url": uploader_url,
        "duration": duration,
        "share_url": share_url,
        "start_seconds": round(start_seconds, 2),
        "end_seconds": round(end_seconds, 2),
        "matched_start_cue": matched_start_cue,
        "matched_end_cue": matched_end_cue,
        "subtitle_text_en": subtitle_text_en,
        "subtitle_text_ko": subtitle_text_ko,
        "frames": [str(p) for p in frame_paths],
        "clip_path": str(clip_path),
        "output_dir": str(clip_dir),
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
