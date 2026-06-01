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


# YouTube-caption-style background: a translucent box sits *directly behind each
# text line only* (sized to that line's width), instead of darkening the whole
# lower half of the image. This keeps the underlying frame visible.
CAPTION_BG = (0, 0, 0, 170)


def _line_geoms(
    draw: ImageDraw.ImageDraw,
    lines: list[str],
    font: ImageFont.FreeTypeFont,
    top_y: int,
) -> list[tuple[str, float, int]]:
    """Return (line, x, y) for each centered line starting at top_y."""
    lh = line_height(font)
    geoms: list[tuple[str, float, int]] = []
    for i, line in enumerate(lines):
        w = draw.textlength(line, font=font)
        x = (CANVAS - w) / 2
        y = top_y + i * lh
        geoms.append((line, x, y))
    return geoms


def _draw_caption_boxes(
    box_draw: ImageDraw.ImageDraw,
    measure_draw: ImageDraw.ImageDraw,
    lines: list[str],
    font: ImageFont.FreeTypeFont,
    top_y: int,
    fill: tuple[int, int, int, int] = CAPTION_BG,
    pad_x: int = 24,
    pad_y: int = 10,
    radius: int = 14,
) -> None:
    """Paint a per-line rounded background box hugging each line's text (YouTube-style)."""
    ascent, descent = font.getmetrics()
    glyph_h = ascent + descent
    for line, x, y in _line_geoms(measure_draw, lines, font, top_y):
        if not line.strip():
            continue
        w = measure_draw.textlength(line, font=font)
        box_draw.rounded_rectangle(
            (x - pad_x, y - pad_y, x + w + pad_x, y + glyph_h + pad_y),
            radius=radius,
            fill=fill,
        )


def _draw_block(
    draw: ImageDraw.ImageDraw,
    lines: list[str],
    font: ImageFont.FreeTypeFont,
    top_y: int,
    fill: tuple[int, int, int, int],
    shadow_alpha: int = 0,
) -> int:
    """Draw a centered, line-wrapped text block starting at `top_y`. Returns next free y.

    With per-line caption boxes behind the text, a drop shadow is unnecessary, so
    shadow_alpha defaults to 0 (off). Pass a positive value to re-enable it.
    """
    lh = line_height(font)
    for line, x, y in _line_geoms(draw, lines, font, top_y):
        if shadow_alpha > 0:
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
        # Solid-background card: text reads fine on the dark fill, no caption boxes.
        canvas = Image.new("RGB", (CANVAS, CANVAS), color=(18, 18, 22)).convert("RGBA")
        use_boxes = False
    else:
        if not frame_path.exists():
            raise SystemExit(f"frame not found: {frame_path}")
        frame = Image.open(frame_path).convert("RGB")
        # Keep the frame fully visible — legibility comes from per-line caption
        # boxes drawn directly behind the text, not a half-image gradient.
        canvas = square_crop_resize(frame, CANVAS).convert("RGBA")
        use_boxes = True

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

    # Pass 1 — paint translucent caption boxes behind each line on a separate
    # RGBA layer, then composite so the alpha actually blends with the frame.
    if use_boxes:
        box_overlay = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
        box_draw = ImageDraw.Draw(box_overlay)
        _draw_caption_boxes(box_draw, draw, quote_lines, quote_font, quote_top)
        if ko_top is not None and ko_font is not None:
            _draw_caption_boxes(box_draw, draw, ko_lines, ko_font, ko_top)
        if attr_line and attr_font is not None:
            _draw_caption_boxes(
                box_draw, draw, [attr_line], attr_font, attr_top,
                pad_x=18, pad_y=7, radius=10,
            )
        canvas = Image.alpha_composite(canvas, box_overlay)
        draw = ImageDraw.Draw(canvas)

    # Pass 2 — draw the text on top of the boxes.
    _draw_block(draw, quote_lines, quote_font, quote_top, fill=(255, 255, 255, 255))
    if ko_top is not None and ko_font is not None:
        _draw_block(draw, ko_lines, ko_font, ko_top, fill=(228, 228, 235, 255))
    if attr_line and attr_font is not None:
        w = draw.textlength(attr_line, font=attr_font)
        x = (CANVAS - w) / 2
        draw.text((x, attr_top), attr_line, font=attr_font, fill=(214, 214, 222, 255))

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
