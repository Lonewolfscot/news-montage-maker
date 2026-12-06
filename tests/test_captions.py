from news_montage_maker import captions


def fake_measure(s):          # 10 px per character: deterministic, no fonts needed
    return 10 * len(s)


def test_wrap_respects_max_width():
    lines = captions.wrap_text("one two three four five six", fake_measure, 80)
    assert all(fake_measure(l) <= 80 for l in lines)
    assert " ".join(lines) == "one two three four five six"


def test_wrap_keeps_overlong_word_on_its_own_line():
    lines = captions.wrap_text("a supercalifragilistic b", fake_measure, 50)
    assert lines == ["a", "supercalifragilistic", "b"]


def test_wrap_empty():
    assert captions.wrap_text("", fake_measure, 100) == []


def test_fit_caption_shrinks_font_to_stay_within_three_lines():
    text = "word " * 20
    make_measure = lambda size: (lambda s: size * len(s) / 10)    # wider text at larger sizes
    lines, size = captions.fit_caption(text.strip(), make_measure, 100, 300, max_lines=3)
    assert len(lines) <= 3
    assert size < 100


def test_fit_caption_does_not_shrink_when_it_already_fits():
    lines, size = captions.fit_caption("short caption", lambda s: fake_measure, 86, 1000)
    assert lines == ["short caption"] and size == 86


def test_clean_caption_strips_emoji_and_extra_spaces():
    assert captions.clean_caption("Liftoff 🚀  today\n now") == "Liftoff today now"


def test_layout_keeps_caption_out_of_player_button_zones():
    for position in ("top", "middle", "bottom"):
        lay = captions.layout("Starship static fire ahead of NROL-132 launch from Vandenberg today",
                              "NASA / KSC", 720, 1280, position=position)
        x0, y0, x1, y1 = lay.caption_box
        assert 0 <= x0 and x1 <= 720
        assert y0 >= int(1280 * 300 / 1920) and y1 <= int(1280 * (1 - 260 / 1920))
        assert not lay.warnings
        assert len(lay.caption_lines) <= 3


def test_credit_goes_opposite_the_caption():
    top = captions.layout("Hello", "NASA", 720, 1280, position="top")
    bottom = captions.layout("Hello", "NASA", 720, 1280, position="bottom")
    assert top.credit_box[1] > top.caption_box[1]
    assert bottom.credit_box[1] < bottom.caption_box[1]
    assert top.credit_text == "Credit: NASA"


def test_font_scales_with_frame_width():
    small = captions.layout("Hello", "", 720, 1280)
    large = captions.layout("Hello", "", 1080, 1920)
    assert large.caption_size == int(1080 * 0.08)
    assert small.caption_size == int(720 * 0.08)


def test_render_overlay_writes_transparent_png(tmp_path):
    from PIL import Image

    out = tmp_path / "o.png"
    captions.render_overlay("Big caption here", "NASA", 360, 640, str(out))
    img = Image.open(out)
    assert img.size == (360, 640) and img.mode == "RGBA"
    assert img.getpixel((0, 0))[3] == 0                      # corners stay transparent
    assert img.getchannel("A").getbbox() is not None         # something was drawn
