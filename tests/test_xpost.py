import urllib.parse

from news_montage_maker import xpost
from news_montage_maker.script import parse_script


def test_plain_ascii_counts_one_each():
    assert xpost.weighted_length("hello") == 5
    assert xpost.weighted_length("") == 0


def test_url_counts_23_regardless_of_length():
    short = "see https://a.co/x"
    long = "see https://www.example.com/a/very/long/path/that/goes/on/and/on?x=1&y=2"
    assert xpost.weighted_length(short) == 4 + 23
    assert xpost.weighted_length(long) == 4 + 23


def test_emoji_and_cjk_count_two():
    assert xpost.weighted_length("🚀") == 2
    assert xpost.weighted_length("日本") == 4


def test_latin_extended_up_to_u10ff_counts_one():
    assert xpost.weighted_length("é") == 1
    assert xpost.weighted_length("Ж") == 1
    assert xpost.weighted_length("\u10ff") == 1
    assert xpost.weighted_length("\u1100") == 2   # first code point above the range


def test_zwj_and_fe0f_count_zero():
    assert xpost.weighted_length("\u200d") == 0
    assert xpost.weighted_length("\ufe0f") == 0
    # a heart with variation selector = 2 (heart) + 0
    assert xpost.weighted_length("\u2764\ufe0f") == 2
    # family emoji built with ZWJ: 3 people (2 each) + 2 joiners (0)
    assert xpost.weighted_length("👨\u200d👩\u200d👦") == 6


def test_limit_boundary():
    assert xpost.fits("a" * 280)
    assert not xpost.fits("a" * 281)
    assert xpost.fits("a" * 256 + " https://x.com/i/status/1")  # 256 + 1 + 23 = 280
    assert not xpost.fits("a" * 257 + " https://x.com/i/status/1")


def test_intent_url_round_trips():
    text = "$SPCX News 🚀\n\nLine two & more?"
    url = xpost.intent_url(text)
    assert url.startswith("https://x.com/intent/post?text=")
    assert "\n" not in url and " " not in url
    assert urllib.parse.unquote(url.split("text=", 1)[1]) == text


def _script():
    return parse_script({
        "title": "Test montage",
        "date": "2026-04-01",
        "post": {"article_url": "https://example.com/story", "cashtag": "$SPCX"},
        "segments": [{"source": "a.mp4", "start": 0, "end": 5, "caption": "First fact"}],
    })


def test_extract_text_handles_responses_and_chat_payloads():
    responses = {"output": [{"type": "message", "content": [{"type": "output_text", "text": " Hi "}]}]}
    chat = {"choices": [{"message": {"content": "Yo"}}]}
    assert xpost.extract_text(responses) == "Hi"
    assert xpost.extract_text(chat) == "Yo"


def test_dry_run_makes_no_network_call_and_needs_no_key(monkeypatch):
    monkeypatch.delenv("XAI_API_KEY", raising=False)

    def boom(*a, **k):
        raise AssertionError("network must not be used in dry-run")

    result = xpost.draft_post(_script(), dry_run=True, caller=boom)
    assert result["mode"] == "dry-run"
    assert result["fits"] and result["text"].endswith("https://example.com/story")
    assert result["model"] == xpost.DEFAULT_MODEL


def test_missing_key_is_a_clear_error(monkeypatch):
    monkeypatch.delenv("XAI_API_KEY", raising=False)
    try:
        xpost.draft_post(_script())
    except RuntimeError as exc:
        assert "XAI_API_KEY" in str(exc)
    else:
        raise AssertionError("expected RuntimeError")


def test_draft_retries_when_model_runs_long(monkeypatch):
    monkeypatch.setenv("XAI_API_KEY", "test-key-not-real")
    replies = iter(["x" * 400, "Short and sweet"])
    prompts = []

    def fake(prompt, **kwargs):
        prompts.append(prompt)
        assert kwargs["api_key"] == "test-key-not-real"
        return next(replies)

    result = xpost.draft_post(_script(), caller=fake)
    assert result["mode"] == "grok"
    assert result["fits"]
    assert result["text"] == "Short and sweet\n\nhttps://example.com/story"
    assert len(prompts) == 2 and "Shorten it" in prompts[1]
