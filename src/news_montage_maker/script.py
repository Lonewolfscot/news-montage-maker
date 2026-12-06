"""Load and validate a montage script (YAML or JSON)."""
from __future__ import annotations

import datetime as _dt
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

import yaml

from .pronounce import DEFAULT_PRONUNCIATIONS
from .timeparse import parse_time


class ScriptError(ValueError):
    """Raised when a montage script is invalid."""


@dataclass
class Style:
    """Visual / audio style knobs. Every field can be set under `style:` in the script."""

    voice: str = "en-US-ChristopherNeural"
    rate: str = "-3%"
    pitch: str = "+0Hz"
    caption_position: str = "top"          # top | middle | bottom
    caption_y: Optional[float] = None      # optional override: caption box top, as a fraction of height
    caption_font_scale: float = 0.08       # font size as a fraction of frame width (86 px at 1080 wide)
    caption_max_lines: int = 3
    caption_side_margin: float = 0.07      # fraction of frame width kept clear on each side
    safe_top: float = 300 / 1920           # keep clear of X's top player buttons
    safe_bottom: float = 260 / 1920        # keep clear of X's bottom player controls
    credit_position: str = "auto"          # auto (opposite of captions) | top | bottom
    credit_font_scale: float = 0.04
    font: Optional[str] = None             # path to a .ttf/.otf; default searches common system fonts
    beat: str = "generate"                 # "generate" | "none" | path to a music file
    music_duck_db: float = 17.0            # beat sits this many dB under voice (16-19 works well)
    music_open_db: float = 6.0             # beat level under silent stretches (dB below the voice level)
    target_lufs: float = -16.0
    fps: int = 30


@dataclass
class Segment:
    index: int
    source: str                      # URL or local path
    start: float
    end: float
    narration: str = ""
    caption: str = ""
    credit: str = ""
    keep_audio: bool = False
    original_gain_db: float = 0.0
    x_offset: float = 0.0            # -1 = left edge, 0 = center, +1 = right edge
    y_offset: float = 0.0            # -1 = top edge, 0 = center, +1 = bottom edge
    caption_position: Optional[str] = None

    @property
    def clip_duration(self) -> float:
        return self.end - self.start


@dataclass
class Script:
    title: str
    date: Optional[_dt.date]
    open: str = ""                   # spoken opener, e.g. "Space X News"; date is appended without the year
    segments: List[Segment] = field(default_factory=list)
    style: Style = field(default_factory=Style)
    pronunciations: Dict[str, str] = field(default_factory=dict)
    post: Dict[str, Any] = field(default_factory=dict)
    base_dir: Path = Path(".")

    def all_pronunciations(self) -> Dict[str, str]:
        merged = dict(DEFAULT_PRONUNCIATIONS)
        merged.update(self.pronunciations)
        return merged


def _as_float(value: Any, field_name: str, seg_no: int) -> float:
    try:
        return parse_time(value)
    except ValueError as exc:
        raise ScriptError(f"segment {seg_no}: bad {field_name!r}: {exc}") from exc


def parse_script(data: Dict[str, Any], base_dir: Path = Path(".")) -> Script:
    if not isinstance(data, dict):
        raise ScriptError("script must be a mapping at the top level")
    if not data.get("segments"):
        raise ScriptError("script needs a non-empty `segments:` list")

    date_val = data.get("date")
    date: Optional[_dt.date] = None
    if isinstance(date_val, _dt.datetime):
        date = date_val.date()
    elif isinstance(date_val, _dt.date):
        date = date_val
    elif isinstance(date_val, str) and date_val.strip():
        try:
            date = _dt.date.fromisoformat(date_val.strip())
        except ValueError as exc:
            raise ScriptError("`date` must look like 2026-12-05") from exc

    style = Style()
    for key, value in (data.get("style") or {}).items():
        if not hasattr(style, key):
            raise ScriptError(f"unknown style option: {key!r}")
        setattr(style, key, value)
    if style.caption_position not in ("top", "middle", "bottom"):
        raise ScriptError("style.caption_position must be top, middle or bottom")
    if style.credit_position not in ("auto", "top", "bottom"):
        raise ScriptError("style.credit_position must be auto, top or bottom")
    if not 0 <= style.music_duck_db <= 40:
        raise ScriptError("style.music_duck_db should be between 0 and 40")

    segments: List[Segment] = []
    for i, raw in enumerate(data["segments"], start=1):
        if not isinstance(raw, dict) or not raw.get("source"):
            raise ScriptError(f"segment {i}: needs a `source` (URL or file path)")
        start = _as_float(raw.get("start", 0), "start", i)
        if "end" in raw:
            end = _as_float(raw["end"], "end", i)
        elif "duration" in raw:
            end = start + _as_float(raw["duration"], "duration", i)
        else:
            raise ScriptError(f"segment {i}: needs `end` or `duration`")
        if end <= start:
            raise ScriptError(f"segment {i}: `end` must be after `start`")
        pos = raw.get("caption_position")
        if pos is not None and pos not in ("top", "middle", "bottom"):
            raise ScriptError(f"segment {i}: caption_position must be top, middle or bottom")
        for off in ("x_offset", "y_offset"):
            if not -1.0 <= float(raw.get(off, 0.0)) <= 1.0:
                raise ScriptError(f"segment {i}: {off} must be between -1 and 1")
        segments.append(
            Segment(
                index=i,
                source=str(raw["source"]),
                start=start,
                end=end,
                narration=str(raw.get("narration") or "").strip(),
                caption=str(raw.get("caption") or "").strip(),
                credit=str(raw.get("credit") or "").strip(),
                keep_audio=bool(raw.get("keep_audio", False)),
                original_gain_db=float(raw.get("original_gain_db", 0.0)),
                x_offset=float(raw.get("x_offset", 0.0)),
                y_offset=float(raw.get("y_offset", 0.0)),
                caption_position=pos,
            )
        )

    return Script(
        title=str(data.get("title") or "Untitled montage"),
        date=date,
        open=str(data.get("open") or "").strip(),
        segments=segments,
        style=style,
        pronunciations={str(k): str(v) for k, v in (data.get("pronunciations") or {}).items()},
        post=dict(data.get("post") or {}),
        base_dir=Path(base_dir),
    )


def load_script(path: str | Path) -> Script:
    path = Path(path)
    text = path.read_text(encoding="utf-8")
    if path.suffix.lower() == ".json":
        data = json.loads(text)
    else:
        data = yaml.safe_load(text)
    return parse_script(data, base_dir=path.parent.resolve())


def is_url(source: str) -> bool:
    return bool(re.match(r"^https?://", source.strip(), re.I))


def slugify(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return slug or "montage"
