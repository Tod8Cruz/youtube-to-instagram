#!/usr/bin/env python3
"""
Render a 1080x1080 Instagram card: a video frame + overlaid English quote.

Usage:
    python3 render_card.py \\
        --frame  path/to/frame.jpg \\
        --quote  "Mission statement is not the mission." \\
        --attribution "Channel · Talk Title" \\
        --output path/to/card.png

Or, for a frameless quote card:
    python3 render_card.py --quote-only --quote "..." --attribution "..." --output card.png

Pillow is the only Python dependency.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


CANVAS = 1080
DEFAULT_FONT_CANDIDATES = [
    # macOS — supports Korean + Latin
    "/System/Library/Fonts/AppleSDGothicNeo.ttc",
    "/Library/Fonts/Arial Unicode.ttf",
    "/System/Library/Fonts/Helvetica.ttc",
    # Common Linux fallbacks
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
]


def load_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    """Load a TrueType font that can handle Korean + Latin. Errors clearly if none found."""
    last_err: Exception | None = None
    for candidate in DEFAULT_FONT_CANDIDATES:
        p = Path(candidate)
        if not p.exists():
            continue
        try:
            # TTC font collections: try the bold face index when bold requested.
            if p.suffix.lower() == ".ttc":
                idx = 1 if bold else 0
                return ImageFont.truetype(str(p), size=size, index=idx)
            return ImageFont.truetype(str(p), size=size)
        except Exception as e:  # noqa: BLE001
            last_err = e
            continue
    raise SystemExit(
        "No usable TrueType font found. Install a system font like AppleSDGothicNeo (macOS) "
        f"or DejaVuSans (Linux). Last error: {last_err}"
    )


def square_crop_resize(img: Image.Image, size: int = CANVAS) -> Image.Image:
    """Center-crop to 1:1 and resize to `size`."""
    w, h = img.size
    side = min(w, h)
    left = (w - side) // 2
    top = (h - side) // 2
    img = img.crop((left, top, left + side, top + side))
    return img.resize((size, size), Image.Resampling.LANCZOS)


def wrap_to_width(text: str, font: ImageFont.FreeTypeFont, max_width: int, draw: ImageDraw.ImageDraw) -> list[str]:
    """Greedy word-wrap so each line fits within max_width px."""
    words = text.split()
    if not words:
        return []
    lines: list[str] = []
    current = words[0]
    for word in words[1:]:
        trial = current + " " + word
        width = draw.textlength(trial, font=font)
        if width <= max_width:
            current = trial
        else:
            lines.append(current)
            current = word
    lines.append(current)
    return lines


def line_height(font: ImageFont.FreeTypeFont) -> int:
    ascent, descent = font.getmetrics()
    return int((ascent + descent) * 1.18)


def fit_quote(
    draw: ImageDraw.ImageDraw,
    quote: str,
    max_width: int,
    max_height: int,
    start_size: int = 54,
    min_size: int = 30,
    bold: bool = True,
) -> tuple[ImageFont.FreeTypeFont, list[str]]:
    """Pick the largest font size for which the text fits in (max_width × max_height)."""
    size = start_size
    while size >= min_size:
        font = load_font(size, bold=bold)
        lines = wrap_to_width(quote, font, max_width, draw)
        total_h = line_height(font) * len(lines)
        if total_h <= max_height:
            return font, lines
        size -= 3
    # Final fallback at min_size — accept overflow.
    font = load_font(min_size, bold=bold)
    return font, wrap_to_width(quote, font, max_width, draw)


def draw_gradient_overlay(img: Image.Image, top_alpha: int = 0, bot_alpha: int = 220) -> Image.Image:
    """Composite a black bottom-to-top gradient onto the image (for legibility)."""
    overlay = Image.new("RGBA", img.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    h = img.size[1]
    # Gradient spans the bottom 60% of the image
    grad_start = int(h * 0.40)
    span = h - grad_start
    for y in range(grad_start, h):
        t = (y - grad_start) / span
        a = int(top_alpha + (bot_alpha - top_alpha) * (t ** 1.3))
        draw.line([(0, y), (img.size[0], y)], fill=(0, 0, 0, a))
    base = img.convert("RGBA")
    return Image.alpha_composite(base, overlay)


def _draw_block(
    draw: ImageDraw.ImageDraw,
    lines: list[str],
    font: ImageFont.FreeTypeFont,
    top_y: int,
    fill: tuple[int, int, int, int],
    shadow_alpha: int = 180,
) -> int:
    """Draw a centered, line-wrapped text block starting at `top_y`. Returns next free y."""
    lh = line_height(font)
    for i, line in enumerate(lines):
        w = draw.textlength(line, font=font)
        x = (CANVAS - w) / 2
        y = top_y + i * lh
        draw.text((x + 2, y + 2), line, font=font, fill=(0, 0, 0, shadow_alpha))
        draw.text((x, y), line, font=font, fill=fill)
    return top_y + lh * len(lines)


def render_card(
    frame_path: Path | None,
    quote: str,
    quote_ko: str | None,
    attribution: str | None,
    output_path: Path,
    quote_only: bool,
) -> None:
    if quote_only or frame_path is None:
        canvas = Image.new("RGB", (CANVAS, CANVAS), color=(18, 18, 22)).convert("RGBA")
    else:
        if not frame_path.exists():
            raise SystemExit(f"frame not found: {frame_path}")
        frame = Image.open(frame_path).convert("RGB")
        squared = square_crop_resize(frame, CANVAS)
        # Slightly stronger/taller gradient since we now have a 2-line text stack.
        canvas = draw_gradient_overlay(squared, top_alpha=24, bot_alpha=240)

    draw = ImageDraw.Draw(canvas)

    margin_x = 80
    text_width = CANVAS - 2 * margin_x
    bottom_margin = 70
    gap_quote_to_ko = 28
    gap_ko_to_attr = 24
    gap_quote_to_attr = 28  # used when no KO line

    # Attribution sits at the bottom (smallest, faintest).
    has_attr = bool(attribution)
    attr_font = load_font(24, bold=False) if has_attr else None
    attr_height = line_height(attr_font) if attr_font else 0

    # Build the stack bottom-up: attribution → korean → english quote.
    # We compute each block's final y so the whole stack hugs the bottom edge.
    cursor_bottom = CANVAS - bottom_margin

    if has_attr and attr_font is not None and attribution is not None:
        attr_lines_all = wrap_to_width(attribution, attr_font, text_width, draw)
        attr_line = attr_lines_all[0] if attr_lines_all else ""
        if len(attr_lines_all) > 1:
            attr_line = attr_line.rstrip() + " …"
        attr_top = cursor_bottom - attr_height
        cursor_bottom = attr_top - (gap_ko_to_attr if quote_ko else gap_quote_to_attr)
    else:
        attr_line = None
        attr_top = 0

    # Vertical zone available for the quote+translation block, top half off-limits.
    stack_top_limit = int(CANVAS * 0.30)
    stack_available_h = cursor_bottom - stack_top_limit

    ko_font = None
    ko_lines: list[str] = []
    ko_height = 0
    if quote_ko:
        # Korean translation: smaller, regular weight, lighter color.
        # Reserve at most ~45% of the stack zone so the English quote stays primary.
        ko_max_h = int(stack_available_h * 0.45)
        ko_font, ko_lines = fit_quote(
            draw, quote_ko, text_width, ko_max_h,
            start_size=38, min_size=26, bold=False,
        )
        ko_height = line_height(ko_font) * len(ko_lines)

    quote_max_h = stack_available_h - (ko_height + gap_quote_to_ko if quote_ko else 0)
    quote_font, quote_lines = fit_quote(
        draw, quote, text_width, max(quote_max_h, 100),
        start_size=52, min_size=30, bold=True,
    )
    quote_height = line_height(quote_font) * len(quote_lines)

    # Layout y positions, anchored to cursor_bottom.
    if quote_ko and ko_font is not None:
        ko_top = cursor_bottom - ko_height
        quote_top = ko_top - gap_quote_to_ko - quote_height
    else:
        quote_top = cursor_bottom - quote_height
        ko_top = None

    _draw_block(draw, quote_lines, quote_font, quote_top, fill=(255, 255, 255, 255))
    if ko_top is not None and ko_font is not None:
        _draw_block(draw, ko_lines, ko_font, ko_top, fill=(225, 225, 232, 255), shadow_alpha=150)
    if attr_line and attr_font is not None:
        w = draw.textlength(attr_line, font=attr_font)
        x = (CANVAS - w) / 2
        draw.text((x + 1, attr_top + 1), attr_line, font=attr_font, fill=(0, 0, 0, 160))
        draw.text((x, attr_top), attr_line, font=attr_font, fill=(210, 210, 218, 255))

    output_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.convert("RGB").save(output_path, format="PNG", optimize=True)
    print(str(output_path))


def main() -> None:
    ap = argparse.ArgumentParser(description="Render a 1080x1080 IG quote card from a video frame.")
    ap.add_argument("--frame", type=Path, help="Path to source frame image")
    ap.add_argument("--quote", required=True, help="Primary quote (typically the original language)")
    ap.add_argument("--quote-ko", help="Optional Korean translation, rendered smaller below the primary quote")
    ap.add_argument("--attribution", help="Optional small attribution line (channel · title); keep in English")
    ap.add_argument("--output", type=Path, required=True, help="Output PNG path")
    ap.add_argument("--quote-only", action="store_true",
                    help="Skip the frame and render a solid-background quote card")
    args = ap.parse_args()

    if not args.quote_only and not args.frame:
        raise SystemExit("Provide --frame (or --quote-only)")

    render_card(
        frame_path=args.frame,
        quote=args.quote,
        quote_ko=args.quote_ko,
        attribution=args.attribution,
        output_path=args.output,
        quote_only=args.quote_only,
    )


if __name__ == "__main__":
    main()
