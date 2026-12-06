"""Thin wrappers around ffmpeg/ffprobe, yt-dlp and edge-tts."""
from __future__ import annotations

import asyncio
import hashlib
import json
import shutil
import subprocess
from pathlib import Path
from typing import List, Optional, Sequence


class MediaError(RuntimeError):
    pass


def require_tools() -> None:
    for tool in ("ffmpeg", "ffprobe"):
        if not shutil.which(tool):
            raise MediaError(f"{tool} not found on PATH (install ffmpeg)")


def run(cmd: Sequence[str], *, quiet: bool = True) -> subprocess.CompletedProcess:
    proc = subprocess.run(list(map(str, cmd)), capture_output=True, text=True)
    if proc.returncode != 0:
        tail = "\n".join(proc.stderr.strip().splitlines()[-12:])
        raise MediaError(f"command failed ({cmd[0]}): {tail}")
    return proc


def ffmpeg(args: Sequence[str]) -> None:
    run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", *args])


def probe(path: str | Path) -> dict:
    out = run(["ffprobe", "-v", "error", "-print_format", "json", "-show_format",
               "-show_streams", str(path)]).stdout
    return json.loads(out)


def duration(path: str | Path) -> float:
    info = probe(path)
    value = info.get("format", {}).get("duration")
    if value is None:
        raise MediaError(f"cannot read duration of {path}")
    return float(value)


def has_audio(path: str | Path) -> bool:
    return any(s.get("codec_type") == "audio" for s in probe(path).get("streams", []))


def video_size(path: str | Path) -> tuple:
    for s in probe(path).get("streams", []):
        if s.get("codec_type") == "video":
            return int(s["width"]), int(s["height"])
    raise MediaError(f"no video stream in {path}")


def mean_volume_db(path: str | Path, start: float, length: float) -> Optional[float]:
    """Mean volume (dB) of a window of `path`, or None if it cannot be measured."""
    proc = subprocess.run(["ffmpeg", "-hide_banner", "-ss", f"{start:.3f}", "-t", f"{length:.3f}",
                           "-i", str(path), "-vn", "-af", "volumedetect", "-f", "null", "-"],
                          capture_output=True, text=True)
    import re as _re
    m = _re.search(r"mean_volume:\s*(-?[\d.]+|-inf) dB", proc.stderr)
    if not m or m.group(1) == "-inf":
        return -120.0 if m else None
    return float(m.group(1))


# ---------------------------------------------------------------------------- download

def _cache_key(url: str, start: float, end: float) -> str:
    return hashlib.sha1(f"{url}|{start:.2f}|{end:.2f}".encode()).hexdigest()[:16]


def fetch_source(url: str, start: float, end: float, cache_dir: Path, pad: float = 1.0) -> tuple:
    """Download only the needed window of `url` with yt-dlp.

    Returns (local_path, offset) where `offset` is where `start` sits inside the downloaded
    file (the file starts `pad` seconds early so cuts land cleanly).
    """
    try:
        import yt_dlp
        from yt_dlp.utils import download_range_func
    except ImportError as exc:  # pragma: no cover
        raise MediaError("yt-dlp is not installed (pip install yt-dlp)") from exc

    cache_dir.mkdir(parents=True, exist_ok=True)
    dl_start = max(0.0, start - pad)
    dl_end = end + pad
    key = _cache_key(url, dl_start, dl_end)
    hit = next(iter(cache_dir.glob(f"{key}.*")), None)
    if hit is not None and hit.suffix != ".part":
        return hit, start - dl_start

    def attempt(ranged: bool) -> Optional[Path]:
        opts = {
            "format": "bv*[height<=1080]+ba/b[height<=1080]/b",
            "outtmpl": str(cache_dir / f"{key}.%(ext)s"),
            "merge_output_format": "mp4",
            "quiet": True,
            "no_warnings": True,
            "noprogress": True,
            "noplaylist": True,
        }
        if ranged:
            opts["download_ranges"] = download_range_func(None, [(dl_start, dl_end)])
            opts["force_keyframes_at_cuts"] = True
        with yt_dlp.YoutubeDL(opts) as ydl:
            ydl.download([url])
        return next((p for p in cache_dir.glob(f"{key}.*") if p.suffix != ".part"), None)

    try:
        path = attempt(ranged=True)
        offset = start - dl_start
    except Exception:
        path = None
        offset = start
    if path is None:
        # some sites cannot cut sections; fall back to the full file
        path = attempt(ranged=False)
        offset = start
    if path is None:
        raise MediaError(f"yt-dlp could not download {url}")
    return path, offset


# --------------------------------------------------------------------------------- tts

async def _tts(text: str, voice: str, rate: str, pitch: str, out: str) -> None:
    import edge_tts

    await edge_tts.Communicate(text, voice, rate=rate, pitch=pitch).save(out)


def synthesize(text: str, voice: str, rate: str, pitch: str, cache_dir: Path) -> Path:
    cache_dir.mkdir(parents=True, exist_ok=True)
    key = hashlib.sha1(f"{voice}|{rate}|{pitch}|{text}".encode()).hexdigest()[:16]
    out = cache_dir / f"tts_{key}.mp3"
    if not out.exists():
        asyncio.run(_tts(text, voice, rate, pitch, str(out)))
    return out


# ------------------------------------------------------------------------------- music

def generate_beat(out: Path, seconds: float = 24.0) -> Path:
    """Synthesize a simple original 100 bpm kick + hat + bass pulse (no third-party audio)."""
    kick = "0.9*sin(2*PI*(48+90*exp(-28*mod(t,0.6)))*t)*exp(-7*mod(t,0.6))"
    snare = "0.25*(random(0)*2-1)*exp(-18*mod(t+0.3,0.6))"
    hat = "0.10*(random(1)*2-1)*exp(-60*mod(t,0.3))"
    bass = "0.22*sin(2*PI*55*t)*(0.6+0.4*sin(2*PI*t/2.4))"
    expr = f"{kick}+{snare}+{hat}+{bass}"
    ffmpeg(["-f", "lavfi", "-i", f"aevalsrc='{expr}|{expr}':s=48000:d={seconds}",
            "-c:a", "pcm_s16le", str(out)])
    return out
