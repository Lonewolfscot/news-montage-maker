# News Montage Maker

Turn a short YAML script into a phone-ready **vertical news montage**: real footage cropped to fill a
9:16 frame, an anchor-style narration, a ducked beat, big captions, on-screen credits, and a
QA contact sheet, plus an optional **Grok-drafted X post** to go with it.

It packages the workflow behind the news montages posted on X at
**[@Lonewolfscot](https://x.com/Lonewolfscot)**. That profile is where finished montages get posted, so it
doubles as the live demo. The workflow was developed with **Grok Bot**, and the post helper calls the
**xAI Grok API**.

```
script.yaml  ──►  download / trim sources  ──►  fill-crop to 9:16  ──►  narration (edge-tts)
                                                                          │
   contact sheet  ◄──  720x1280 H.264/AAC < 20 MB  ◄──  loudnorm  ◄──  duck the beat + captions + credits
                                                                          │
                              Grok API  ──►  matching X post + intent link
```

## Features

| | |
|---|---|
| **Sources** | Download a time window of any URL with [yt-dlp](https://github.com/yt-dlp/yt-dlp) (only the clip you need), or use local files. |
| **Fill-crop to 9:16** | Scale to cover, then center-crop. No letterbox and no blurred bars. Optional `x_offset` / `y_offset` per segment to re-aim the crop. |
| **Narration** | [edge-tts](https://github.com/rany2/edge-tts), default `en-US-ChristopherNeural` at `-3%`. A **pronunciation map** speaks `SPCX` as "Space X" and lets you add your own. The opener and date are spoken without the year ("Saturday, December fifth"). |
| **Original audio** | `keep_audio: true` keeps a segment's own sound (interviews, explainers). The tool warns if that stretch of the source is silent. |
| **Beat** | Built-in synthesized beat (no third-party audio), or your own file. It sits **16-19 dB under the voice** (default 17) and the final mix is loudness-normalized (-16 LUFS). |
| **Captions and credits** | Large burned-in captions (8% of frame width, about 86 px on 1080 wide), wrapped to 2-3 lines with side margins, shrunk if needed, and kept clear of X's player buttons at the top and bottom. Position is configurable (`top`/`middle`/`bottom`, per segment or `caption_y`). Source credits are placed in the opposite band. |
| **Export** | 720x1280 H.264/AAC by default (1080x1920 with `--size`), re-encoded until it is **under a target size** (default 20 MB). |
| **Frame-check** | Writes a contact sheet (3 stills per segment, safe-zone guides, captions and credits listed) so you can QA before posting. |
| **X post helper** | Drafts the matching post with the Grok API (key from `XAI_API_KEY`, model configurable). Includes a **weighted character counter** and an **x.com intent-link builder**. |

## Install

Requires Python 3.9+ and [ffmpeg](https://ffmpeg.org/) (with `ffprobe`) on your `PATH`.

```bash
git clone <this repo>
cd <this repo>
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
pip install -e .            # adds the `news-montage` command (or use `python -m news_montage_maker`)
```

## Quickstart

```bash
# 1. check the script
news-montage validate examples/nasa_artemis_ii.yaml

# 2. render it (downloads only the needed seconds of each source)
news-montage render examples/nasa_artemis_ii.yaml
#   -> renders/artemis-ii-liftoff_720x1280.mp4
#   -> renders/artemis-ii-liftoff_720x1280_contact_sheet.jpg

# 3. draft the X post (dry-run needs no key and makes no network call)
news-montage post examples/nasa_artemis_ii.yaml --dry-run
export XAI_API_KEY=...      # from https://console.x.ai ; never commit it
news-montage post examples/nasa_artemis_ii.yaml
```

Useful flags: `--size 1080x1920`, `--max-mb 20`, `--beat none|generate|path/to/music.mp3`,
`--cache DIR` (reuse downloads and narration between runs), `--name`, `--out` (default `renders/`),
`--keep-temp`, `--no-contact-sheet`.

Other commands: `news-montage contact-sheet VIDEO`, and `news-montage count "some post text"`
for the weighted character count.

## Script format

```yaml
title: "Artemis II Liftoff"
date: 2026-04-01
open: "NASA Spotlight"             # spoken first, then the date (never the year)

pronunciations:                    # merged over the built-ins (SPCX -> "Space X")
  SLS: "S L S"

style:                             # all optional
  voice: en-US-ChristopherNeural
  rate: "-3%"
  caption_position: top            # top | middle | bottom
  beat: generate                   # generate | none | path/to/music.mp3
  music_duck_db: 17                # 16-19 dB under the voice

post:                              # used by `news-montage post`
  article_url: https://example.com/real-article
  cashtag: "$SPCX"                 # optional
  style: "Plain and factual."      # optional notes for the model

segments:
  - source: https://example.com/video.mp4    # URL (yt-dlp) or a local path
    start: "0:26"                            # seconds, "m:ss" or "h:mm:ss"
    end: "0:38"                              # or `duration: 12`
    narration: "Spoken text. SPCX is read as Space X."
    caption: "On-screen headline"
    credit: "Filmer / Outlet"                # shown as "Credit: ..."
    x_offset: 0.4                            # -1 left ... 0 center ... +1 right
  - source: interview.mp4
    start: 10
    end: 30
    keep_audio: true                         # keep the original voice
    caption_position: bottom                 # per-segment override
    credit: "Interviewer / Network"
```

If narration runs longer than its clip, the last frame is held and you get a warning. Pick a longer
in/out point if you would rather see moving footage.

Full style options (see `Style` in `src/news_montage_maker/script.py`): `voice`, `rate`, `pitch`,
`caption_position`, `caption_y`, `caption_font_scale`, `caption_max_lines`, `caption_side_margin`,
`safe_top`, `safe_bottom`, `credit_position`, `credit_font_scale`, `font`, `beat`, `music_duck_db`,
`music_open_db`, `target_lufs`, `fps`.

## The X post helper

`news-montage post` builds a prompt from your script's captions and credits, asks a Grok model for the
post body, then appends your real links and checks the weighted length. If the model runs long it is
asked to shorten (up to 3 tries). The key is read from the `XAI_API_KEY` environment variable only; the
model comes from `--model`, `XAI_MODEL`, or defaults to `grok-4.7`. It uses the xAI
[Responses API](https://docs.x.ai) (`--api chat` selects legacy Chat Completions).

Weighted counter rules (`news_montage_maker.xpost`): every URL counts 23; characters U+0000-U+10FF
count 1; ZWJ (U+200D) and variation selector-16 (U+FE0F) count 0; everything else (emoji, CJK) counts 2;
the limit is 280. It is deliberately simple and conservative, so check X's own counter for edge cases.
`xpost.intent_url(text)` returns a `https://x.com/intent/post?text=...` link that opens the composer
pre-filled. You attach the video and press post yourself; this tool never posts for you.

## Tests

```bash
pip install pytest
python -m pytest
```

Covers the character counter, caption wrapping and safe-zone layout, the pronunciation map, script
parsing, the crop and ducking filters, and the post helper (with a stubbed API; no key needed).

## Project layout

```
src/news_montage_maker/
  cli.py        command line (validate, render, contact-sheet, post, count)
  script.py     YAML/JSON script loading and validation
  media.py      ffmpeg/ffprobe, yt-dlp download windows, edge-tts, beat synth
  render.py     pipeline: plan -> segments -> concat -> mix -> size-targeted encode
  captions.py   caption/credit wrapping, layout and drawing
  pronounce.py  pronunciation map and speech clean-up
  spoken.py     spoken dates
  contact.py    frame-check contact sheet
  xpost.py      weighted counter, intent links, Grok post drafting
examples/       sample script (official NASA footage only)
tests/          unit tests
```

## Credits and ethics

* Only use footage you have the rights to, or that fair use clearly covers, and **always credit the
  filmer or outlet**. Put the credit in the script (`credit:`) so it is burned into the frame.
* The example script uses official NASA footage from the
  [NASA Image and Video Library](https://images.nasa.gov/), which is generally not copyrighted. Check
  [NASA's media usage guidelines](https://www.nasa.gov/nasa-brand-center/images-and-media/) before reusing
  anything, as some media (for example third-party or partner content) is excluded.
* Keep news montages factual: write captions and narration only from what your sources actually show or
  say, and link a real article in the post.
* The built-in beat is synthesized by this tool, so it carries no third-party copyright. If you supply
  your own music, make sure you are allowed to use it.
* This repo ships no video or audio. `.gitignore` excludes media, `renders/`, caches and `.env`.

## License

[MIT](LICENSE), copyright 2026 Scott Medina.
