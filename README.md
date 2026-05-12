# youtube-to-instagram

A [Claude Code](https://docs.claude.com/en/docs/claude-code/overview) skill that turns a
YouTube segment — identified by its subtitle text — into Instagram-ready 1080×1080 quote
cards plus a Korean summary, English original quote, and timestamped share link.

> [한국어 안내는 아래로 스크롤](#한국어)

---

## What it does

Given a YouTube URL and a subtitle text range (or explicit timestamps), the skill:

1. Downloads the video's English subtitles via `yt-dlp` (Korean too, best-effort).
2. Fuzzy-matches your start/end markers against the transcript — robust to spoken-language
   filler words and YouTube's auto-caption "rolling window" duplication.
3. Downloads only the relevant clip section and extracts representative frames with `ffmpeg`.
4. Renders 1080×1080 Instagram cards: video frame + bottom gradient + bold quote overlay +
   attribution line. Pillow does the rendering — no headless browser needed.
5. Drafts a `caption.md` with a Korean summary, the English quote, channel/title
   attribution, and a `https://youtu.be/<id>?t=<seconds>` share link.

The split between scripts and the Claude-driven workflow is deliberate: deterministic work
(downloads, matching, frame extraction, text rendering) lives in scripts; the *judgment*
(which quote to feature, which frame to use, how to phrase the Korean summary) happens
in the conversation, so you can ask Claude to revise the tone without re-running the pipeline.

## Example

Prompt (in Claude Code):

> `https://www.youtube.com/watch?v=PoJ1vTdHpks` 에서, "Mission statement is not the mission"부터 "Superorganism birthing"까지 인스타그램 공유용 이미지 및 텍스트로 만들어줘

Output: two 1080×1080 PNG cards + a `caption.md` containing the Korean summary, English
quotes, attribution, and a share link starting at `?t=2228`.

## Install

This is a **project-scoped** skill. To use it in your own project:

```sh
# clone next to your work
git clone https://github.com/<you>/youtube-to-instagram.git
# or copy the skill folder into your project's .claude/skills/
mkdir -p your-project/.claude/skills
cp -r youtube-to-instagram/.claude/skills/youtube-to-instagram your-project/.claude/skills/
```

Then open your project in Claude Code — the skill auto-loads.

For a **user-scoped** install (available in every project), copy the skill folder to
`~/.claude/skills/`.

### Dependencies

System CLIs:

- [`yt-dlp`](https://github.com/yt-dlp/yt-dlp) — subtitle + video segment download
- [`ffmpeg`](https://ffmpeg.org/) (with `ffprobe`) — frame extraction
- Python 3.10+

```sh
# macOS
brew install yt-dlp ffmpeg

# Debian / Ubuntu
sudo apt install ffmpeg
pipx install yt-dlp
```

Python deps (just Pillow):

```sh
pip install -r .claude/skills/youtube-to-instagram/scripts/requirements.txt
```

A system font supporting Korean + Latin is required for text rendering. macOS ships
`AppleSDGothicNeo`; Linux users may want `fonts-dejavu`.

## Scripts (callable directly)

```sh
# 1. Extract subtitle-bounded clip + frames + metadata (writes JSON to stdout)
python3 .claude/skills/youtube-to-instagram/scripts/extract_clip.py \
  "https://www.youtube.com/watch?v=PoJ1vTdHpks" \
  --start "Mission statement is not the mission" \
  --end   "Superorganism birthing" \
  --output-dir output --frame-count 3

# 2. Render a 1080x1080 IG card from a frame
python3 .claude/skills/youtube-to-instagram/scripts/render_card.py \
  --frame  output/.../frames/frame_02.jpg \
  --quote  "The mission statement is not the mission." \
  --attribution "Eric Ries · Lenny's Podcast" \
  --output output/.../card_1.png
```

Both scripts have `--help`. The matcher also accepts `--start-time / --end-time` (`mm:ss` /
`hh:mm:ss` / seconds) for explicit ranges when no subtitles exist.

## Design notes

- **Rolling-overlap dedupe.** YouTube's auto-captions emit cues like `"the mission is"` →
  `"the mission is not the mission"` → `"is not the mission. The map"` — each cue repeats
  the trailing words of its predecessor. The parser collapses these by finding the longest
  word-suffix of one cue that's a word-prefix of the next, and dropping the duplicate.
- **Token-coverage matching.** Spoken transcripts insert filler words between your marker's
  keywords. To find `"Superorganism birthing"` inside `"...living superorganism of the
  thing we're birthing"`, the matcher scores windows by *whether all marker content tokens
  appear* (length ≥ 3 chars), with a tightness bonus for narrower spans.
- **Best-effort Korean subs.** Fetched in a separate `yt-dlp` call so YouTube's per-language
  HTTP 429 rate limits don't fail the whole pipeline.

## License

MIT — see [LICENSE](LICENSE).

---

## 한국어

유튜브 영상의 인상 깊은 자막 구간을 지정하면 인스타그램에 올리기 좋은 1080×1080 정사각형
카드(프레임 캡처 + 인용구 오버레이) + 한국어 요약 + 영어 원문 인용 + 타임스탬프가 포함된
공유 링크까지 한 번에 만들어 주는 Claude Code 스킬입니다.

### 어떻게 동작하나

자막 텍스트 두 줄("어디서부터 어디까지")을 주면:

1. `yt-dlp`로 영어 자막을 받아오고 (한국어 자막도 best-effort로 받음)
2. 텍스트를 fuzzy-match해서 시작/끝 타임스탬프 결정
3. 해당 구간만 다운로드해서 `ffmpeg`로 대표 프레임 추출
4. Pillow로 1080×1080 카드 렌더링 (프레임 + 하단 그라데이션 + 굵은 인용구 + 출처)
5. `caption.md`에 한국어 요약 + 영어 원문 + 출처 + `?t=` 링크 정리

스크립트가 결정론적 작업을 담당하고, "어느 인용구가 가장 좋은가" "어떤 프레임이 보기
좋은가" "한국어 요약의 어조" 같은 *판단*은 Claude와의 대화에서 결정되도록 분리했어요.
인용구 바꿔 다시 렌더하고 싶으면 `render_card.py`만 다시 돌리면 됩니다.

### 설치

프로젝트 스킬로 쓰려면 폴더를 `.claude/skills/`에 복사하면 끝.
유저 스킬로 쓰려면 `~/.claude/skills/`에 복사.

의존성: `yt-dlp`, `ffmpeg`, Python 3.10+, Pillow, 한국어 지원 시스템 폰트 (macOS는 기본 OK).

### 사용 예시

Claude Code에서 그냥 자연어로:

> `<youtube-url>` 에서 "<시작 자막>" 부터 "<끝 자막>"까지 인스타그램 공유용 이미지 만들어줘

자막 텍스트 매칭이 실패하면 상위 후보를 보여주고 다시 묻습니다. 자막이 아예 없는 영상은
`--start-time` / `--end-time`으로 타임스탬프 직접 지정 가능.

### 라이선스

MIT. 자유롭게 쓰고, 고치고, 공유하세요.
