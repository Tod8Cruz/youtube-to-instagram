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
    start_size: int = 70,
    min_size: int = 36,
) -> tuple[ImageFont.FreeTypeFont, list[str]]:
    """Pick the largest font size for which the quote fits in (max_width × max_height)."""
    size = start_size
    while size >= min_size:
        font = load_font(size, bold=True)
        lines = wrap_to_width(quote, font, max_width, draw)
        total_h = line_height(font) * len(lines)
        if total_h <= max_height:
            return font, lines
        size -= 4
    # Final fallback at min_size — accept overflow.
    font = load_font(min_size, bold=True)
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


def render_card(
    frame_path: Path | None,
    quote: str,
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
        # Gentle blur on the upper portion gives the type more breathing room.
        squared = square_crop_resize(frame, CANVAS)
        canvas = draw_gradient_overlay(squared, top_alpha=20, bot_alpha=235)

    draw = ImageDraw.Draw(canvas)

    margin_x = 80
    text_width = CANVAS - 2 * margin_x

    has_attr = bool(attribution)
    attr_font = load_font(28, bold=False) if has_attr else None
    attr_height = line_height(attr_font) if attr_font else 0

    # Reserve vertical space for quote in lower half / two-thirds.
    quote_top_limit = int(CANVAS * 0.32)
    quote_bottom_limit = CANVAS - 90 - (attr_height + 24 if has_attr else 0)
    available_h = quote_bottom_limit - quote_top_limit

    font, lines = fit_quote(draw, quote, text_width, available_h)
    lh = line_height(font)
    total_text_h = lh * len(lines)

    # Anchor the block to the bottom of its available zone.
    y0 = quote_bottom_limit - total_text_h
    for i, line in enumerate(lines):
        w = draw.textlength(line, font=font)
        x = (CANVAS - w) / 2
        y = y0 + i * lh
        # Subtle drop shadow for extra legibility on busy frames.
        draw.text((x + 2, y + 2), line, font=font, fill=(0, 0, 0, 180))
        draw.text((x, y), line, font=font, fill=(255, 255, 255, 255))

    if has_attr and attr_font is not None and attribution is not None:
        # Truncate attribution if longer than canvas
        attr_lines = wrap_to_width(attribution, attr_font, text_width, draw)
        if attr_lines:
            attr_line = attr_lines[0]
            if len(attr_lines) > 1:
                attr_line = attr_line.rstrip() + " …"
            w = draw.textlength(attr_line, font=attr_font)
            x = (CANVAS - w) / 2
            y = quote_bottom_limit + 24
            draw.text((x + 1, y + 1), attr_line, font=attr_font, fill=(0, 0, 0, 160))
            draw.text((x, y), attr_line, font=attr_font, fill=(235, 235, 240, 255))

    output_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.convert("RGB").save(output_path, format="PNG", optimize=True)
    print(str(output_path))


def main() -> None:
    ap = argparse.ArgumentParser(description="Render a 1080x1080 IG quote card from a video frame.")
    ap.add_argument("--frame", type=Path, help="Path to source frame image")
    ap.add_argument("--quote", required=True, help="English quote to overlay")
    ap.add_argument("--attribution", help="Optional small attribution line (channel · title)")
    ap.add_argument("--output", type=Path, required=True, help="Output PNG path")
    ap.add_argument("--quote-only", action="store_true",
                    help="Skip the frame and render a solid-background quote card")
    args = ap.parse_args()

    if not args.quote_only and not args.frame:
        raise SystemExit("Provide --frame (or --quote-only)")

    render_card(
        frame_path=args.frame,
        quote=args.quote,
        attribution=args.attribution,
        output_path=args.output,
        quote_only=args.quote_only,
    )


if __name__ == "__main__":
    main()
