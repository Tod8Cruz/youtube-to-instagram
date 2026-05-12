---
name: youtube-to-instagram
description: YouTube 영상에서 자막 텍스트 구간을 지정해 인스타그램용 1:1 정사각형(1080x1080) 이미지 카드(비디오 프레임 캡처 + 핵심 인용구 오버레이)와 한국어 요약 + 영어 원문 인용 + 타임스탬프 공유 링크가 포함된 캡션 텍스트를 생성한다. Trigger whenever the user pastes a YouTube URL and mentions wanting Instagram-shareable images, capture/cliping a video segment by subtitle text, or says things like "유튜브 캡처", "인스타 공유용 이미지", "유튜브 인상 깊은 부분", "YouTube to Instagram", "이 영상의 ~부터 ~까지 인스타에 올리기 좋게", "유튜브에서 ~ 부분 잘라서 인스타로". Use this skill even when the user doesn't say "skill" — any request that combines (YouTube URL) + (a subtitle text range OR timestamp range) + (Instagram/공유/이미지/카드 intent) belongs here.
---

# YouTube → Instagram Clip Card

## What this skill does

The user watches a YouTube video, finds a memorable segment, and wants an Instagram-ready 1:1 card (image + caption text) they can post. They identify the segment by quoting the subtitle text — for example: *"from 'Mission statement is not the mission' to 'Superorganism birthing'"*.

This skill turns that into:
1. **One or more 1080×1080 PNG cards** — a frame from the video with the key English quote overlaid in a clean type treatment.
2. **A `caption.md`** containing a Korean summary of the segment, the English original quote, attribution (channel + video title), and a YouTube share link with the timestamp pre-baked in.

The hard, deterministic work (subtitle download, fuzzy text matching, frame extraction, text rendering) is handled by two Python scripts. Your job is to (a) parse the user's request, (b) run the extract script, (c) read the subtitles and choose a tight quote + write a faithful Korean summary, (d) run the render script for each card, (e) assemble `caption.md`.

## When to trigger

Trigger immediately whenever the user's message contains **a YouTube URL** together with **either**:
- a subtitle text range — phrases like "X부터 Y까지", "from X to Y", "between the part about X and Y"
- a timestamp range — "37:12 ~ 41:30", "from 5:00 to 7:30"
- a clearly Instagram-bound capture intent ("인스타에 올리게", "공유용 카드", "post this on IG")

Do not ask whether the user wants this skill — they already implied it. Start by confirming what you parsed (URL, start marker, end marker) in one sentence, then run the pipeline.

## Available scripts

