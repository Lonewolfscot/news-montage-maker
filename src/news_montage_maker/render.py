"""The render pipeline: script -> segments -> mix -> size-targeted H.264 file."""
from __future__ import annotations

import json
import math
import shutil
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

from . import captions, media
from .pronounce import apply_pronunciations, clean_for_speech
from .script import Script, Segment, is_url, slugify
from .spoken import spoken_date

SIZES = {"720x1280": (720, 1280), "1080x1920": (1080, 1920)}
TAIL_PAD = 0.35        # seconds of air after narration ends
AUDIO_RATE = 48000


@dataclass
class SegmentPlan:
    segment: Segment
    source_path: Path = Path()
    offset: float = 0.0
    narration_path: Optional[Path] = None
    narration_text: str = ""
    duration: float = 0.0
    has_voice: bool = False
    t0: float = 0.0
    video_path: Path = Path()


@dataclass
class RenderResult:
    output: Path
    timeline: Path
    duration: float
    size_bytes: int
    width: int
    height: int
    warnings: List[str] = field(default_factory=list)


def parse_size(text: str) -> Tuple[int, int]:
    if text in SIZES:
        return SIZES[text]
    try:
        w, h = text.lower().split("x")
        w, h = int(w), int(h)
    except ValueError as exc:
        raise ValueError(f"bad size {text!r}; use 720x1280 or 1080x1920") from exc
    if w % 2 or h % 2:
        raise ValueError("width and height must be even")
    return w, h


def narration_text(script: Script, seg: Segment) -> str:
    """Words the narrator reads for a segment (opener + date go on the first segment)."""
    parts: List[str] = []
    if seg.index == 1 and script.open:
        parts.append(script.open.rstrip(".") + ".")
        if script.date:
            parts.append(spoken_date(script.date) + ".")
    if seg.narration:
        parts.append(seg.narration)
    text = " ".join(parts)
    return clean_for_speech(apply_pronunciations(text, script.all_pronunciations()))


def crop_filter(width: int, height: int, x_off: float, y_off: float, fps: int) -> str:
    """Scale to cover the frame, then crop: no letterbox, no blurred bars."""
    x = f"(iw-{width})*{0.5 + 0.5 * x_off:.4f}"
    y = f"(ih-{height})*{0.5 + 0.5 * y_off:.4f}"
    return (f"scale={width}:{height}:force_original_aspect_ratio=increase:flags=lanczos,"
            f"crop={width}:{height}:{x}:{y},setsar=1,fps={fps}")


def music_volume_expr(plans: List[SegmentPlan], duck_db: float, open_db: float) -> str:
    """ffmpeg volume expression: beat `duck_db` under voiced stretches, `open_db` under silence."""
    duck = 10 ** (-duck_db / 20)
    open_ = 10 ** (-open_db / 20)
    expr = f"{open_:.5f}"
    for p in reversed(plans):
        if p.has_voice:
            expr = f"if(between(t,{p.t0:.3f},{p.t0 + p.duration:.3f}),{duck:.5f},{expr})"
    return expr


def encode_to_target(src_video: Path, audio_filter: Optional[str], music: Optional[Path],
                     total: float, out: Path, max_mb: float, workdir: Path,
                     log: Callable[[str], None] = print) -> None:
    """Final encode: mix audio, loudnorm, H.264/AAC, shrinking until under `max_mb`."""
    audio_bitrate_k = 128
    limit = max_mb * 1024 * 1024 * 0.97
    inputs = ["-i", str(src_video)]
    if music is not None:
        inputs += ["-stream_loop", "-1", "-i", str(music)]
    base = [*inputs]
    if audio_filter:
        base += ["-filter_complex", audio_filter, "-map", "0:v", "-map", "[aout]"]
    else:
        base += ["-map", "0:v", "-map", "0:a"]
    base += ["-t", f"{total:.3f}", "-c:a", "aac", "-b:a", f"{audio_bitrate_k}k", "-ar", str(AUDIO_RATE),
             "-ac", "2", "-c:v", "libx264", "-preset", "slow", "-pix_fmt", "yuv420p",
             "-profile:v", "high", "-movflags", "+faststart"]

    # pass 1: quality-based
    media.ffmpeg([*base, "-crf", "23", "-maxrate", "6M", "-bufsize", "12M", str(out)])
    size = out.stat().st_size
    log(f"  first encode: {size / 1e6:.1f} MB")
    video_k = int((limit * 8 / total) / 1000 - audio_bitrate_k)
    tries = 0
    while size > limit and tries < 4:
        video_k = int(video_k * 0.85) if tries else max(150, video_k)
        log(f"  over {max_mb:g} MB; re-encoding at {video_k} kbps")
        media.ffmpeg([*base, "-b:v", f"{video_k}k", "-maxrate", f"{int(video_k * 1.4)}k",
                      "-bufsize", f"{int(video_k * 2.5)}k", str(out)])
        size = out.stat().st_size
        tries += 1
    if size > limit:
        raise media.MediaError(f"could not get under {max_mb:g} MB (got {size / 1e6:.1f} MB)")


