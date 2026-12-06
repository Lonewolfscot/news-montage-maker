"""Command line interface: `news-montage` (or `python -m news_montage_maker`)."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__
from .script import ScriptError, load_script, slugify


def _cmd_validate(args) -> int:
    script = load_script(args.script)
    total = sum(s.clip_duration for s in script.segments)
    print(f"OK: {script.title!r}, {len(script.segments)} segments, about {total:.0f}s of footage")
    return 0


def _cmd_render(args) -> int:
    from . import contact, media, render

    script = load_script(args.script)
    out_dir = Path(args.out)
    result = render.render(script, out_dir, size=args.size, max_mb=args.max_mb, name=args.name,
                           beat=args.beat, keep_temp=args.keep_temp,
                           cache_dir=Path(args.cache) if args.cache else None)
    print(f"\nvideo:    {result.output}  ({result.size_bytes / 1e6:.1f} MB, {result.duration:.1f}s, "
          f"{result.width}x{result.height})")
    if not args.no_contact_sheet:
        sheet = result.output.with_name(result.output.stem + "_contact_sheet.jpg")
        contact.make_contact_sheet(result.output, sheet, timeline=result.timeline)
        print(f"contact:  {sheet}")
    for w in result.warnings:
        print(f"warning:  {w}")
    return 0


def _cmd_contact(args) -> int:
    from . import contact

    out = Path(args.out) if args.out else Path(args.video).with_name(Path(args.video).stem + "_contact_sheet.jpg")
    print(contact.make_contact_sheet(args.video, out, timeline=args.timeline, per_segment=args.per_segment,
                                     guides=not args.no_guides))
    return 0


def _cmd_post(args) -> int:
    from . import xpost

    script = load_script(args.script)
    result = xpost.draft_post(script, model=args.model, dry_run=args.dry_run, api=args.api)
    if args.dry_run:
        print("--- prompt that would be sent to the Grok API ---")
        print(result["prompt"])
        print(f"--- offline template draft (model would be {result['model']}) ---")
    print(result["text"])
    print(f"\nweighted length: {result['weight']}/{xpost.MAX_WEIGHT}  fits: {result['fits']}")
    print(f"intent link: {result['intent_url']}")
    return 0 if result["fits"] else 1


def _cmd_count(args) -> int:
    from . import xpost

    text = " ".join(args.text) if args.text else sys.stdin.read()
    print(json.dumps({"weighted_length": xpost.weighted_length(text), "limit": xpost.MAX_WEIGHT,
                      "fits": xpost.fits(text)}))
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="news-montage", description=__doc__)
    p.add_argument("--version", action="version", version=__version__)
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("validate", help="check a script without rendering")
    s.add_argument("script")
    s.set_defaults(func=_cmd_validate)

    s = sub.add_parser("render", help="render a script to a phone-ready vertical video")
    s.add_argument("script")
    s.add_argument("--out", default="renders", help="output folder (default: renders/)")
    s.add_argument("--size", default="720x1280", help="720x1280 (default) or 1080x1920")
    s.add_argument("--max-mb", type=float, default=20.0, help="target maximum file size in MB")
    s.add_argument("--name", help="output file name stem (default: slug of the title)")
    s.add_argument("--beat", help='"generate", "none", or a path to a music file (overrides the script)')
    s.add_argument("--cache", help="folder for downloaded sources and narration (reused between runs)")
    s.add_argument("--keep-temp", action="store_true", help="keep intermediate files for debugging")
    s.add_argument("--no-contact-sheet", action="store_true")
    s.set_defaults(func=_cmd_render)

    s = sub.add_parser("contact-sheet", help="make a frame-check contact sheet for a rendered video")
    s.add_argument("video")
    s.add_argument("--timeline", help="the .timeline.json written by `render` (found automatically)")
    s.add_argument("--out")
    s.add_argument("--per-segment", type=int, default=3)
    s.add_argument("--no-guides", action="store_true", help="hide the safe-zone guide lines")
    s.set_defaults(func=_cmd_contact)

    s = sub.add_parser("post", help="draft the matching X post with the Grok API")
    s.add_argument("script")
    s.add_argument("--dry-run", action="store_true", help="no network call: show the prompt and an offline draft")
    s.add_argument("--model", help="xAI model id (default: $XAI_MODEL or grok-4.7)")
    s.add_argument("--api", choices=["responses", "chat"], default="responses")
    s.set_defaults(func=_cmd_post)

    s = sub.add_parser("count", help="weighted X character count of some text (or stdin)")
    s.add_argument("text", nargs="*")
    s.set_defaults(func=_cmd_count)
    return p


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except (ScriptError, FileNotFoundError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:  # media / network errors: short message, no traceback
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
