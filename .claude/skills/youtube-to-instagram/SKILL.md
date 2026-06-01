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
  --quote    "Mission statement is not the mission." \
  --quote-ko "미션 스테이트먼트는 미션이 아니다." \
  --attribution "Channel Name · Talk Title" \
  --output output/the-slug/card_1.png
```

What it does:
1. Center-crops the frame to square, resizes to 1080×1080.
2. Applies a dark gradient over the lower half for legibility.
3. Renders the **primary quote** (bold, white) auto-wrapped and auto-sized.
4. If `--quote-ko` is provided, renders the **Korean translation** below it in a smaller,
   lighter-weight, slightly muted color — so the original quote stays visually primary
   while Korean readers get the meaning at a glance.
5. Adds a small attribution line at the bottom (keep this in **English** — channel and
   video title as they originally appear).
6. Saves a PNG.

Pass `--quote-only` to skip the frame (solid background card, useful when no frame looks good).

**Always pass `--quote-ko` when the primary quote is in English.** That's the whole point
of the card for a Korean-speaking audience — they want the original quote *and* the
translation on the image itself, not just in the caption. Only omit it if the source quote
is already in Korean, or the user explicitly asks for an English-only card.

## Workflow you follow each time

1. **Parse the request.** Pull out the YouTube URL, start marker, end marker. State your understanding in one sentence.
2. **Run `extract_clip.py`** with the user's start/end. Capture the JSON output. If matching fails, surface the candidates back to the user and ask which to use.
3. **Read the `subtitle_text_en`** (and `subtitle_text_ko` if present), then **split the segment into beats**. A *beat* is one distinct claim or conversational turn. The number of cards is driven by **how many distinct beats the segment contains — not by its duration.** A dense 30-second exchange can hold three separate ideas; a rambling three-minute one might hold only one.
   - When the user marked **both a start and an end**, treat the whole span as content to represent: identify each beat from start to end, and produce **one card per beat** (typically 2–4). Only collapse to a single card if the entire span is genuinely one idea.
   - **Invariant — the end marker must be represented.** The user's end marker (or the idea it points to) **must appear on the last card.** If your final card's quote doesn't reach the end of the user's selected span, you've dropped content they explicitly asked for — add a card. The start/end markers are a *signal of the arc to capture*, not merely a span-finding device.
   - For **each beat**, decide:
     - One tight English quote (1–2 sentences max, ideally the most striking line of that beat).
     - A **draft Korean translation of that exact quote** — short, natural, faithful (not literal-word-for-word). This goes on the card itself.
   - A 2–4 sentence Korean summary of what the **whole segment** argues (covering all beats, including the end), for `caption.md`. Be faithful, not promotional.
4. **Pick a frame for each card** from `frames[]`. For a single card, usually the middle one; for a multi-card carousel, assign frames in time order so each card pairs with a frame from roughly its own part of the segment (card_1 → earlier frame, last card → later frame). Skip any frame that's clearly off (slide transition, black frame). If `frame-count` was lower than the number of cards, reuse the closest frame; the user can ask for another.
5. **Confirm Korean translations with the user before rendering.** Translation is a taste call — the user's voice matters. Use a single `AskUserQuestion` call with one question per card (up to 4 cards per call). For each question, show **both** the English quote and your proposed Korean translation in the question text, so the user can see them side-by-side. Offer these two options:
   1. *"이 번역 그대로 사용"* (Use as-is)
   2. *"한글 번역 빼고 영문만"* (Skip Korean for this card)

   Make it clear in the question text that **the user can pick "Other" to type their own preferred Korean translation directly** — that's the whole point of this step. Use whatever the user picks (the option, the custom text, or the skip). If they refine multiple cards' translations, apply each one to its card.

6. **Run `render_card.py`** with `--quote` (English) + `--quote-ko` (the confirmed Korean, or omit if user chose skip) + `--attribution` (channel · title, English) to produce each PNG.
7. **Write `caption.md`** to `<output_dir>/caption.md` using the template below. The on-card Korean is a tight translation of the quote; the `caption.md` Korean is a *summary* of the segment's argument — they're different content, don't just paste one into the other.
8. **Report back** with paths to the PNG(s) and `caption.md`, plus the share URL.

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
- **Long quote.** If the user's start marker is a long phrase, the quote on any *single* card should still be short — pick the punchiest sub-phrase for that beat. The marker is for *finding* the segment, not for *being* the overlay text. Note this trims an individual card's text; it does **not** justify dropping later beats — those become their own cards (see Multiple cards).
- **Marker matches the wrong place.** If the matched cue looks far from what the user described, ask before proceeding rather than burning a video download.
- **Multiple cards (default for start+end spans).** The card count is decided by **beats, not duration** — see workflow step 3. When the user marked both a start and an end, default to one card per distinct beat (typically 2–4), each with its own quote and frame, numbered `card_1.png`, `card_2.png`, etc. **Do not collapse a multi-beat span into a single opening-line card** — that silently drops the user's end marker, which is the exact failure this rule exists to prevent. Single card only when the whole span is genuinely one idea. There is no 2-minute threshold; a short, dense exchange still gets multiple cards if it holds multiple ideas.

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