def render(script: Script, out_dir: Path, *, size: str = "720x1280", max_mb: float = 20.0,
           name: Optional[str] = None, beat: Optional[str] = None, keep_temp: bool = False,
           cache_dir: Optional[Path] = None, log: Callable[[str], None] = print) -> RenderResult:
    media.require_tools()
    width, height = parse_size(size)
    st = script.style
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    name = name or slugify(script.title)
    final = out_dir / f"{name}_{width}x{height}.mp4"
    timeline_path = out_dir / f"{name}_{width}x{height}.timeline.json"
    warnings: List[str] = []

    work = Path(tempfile.mkdtemp(prefix="nmm_", dir=out_dir))
    cache = Path(cache_dir) if cache_dir else work / "cache"
    try:
        # ---- 1. plan every segment: source, narration, duration
        plans: List[SegmentPlan] = []
        for seg in script.segments:
            plan = SegmentPlan(segment=seg)
            if is_url(seg.source):
                log(f"[{seg.index}] downloading {seg.source}")
                plan.source_path, plan.offset = media.fetch_source(seg.source, seg.start, seg.end, cache)
            else:
                src = Path(seg.source).expanduser()
                if not src.is_absolute():
                    src = script.base_dir / src
                if not src.exists():
                    raise media.MediaError(f"segment {seg.index}: file not found: {src}")
                plan.source_path, plan.offset = src, seg.start
            plan.narration_text = narration_text(script, seg)
            dur = seg.clip_duration
            if plan.narration_text and not seg.keep_audio:
                log(f"[{seg.index}] narrating")
                plan.narration_path = media.synthesize(plan.narration_text, st.voice, st.rate,
                                                       st.pitch, cache)
                narr = media.duration(plan.narration_path)
                if narr + TAIL_PAD > dur:
                    extra = narr + TAIL_PAD - dur
                    if extra > 1.5:
                        warnings.append(f"segment {seg.index}: narration is {extra:.1f}s longer than "
                                        "the clip, so the last frame is held; use a longer in/out")
                    dur = narr + TAIL_PAD
            elif plan.narration_text and seg.keep_audio:
                warnings.append(f"segment {seg.index}: keep_audio is on, so its narration is ignored")
            if seg.keep_audio:
                if not media.has_audio(plan.source_path):
                    warnings.append(f"segment {seg.index}: source has no audio to keep")
                else:
                    level = media.mean_volume_db(plan.source_path, plan.offset, seg.clip_duration)
                    if level is not None and level < -70:
                        warnings.append(f"segment {seg.index}: keep_audio is on but that stretch of "
                                        "the source is silent")
            plan.duration = dur
            plan.has_voice = bool(plan.narration_path) or (
                seg.keep_audio and media.has_audio(plan.source_path))
            plans.append(plan)
        t = 0.0
        for p in plans:
            p.t0 = t
            t += p.duration
        total = t

        # ---- 2. render each segment at final size with captions and its own audio
        for p in plans:
            seg = p.segment
            overlay = work / f"overlay_{seg.index:02d}.png"
            lay = captions.render_overlay(
                seg.caption, seg.credit, width, height, str(overlay), font_path=st.font,
                position=seg.caption_position or st.caption_position, caption_y=st.caption_y,
                font_scale=st.caption_font_scale, credit_scale=st.credit_font_scale,
                max_lines=st.caption_max_lines, side_margin=st.caption_side_margin,
                safe_top=st.safe_top, safe_bottom=st.safe_bottom, credit_position=st.credit_position)
            warnings += [f"segment {seg.index}: {w}" for w in lay.warnings]

            pad = max(0.0, p.duration - seg.clip_duration)
            vf = crop_filter(width, height, seg.x_offset, seg.y_offset, st.fps)
            if pad > 0:
                vf += f",tpad=stop_mode=clone:stop_duration={pad:.3f}"
            args = ["-ss", f"{p.offset:.3f}", "-t", f"{seg.clip_duration:.3f}", "-i", str(p.source_path),
                    "-loop", "1", "-framerate", str(st.fps), "-t", f"{p.duration:.3f}", "-i", str(overlay)]
            norm = f"loudnorm=I={st.target_lufs}:TP=-1.5:LRA=11,aresample={AUDIO_RATE}"
            fmt = f"aresample={AUDIO_RATE},aformat=channel_layouts=stereo"
            if p.narration_path:
                args += ["-i", str(p.narration_path)]
                afilter = f"[2:a]{fmt},apad,atrim=0:{p.duration:.3f},{norm},atrim=0:{p.duration:.3f}[a]"
            elif seg.keep_audio and media.has_audio(p.source_path):
                gain = f",volume={seg.original_gain_db}dB" if seg.original_gain_db else ""
                afilter = (f"[0:a]{fmt}{gain},apad,atrim=0:{p.duration:.3f},{norm},"
                           f"apad,atrim=0:{p.duration:.3f}[a]")
            else:
                afilter = f"anullsrc=r={AUDIO_RATE}:cl=stereo,atrim=0:{p.duration:.3f}[a]"
            fc = (f"[0:v]{vf}[v0];[v0][1:v]overlay=0:0:format=auto,format=yuv420p[v];{afilter}")
            p.video_path = work / f"seg_{seg.index:02d}.mp4"
            log(f"[{seg.index}] rendering {p.duration:.1f}s")
            media.ffmpeg([*args, "-filter_complex", fc, "-map", "[v]", "-map", "[a]",
                          "-t", f"{p.duration:.3f}", "-r", str(st.fps), "-c:v", "libx264",
                          "-preset", "veryfast", "-crf", "14", "-pix_fmt", "yuv420p",
                          "-c:a", "aac", "-b:a", "192k", "-ar", str(AUDIO_RATE), str(p.video_path)])

        # ---- 3. concatenate
        listing = work / "concat.txt"
        listing.write_text("".join(f"file '{p.video_path.name}'\n" for p in plans))
        joined = work / "joined.mp4"
        media.ffmpeg(["-f", "concat", "-safe", "0", "-i", str(listing), "-c", "copy", str(joined)])

        # ---- 4. beat, ducking, loudnorm, size-targeted encode
        beat_mode = beat if beat is not None else st.beat
        music: Optional[Path] = None
        afilter = None
        if beat_mode and beat_mode != "none":
            if beat_mode == "generate":
                music = media.generate_beat(work / "beat.wav")
            else:
                music = Path(beat_mode).expanduser()
                if not music.is_absolute() and not music.exists():
                    music = script.base_dir / music
                if not music.exists():
                    raise media.MediaError(f"beat file not found: {beat_mode}")
            vol = music_volume_expr(plans, st.music_duck_db, st.music_open_db)
            afilter = (
                f"[1:a]aresample={AUDIO_RATE},aformat=channel_layouts=stereo,atrim=0:{total:.3f},"
                f"loudnorm=I={st.target_lufs}:TP=-1.5:LRA=11,aresample={AUDIO_RATE},"
                f"volume='{vol}':eval=frame,afade=t=in:d=0.5,afade=t=out:st={max(0, total - 1):.3f}:d=1[m];"
                f"[0:a][m]amix=inputs=2:duration=first:normalize=0,"
                f"loudnorm=I={st.target_lufs}:TP=-1.5:LRA=11,aresample={AUDIO_RATE}[aout]")
        else:
            afilter = f"[0:a]loudnorm=I={st.target_lufs}:TP=-1.5:LRA=11,aresample={AUDIO_RATE}[aout]"
        log("encoding final file")
        encode_to_target(joined, afilter, music, total, final, max_mb, work, log=log)

        # ---- 5. timeline for the contact sheet
        timeline = {
            "title": script.title, "width": width, "height": height, "duration": total,
            "safe_top": st.safe_top, "safe_bottom": st.safe_bottom,
            "segments": [{"index": p.segment.index, "start": p.t0, "duration": p.duration,
                          "caption": p.segment.caption, "credit": p.segment.credit,
                          "source": p.segment.source, "voice": p.has_voice} for p in plans],
        }
        timeline_path.write_text(json.dumps(timeline, indent=2))
        return RenderResult(final, timeline_path, total, final.stat().st_size, width, height, warnings)
    finally:
        if keep_temp:
            log(f"temp files kept in {work}")
        else:
            shutil.rmtree(work, ignore_errors=True)