Both scripts live in `scripts/`. Run them with `python3` from the project root (this skill's parent directory).

### `scripts/extract_clip.py` — download subs, match range, pull frames

```
python3 .claude/skills/youtube-to-instagram/scripts/extract_clip.py \
  <YOUTUBE_URL> \
  --start "Mission statement is not the mission" \
  --end "Superorganism birthing" \
  --output-dir output \
  --frame-count 3
```

Alternative input modes:
- `--start-time 37:12 --end-time 41:30` — skip fuzzy matching and use explicit timestamps
- Mix: `--start "..." --end-time 41:30` is allowed

What it does:
1. Parses the URL into a `video_id`.
2. Runs `yt-dlp` to fetch metadata + English subtitles (and Korean if available). Falls back to auto-generated subs if no manual subs exist.
3. Fuzzy-matches the `--start` / `--end` strings against subtitle cues to find timestamps (uses normalized whitespace + difflib).
4. Downloads only the matched section of the video (`yt-dlp --download-sections`), then extracts `--frame-count` frames evenly across the segment using `ffmpeg`.
5. Writes a JSON report to stdout and saves frames to `<output-dir>/<slug>/frames/frame_NN.jpg`.

The JSON report looks like:
```json
{
  "video_id": "PoJ1vTdHpks",
  "title": "...",
  "channel": "...",
  "uploader_url": "...",
  "duration": 5400,
  "share_url": "https://youtu.be/PoJ1vTdHpks?t=2200",
  "start_seconds": 2200.5,
  "end_seconds": 2487.1,
  "matched_start_cue": "Mission statement is not the mission, ...",
  "matched_end_cue": "... superorganism birthing.",
  "subtitle_text_en": "<full text of segment, joined>",
  "subtitle_text_ko": "<korean subs if available, else null>",
  "frames": ["output/the-slug/frames/frame_01.jpg", "..."],
  "output_dir": "output/the-slug"
}
```

If fuzzy matching fails (best score below threshold), the script exits non-zero and prints the top 5 candidate cues for each marker so you can ask the user to clarify or re-run with adjusted strings.

### `scripts/render_card.py` — turn a frame into a 1080×1080 IG card

```
python3 .claude/skills/youtube-to-instagram/scripts/render_card.py \
  --frame output/the-slug/frames/frame_02.jpg \
  --quote "Mission statement is not the mission." \
  --attribution "Channel Name · Talk Title" \
  --output output/the-slug/card_1.png
```

What it does:
1. Center-crops the frame to square, resizes to 1080×1080.
2. Applies a dark gradient on the bottom ~45% of the canvas for legibility.
3. Renders the quote in a serif/sans serif treatment, auto-wrapped and auto-sized so it always fits.
4. Adds a small attribution line beneath the quote.
5. Saves a PNG.

Pass `--quote-only` to skip the frame (solid background quote card — useful when no frame looks good).

## Workflow you follow each time

1. **Parse the request.** Pull out the YouTube URL, start marker, end marker. State your understanding in one sentence.
2. **Run `extract_clip.py`** with the user's start/end. Capture the JSON output. If matching fails, surface the candidates back to the user and ask which to use.
3. **Read the `subtitle_text_en`** (and `subtitle_text_ko` if present). Decide:
   - One tight English quote (1–2 sentences max, ideally the most striking line) for the card overlay.
   - A 2–4 sentence Korean summary of what the segment actually argues. Be faithful, not promotional.
4. **Pick the best frame** from `frames[]` — usually the middle one, but if a particular frame is clearly off (slide transition, black frame), prefer another. If unsure, render the middle frame; the user can ask for another.
5. **Run `render_card.py`** to produce the PNG card.
6. **Write `caption.md`** to `<output_dir>/caption.md` using the template below.
7. **Report back** with paths to the PNG(s) and `caption.md`, plus the share URL.

## `caption.md` template

```markdown
# {Video title} — {short segment label}

## 인스타그램 캡션 (Korean summary)

{2–4 문장의 한국어 요약. 자막 내용을 충실히 반영하되, 평이하고 자연스럽게 풀어쓴다.}

## 핵심 인용 (English quote)

> {The English quote used on the card}

## 출처

- 채널: {channel}
- 영상: {title}
- 구간: {mm:ss} ~ {mm:ss}
- 링크: {share_url}

## 추천 해시태그

{5–8개. 영상 주제에 맞게. 너무 일반적인 태그(#daily)는 피하고 주제 중심 태그를 우선.}
```

The share URL must use the start-of-segment seconds, like `https://youtu.be/<video_id>?t=2200` — the extract script already provides this in `share_url`.

## Edge cases — handle proactively

- **Auto-generated captions only.** The script falls back to ASR subs. Quality is lower — when you write the Korean summary, sanity-check against context; don't echo obvious ASR errors (mis-spelled proper nouns, missing punctuation) verbatim into the quote.
- **No subtitles at all.** Script exits non-zero with a clear error. Tell the user: only timestamp-based ranges are possible — ask them to provide `--start-time` / `--end-time`.
- **Long quote.** If the user's start marker is a long phrase, your final card quote should still be short. Pick the punchiest sub-phrase. The marker is just for *finding* the segment, not for *being* the overlay text.
- **Marker matches the wrong place.** If the matched cue looks far from what the user described, ask before proceeding rather than burning a video download.
- **Multiple cards.** If the segment is long (>2 min) or the user explicitly asks for a carousel, render 2–3 cards from different frames with different quotes pulled from across the segment. Number them `card_1.png`, `card_2.png`, etc.

## Why the two-script split

Subtitle parsing, fuzzy matching, and frame extraction are deterministic and benefit from being scripted once. Choosing the quote, writing the Korean summary, and picking the best frame need judgment — that's the part you do in conversation with the user. Don't try to push the summary into the script; keep it in the markdown so the user can ask you to revise the tone, length, or angle without re-running the pipeline.

## Output location

Default `--output-dir` is `output/` at the project root. Each clip gets its own subfolder, slug-named from the video title + segment. Inside:

```
output/
└── <video-slug>/
    ├── frames/
    │   ├── frame_01.jpg
    │   ├── frame_02.jpg
    │   └── frame_03.jpg
    ├── subtitles.vtt
    ├── card_1.png
    └── caption.md
```

When you finish, point the user at the folder and the share URL. Do not delete intermediate files — the user may want to re-render with a different quote.
