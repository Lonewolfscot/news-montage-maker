from news_montage_maker.pronounce import apply_pronunciations, clean_for_speech


def test_spcx_is_spoken_space_x():
    assert apply_pronunciations("SPCX closed higher.") == "Space X closed higher."


def test_cashtag_form_is_handled():
    assert apply_pronunciations("$SPCX News") == "Space X News"


def test_whole_word_only():
    assert apply_pronunciations("SPCXY and XSPCX") == "SPCXY and XSPCX"


def test_custom_map_overrides_and_extends():
    mapping = {"SPCX": "Space Ex", "FCC": "the F C C"}
    assert apply_pronunciations("SPCX and FCC", mapping) == "Space Ex and the F C C"


def test_longest_key_wins():
    mapping = {"SPCX": "A", "$SPCX": "B"}
    assert apply_pronunciations("$SPCX", mapping) == "B"


def test_clean_for_speech_drops_emoji():
    assert clean_for_speech("Space X 🚀 News 🇺🇸") == "Space X News"
