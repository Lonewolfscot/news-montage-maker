"""Caption + credit layout and rendering.

Everything is sized relative to the output frame, so the same script looks the same at
720x1280 and 1080x1920. Text is drawn with Pillow into one transparent PNG per segment, which
ffmpeg overlays on the video.

Layout rules (what Scott's X posts actually need):
* large type: font size is 8% of frame width (about 86 px on a 1080 px wide frame);
* wrapped to at most 3 lines, with side margins (the font shrinks if text will not fit);
* kept clear of X's player buttons: nothing inside the top `safe_top` or bottom `safe_bottom` band;
* the credit sits in the opposite band from the caption by default.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable, List, Optional, Tuple

from PIL import Image, ImageDraw

from .fonts import load_font
from .pronounce import _EMOJI

Measure = Callable[[str], float]


def clean_caption(text: str) -> str:
    """Strip emoji (common fonts cannot draw them) and normalize whitespace."""
    return re.sub(r"\s+", " ", _EMOJI.sub("", text)).strip()


def wrap_text(text: str, measure: Measure, max_width: float) -> List[str]:
    """Greedy word wrap. A single word wider than `max_width` is placed on its own line."""
    words = text.split()
    lines: List[str] = []
    current = ""
    for word in words:
        trial = word if not current else f"{current} {word}"
        if current and measure(trial) > max_width:
            lines.append(current)
            current = word
        else:
            current = trial
    if current:
        lines.append(current)
    return lines


def fit_caption(
    text: str,
    make_measure: Callable[[int], Measure],
    base_size: int,
    max_width: float,
    max_lines: int = 3,
    min_scale: float = 0.6,
) -> Tuple[List[str], int]:
    """Wrap `text` to at most `max_lines`, shrinking the font in 4% steps if needed.

    Returns (lines, font_size). If the text still cannot fit at the minimum size, the lines
    are returned as wrapped (the caller may warn), so nothing is silently dropped.
    """
    size = base_size
    min_size = max(8, int(base_size * min_scale))
    lines = wrap_text(text, make_measure(size), max_width)
    while len(lines) > max_lines and size > min_size:
        size = max(min_size, int(size * 0.96))
        lines = wrap_text(text, make_measure(size), max_width)
    return lines, size


@dataclass
class CaptionLayout:
    caption_lines: List[str]
    caption_size: int
    caption_box: Optional[Tuple[int, int, int, int]]  # x0, y0, x1, y1
    credit_text: str
    credit_size: int
    credit_box: Optional[Tuple[int, int, int, int]]
    warnings: List[str]


def _line_height(size: int) -> int:
    return int(size * 1.22)


def layout(
    caption: str,
    credit: str,
    width: int,
    height: int,
    *,
    position: str = "top",
    caption_y: Optional[float] = None,
    font_scale: float = 0.08,
    credit_scale: float = 0.04,
    max_lines: int = 3,
    side_margin: float = 0.07,
    safe_top: float = 300 / 1920,
    safe_bottom: float = 260 / 1920,
    credit_position: str = "auto",
    font_path: Optional[str] = None,
) -> CaptionLayout:
    warnings: List[str] = []
    pad = int(width * 0.03)
    margin = int(width * side_margin)
    max_text_w = width - 2 * margin - 2 * pad
    top_limit = int(height * safe_top)
    bottom_limit = int(height * (1 - safe_bottom))

    def make_measure(size: int) -> Measure:
        font = load_font(size, font_path)
        return lambda s: font.getlength(s)

    caption = clean_caption(caption)
    cap_lines: List[str] = []
    cap_size = int(width * font_scale)
    cap_box = None
    if caption:
        cap_lines, cap_size = fit_caption(caption, make_measure, cap_size, max_text_w, max_lines)
        if len(cap_lines) > max_lines:
            warnings.append(f"caption needs {len(cap_lines)} lines (max {max_lines}); shorten it")
        lh = _line_height(cap_size)
        box_h = lh * len(cap_lines) + 2 * pad
        measure = make_measure(cap_size)
        text_w = max(measure(line) for line in cap_lines)
        box_w = min(width - 2 * margin, int(text_w + 2 * pad))
        x0 = (width - box_w) // 2
        if caption_y is not None:
            y0 = int(height * caption_y)
        elif position == "top":
            y0 = top_limit + int(height * 0.01)
        elif position == "bottom":
            y0 = bottom_limit - box_h
        else:
            y0 = (height - box_h) // 2
        cap_box = (x0, y0, x0 + box_w, y0 + box_h)
        if cap_box[1] < top_limit or cap_box[3] > bottom_limit:
            warnings.append("caption overlaps X's player-button safe zone")
        if cap_box[0] < 0 or cap_box[2] > width:
            warnings.append("caption box is wider than the frame")

    credit_text = ""
    credit_size = int(width * credit_scale)
    credit_box = None
    credit = re.sub(r"\s+", " ", credit).strip()
    if credit:
        credit_text = credit if credit.lower().startswith("credit") else f"Credit: {credit}"
        measure = make_measure(credit_size)
        # a long credit shrinks to fit on one line, then truncates with an ellipsis
        while measure(credit_text) > width - 2 * margin - 2 * pad and credit_size > int(width * 0.024):
            credit_size = int(credit_size * 0.96)
            measure = make_measure(credit_size)
        while measure(credit_text) > width - 2 * margin - 2 * pad and len(credit_text) > 4:
            credit_text = credit_text[:-2].rstrip() + "…"
        c_w = int(measure(credit_text) + 2 * pad)
        c_h = _line_height(credit_size) + pad
        cx0 = (width - c_w) // 2
        where = credit_position
        if where == "auto":
            where = "bottom" if position == "top" else "top"
        if where == "top":
            cy0 = top_limit + int(height * 0.01)
        else:
            cy0 = bottom_limit - c_h
        credit_box = (cx0, cy0, cx0 + c_w, cy0 + c_h)

    return CaptionLayout(cap_lines, cap_size, cap_box, credit_text, credit_size, credit_box, warnings)


def render_overlay(
    caption: str,
    credit: str,
    width: int,
    height: int,
    out_path: str,
    font_path: Optional[str] = None,
    **layout_kwargs,
) -> CaptionLayout:
    """Draw the caption and credit onto a transparent full-frame PNG."""
    lay = layout(caption, credit, width, height, font_path=font_path, **layout_kwargs)
    img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    radius = int(width * 0.025)

    if lay.caption_box:
        draw.rounded_rectangle(lay.caption_box, radius=radius, fill=(0, 0, 0, 165))
        font = load_font(lay.caption_size, font_path)
        lh = _line_height(lay.caption_size)
        pad = int(width * 0.03)
        y = lay.caption_box[1] + pad
        for line in lay.caption_lines:
            w = font.getlength(line)
            x = (width - w) / 2
            draw.text((x, y + (lh - lay.caption_size) / 2 - lay.caption_size * 0.05), line,
                      font=font, fill=(255, 255, 255, 255),
                      stroke_width=max(1, lay.caption_size // 28), stroke_fill=(0, 0, 0, 255))
            y += lh

    if lay.credit_box:
        draw.rounded_rectangle(lay.credit_box, radius=radius // 2, fill=(0, 0, 0, 150))
        font = load_font(lay.credit_size, font_path)
        w = font.getlength(lay.credit_text)
        pad = int(width * 0.03)
        draw.text(((width - w) / 2, lay.credit_box[1] + pad / 2 - lay.credit_size * 0.02),
                  lay.credit_text, font=font, fill=(235, 235, 235, 255))

    img.save(out_path)
    return lay
