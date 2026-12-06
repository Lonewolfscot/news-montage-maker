import datetime

import pytest

from news_montage_maker import render
from news_montage_maker.script import ScriptError, parse_script
from news_montage_maker.spoken import spoken_date
from news_montage_maker.timeparse import parse_time


def seg(**kw):
    base = {"source": "clip.mp4", "start": 0, "end": 5}
    base.update(kw)
    return base


def test_parse_time_formats():
    assert parse_time(12) == 12
    assert parse_time("1:35") == 95
    assert parse_time("01:02:03.5") == 3723.5
    assert parse_time("7.25") == 7.25
    with pytest.raises(ValueError):
        parse_time("abc")
    with pytest.raises(ValueError):
        parse_time(-1)


def test_spoken_date_has_no_year():
    assert spoken_date(datetime.date(2026, 11, 29)) == "Sunday, November twenty-ninth"
    assert "2026" not in spoken_date(datetime.date(2026, 12, 5))


def test_script_validation_errors():
    with pytest.raises(ScriptError):
        parse_script({"title": "x", "segments": []})
    with pytest.raises(ScriptError):
        parse_script({"segments": [seg(end=0)]})
    with pytest.raises(ScriptError):
        parse_script({"segments": [seg(x_offset=2)]})
    with pytest.raises(ScriptError):
        parse_script({"segments": [seg()], "style": {"nonsense": 1}})


def test_script_accepts_duration_and_clock_times():
    s = parse_script({"segments": [{"source": "clip.mp4", "start": "0:10", "duration": 4}]})
    assert (s.segments[0].start, s.segments[0].end) == (10, 14)


def test_defaults_match_the_house_style():
    s = parse_script({"segments": [seg()]})
    assert s.style.voice == "en-US-ChristopherNeural"
    assert s.style.rate == "-3%"
    assert 16 <= s.style.music_duck_db <= 19


def test_first_segment_narration_gets_opener_and_spoken_date():
    s = parse_script({"open": "Space X News", "date": "2026-12-05",
                      "segments": [seg(narration="SPCX is up."), seg(narration="More SPCX news.")]})
    first = render.narration_text(s, s.segments[0])
    assert first == "Space X News. Saturday, December fifth. Space X is up."
    assert render.narration_text(s, s.segments[1]) == "More Space X news."


def test_crop_filter_fills_frame_with_no_padding():
    f = render.crop_filter(720, 1280, 0, 0, 30)
    assert "force_original_aspect_ratio=increase" in f and "crop=720:1280" in f
    assert "pad=" not in f and "boxblur" not in f
    assert "(iw-720)*0.5000" in f
    assert "(iw-720)*1.0000" in render.crop_filter(720, 1280, 1, 0, 30)
    assert "(iw-720)*0.0000" in render.crop_filter(720, 1280, -1, 0, 30)


def test_music_duck_expression_levels():
    s = parse_script({"segments": [seg(narration="hi"), seg()]})
    plans = [render.SegmentPlan(segment=sg, duration=5.0, t0=i * 5.0, has_voice=bool(sg.narration))
             for i, sg in enumerate(s.segments)]
    expr = render.music_volume_expr(plans, duck_db=17, open_db=6)
    assert "0.14125" in expr          # -17 dB under the voice
    assert "0.50119" in expr          # -6 dB in the silent stretch
    assert "between(t,0.000,5.000)" in expr


def test_parse_size():
    assert render.parse_size("720x1280") == (720, 1280)
    assert render.parse_size("1080x1920") == (1080, 1920)
    with pytest.raises(ValueError):
        render.parse_size("721x1281")
