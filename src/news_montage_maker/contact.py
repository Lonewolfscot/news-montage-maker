"""Frame-check contact sheet: stills from each segment of a rendered montage, for QA."""
from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import List, Optional, Tuple

from PIL import Image, ImageDraw

from . import media
from .fonts import load_font


def _stills(video: Path, times: List[float], tmp: Path) -> List[Image.Image]:
    images = []
    for i, t in enumerate(times):
        out = tmp / f"still_{i:03d}.png"
        media.ffmpeg(["-ss", f"{t:.3f}", "-i", str(video), "-frames:v", "1", str(out)])
        images.append(Image.open(out).convert("RGB"))
    return images


def make_contact_sheet(video: str | Path, out: str | Path, timeline: Optional[str | Path] = None,
                       per_segment: int = 3, thumb_w: int = 270, guides: bool = True,
                       font_path: Optional[str] = None) -> Path:
    """One row per segment, `per_segment` stills each (at 15%, 50% and 85% of the segment).

    Red lines mark the top/bottom safe zones where X's player buttons sit, so you can see at a
    glance that captions are not covered or cut off. Without a timeline file, stills are spaced
    evenly across the video.
    """
    video, out = Path(video), Path(out)
    info = media.probe(video)
    vs = next(s for s in info["streams"] if s["codec_type"] == "video")
    vw, vh = int(vs["width"]), int(vs["height"])
    total = float(info["format"]["duration"])
    if timeline is None:
        guess = video.with_suffix(".timeline.json")
        timeline = guess if guess.exists() else None
    meta = json.loads(Path(timeline).read_text()) if timeline else None

    if meta:
        rows = [(f"{s['index']}", s["start"], s["duration"], s.get("caption", ""), s.get("credit", ""))
                for s in meta["segments"]]
        safe_top, safe_bottom = meta.get("safe_top", 300 / 1920), meta.get("safe_bottom", 260 / 1920)
    else:
        n = max(1, round(total / 8))
        step = total / n
        rows = [(str(i + 1), i * step, step, "", "") for i in range(n)]
        safe_top, safe_bottom = 300 / 1920, 260 / 1920

    thumb_h = int(thumb_w * vh / vw)
    label_h = 64
    gap = 12
    cols = per_segment
    sheet_w = gap + cols * (thumb_w + gap) + 260
    sheet_h = gap + len(rows) * (thumb_h + gap)
    sheet = Image.new("RGB", (sheet_w, sheet_h), (18, 18, 18))
    draw = ImageDraw.Draw(sheet)
    small = load_font(15, font_path)
    bold = load_font(20, font_path)

    with tempfile.TemporaryDirectory(prefix="nmm_contact_") as tmpname:
        tmp = Path(tmpname)
        for r, (idx, start, dur, caption, credit) in enumerate(rows):
            fractions = [0.15, 0.5, 0.85][:cols] if cols <= 3 else [(i + 0.5) / cols for i in range(cols)]
            times = [min(total - 0.05, start + dur * f) for f in fractions]
            stills = _stills(video, times, tmp)
            y = gap + r * (thumb_h + gap)
            for c, still in enumerate(stills):
                x = gap + c * (thumb_w + gap)
                sheet.paste(still.resize((thumb_w, thumb_h), Image.LANCZOS), (x, y))
                if guides:
                    for gy in (int(thumb_h * safe_top), int(thumb_h * (1 - safe_bottom))):
                        draw.line([(x, y + gy), (x + thumb_w, y + gy)], fill=(255, 60, 60), width=1)
                draw.text((x + 6, y + thumb_h - 22), f"{times[c]:.1f}s", font=small, fill=(255, 255, 0))
            tx = gap + cols * (thumb_w + gap)
            draw.text((tx, y + 4), f"Segment {idx}", font=bold, fill=(255, 255, 255))
            draw.text((tx, y + 32), f"{start:.1f}s - {start + dur:.1f}s", font=small, fill=(170, 170, 170))
            ty = y + 56
            for text, color in ((caption, (230, 230, 230)), (credit, (140, 200, 255))):
                words, line = text.split(), ""
                for w in words:
                    if small.getlength(f"{line} {w}".strip()) > 240 and line:
                        draw.text((tx, ty), line, font=small, fill=color)
                        ty += 19
                        line = w
                    else:
                        line = f"{line} {w}".strip()
                if line:
                    draw.text((tx, ty), line, font=small, fill=color)
                    ty += 25

    out.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out, quality=88)
    return out
