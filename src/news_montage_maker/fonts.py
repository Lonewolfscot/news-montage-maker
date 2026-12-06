"""Find a bold sans font for burned-in text."""
from __future__ import annotations

import os
from typing import Optional

from PIL import ImageFont

_BOLD_CANDIDATES = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "/usr/share/fonts/liberation/LiberationSans-Bold.ttf",
    "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf",
    "/Library/Fonts/Arial Bold.ttf",
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    "/System/Library/Fonts/Helvetica.ttc",
    "C:\\Windows\\Fonts\\arialbd.ttf",
    "C:\\Windows\\Fonts\\segoeuib.ttf",
]


def find_font_path(explicit: Optional[str] = None) -> Optional[str]:
    if explicit:
        if not os.path.exists(explicit):
            raise FileNotFoundError(f"font not found: {explicit}")
        return explicit
    for path in _BOLD_CANDIDATES:
        if os.path.exists(path):
            return path
    return None


def load_font(size: int, explicit: Optional[str] = None) -> ImageFont.FreeTypeFont:
    path = find_font_path(explicit)
    if path:
        return ImageFont.truetype(path, size)
    # Pillow >= 10.1 ships a scalable fallback font.
    return ImageFont.load_default(size=size)
