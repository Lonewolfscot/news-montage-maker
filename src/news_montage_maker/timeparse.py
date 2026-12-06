"""Parse timestamps such as 95, 95.5, "1:35", "01:35.5" or "1:02:03" into seconds."""
from __future__ import annotations

from typing import Union


def parse_time(value: Union[int, float, str]) -> float:
    if isinstance(value, bool):
        raise ValueError("timestamp cannot be a boolean")
    if isinstance(value, (int, float)):
        seconds = float(value)
    else:
        text = str(value).strip()
        if not text:
            raise ValueError("empty timestamp")
        parts = text.split(":")
        if len(parts) > 3:
            raise ValueError(f"too many ':' in timestamp {text!r}")
        try:
            numbers = [float(p) for p in parts]
        except ValueError as exc:
            raise ValueError(f"not a timestamp: {text!r}") from exc
        seconds = 0.0
        for n in numbers:
            seconds = seconds * 60 + n
    if seconds < 0:
        raise ValueError("timestamp cannot be negative")
    return seconds
