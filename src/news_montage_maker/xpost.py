"""X post helpers: weighted character counter, intent-link builder and a Grok-drafted post.

The counter follows a deliberately simple, conservative rule set:
  * every URL counts 23 characters (X's t.co length);
  * characters U+0000-U+10FF count 1;
  * zero-width joiner (U+200D) and variation selector-16 (U+FE0F) count 0;
  * everything else (emoji, CJK, ...) counts 2.
A post must weigh 280 or less.
"""
from __future__ import annotations

import json
import os
import re
import urllib.parse
from typing import Any, Dict, List, Optional

URL_WEIGHT = 23
MAX_WEIGHT = 280
_URL_RE = re.compile(r"https?://\S+", re.I)
DEFAULT_MODEL = "grok-4.7"
API_BASE = "https://api.x.ai/v1"


def char_weight(ch: str) -> int:
    cp = ord(ch)
    if cp in (0x200D, 0xFE0F):
        return 0
    if cp <= 0x10FF:
        return 1
    return 2


def weighted_length(text: str) -> int:
    total = 0
    pos = 0
    for match in _URL_RE.finditer(text):
        total += sum(char_weight(c) for c in text[pos:match.start()])
        total += URL_WEIGHT
        pos = match.end()
    total += sum(char_weight(c) for c in text[pos:])
    return total


def fits(text: str, limit: int = MAX_WEIGHT) -> bool:
    return weighted_length(text) <= limit


def intent_url(text: str) -> str:
    """Build a https://x.com/intent/post link that opens the composer pre-filled with `text`."""
    return "https://x.com/intent/post?text=" + urllib.parse.quote(text, safe="")


# ----------------------------------------------------------------------------------------
# Grok-drafted post
# ----------------------------------------------------------------------------------------

SYSTEM_PROMPT = (
    "You write short, factual X (Twitter) posts for a news-montage video. Rules: "
    "use only facts that appear in the provided script, never invent numbers, names or quotes; "
    "no investment advice or predictions; start with a short headline line; put each fact on its "
    "own short line with a blank line between lines; at most 3 emoji; no hashtags unless a cashtag "
    "is provided; do not include any links (the tool appends them). Return only the post text."
)


def build_prompt(script, budget: int) -> str:
    lines = [f"Title: {script.title}"]
    if script.date:
        lines.append(f"Date: {script.date.isoformat()}")
    lines.append("Segments (each is one shot of the montage):")
    for seg in script.segments:
        bit = seg.caption or seg.narration
        if bit:
            lines.append(f"- {bit}" + (f"  [credit: {seg.credit}]" if seg.credit else ""))
    style = script.post.get("style")
    if style:
        lines.append(f"Style notes: {style}")
    cashtag = script.post.get("cashtag")
    if cashtag:
        lines.append(f"Start the headline with the cashtag {cashtag}.")
    lines.append(f"The text you return must weigh at most {budget} characters on X "
                 "(emoji count 2 each, everything else 1).")
    return "\n".join(lines)


def extract_text(payload: Dict[str, Any]) -> str:
    """Pull the generated text out of a Responses-API or Chat-Completions JSON payload."""
    if isinstance(payload.get("output_text"), str):
        return payload["output_text"].strip()
    chunks: List[str] = []
    for item in payload.get("output") or []:
        for part in item.get("content") or []:
            if part.get("type") in ("output_text", "text") and part.get("text"):
                chunks.append(part["text"])
    if chunks:
        return "".join(chunks).strip()
    choices = payload.get("choices") or []
    if choices:
        return (choices[0].get("message", {}).get("content") or "").strip()
    raise ValueError("could not find generated text in the API response")


def call_grok(prompt: str, *, model: str, api_key: str, api: str = "responses",
              timeout: float = 60.0, session=None) -> str:
    """Call the xAI API. `api` is "responses" (recommended) or "chat" (legacy)."""
    import requests

    http = session or requests
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    if api == "chat":
        body = {"model": model, "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": prompt}]}
        url = f"{API_BASE}/chat/completions"
    else:
        body = {"model": model, "input": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": prompt}]}
        url = f"{API_BASE}/responses"
    resp = http.post(url, headers=headers, data=json.dumps(body), timeout=timeout)
    if resp.status_code >= 400:
        raise RuntimeError(f"xAI API error {resp.status_code}: {resp.text[:300]}")
    return extract_text(resp.json())


def template_post(script, links: List[str]) -> str:
    """Offline fallback / dry-run draft built straight from the script (no model involved)."""
    heads: List[str] = []
    cashtag = script.post.get("cashtag")
    heads.append(f"{cashtag + ' ' if cashtag else ''}{script.title}")
    for seg in script.segments:
        if seg.caption:
            heads.append(seg.caption)
    body = "\n\n".join(heads)
    while heads and not fits("\n\n".join([body] + links)):
        heads.pop()
        body = "\n\n".join(heads)
    return "\n\n".join([body] + links) if body else "\n\n".join(links)


def draft_post(script, *, model: Optional[str] = None, dry_run: bool = False,
               api_key: Optional[str] = None, api: str = "responses",
               max_attempts: int = 3, caller=call_grok) -> Dict[str, Any]:
    """Draft the X post that goes with a montage.

    The model writes the body; this function appends the real links, enforces the weighted
    280-character limit (re-asking the model with feedback when it runs long), and builds the
    intent link. The key is read from XAI_API_KEY and never stored. In dry-run mode no network
    call is made: the prompt and an offline template draft are returned instead.
    """
    model = model or os.environ.get("XAI_MODEL") or DEFAULT_MODEL
    links = [u for u in (script.post.get("article_url"), script.post.get("embed_url")) if u]
    budget = MAX_WEIGHT - sum(URL_WEIGHT + 2 for _ in links)
    prompt = build_prompt(script, budget)

    if dry_run:
        text = template_post(script, links)
        return {"mode": "dry-run", "model": model, "prompt": prompt, "text": text,
                "weight": weighted_length(text), "fits": fits(text), "intent_url": intent_url(text)}

    api_key = api_key or os.environ.get("XAI_API_KEY")
    if not api_key:
        raise RuntimeError("XAI_API_KEY is not set (export it, or use --dry-run)")

    attempt_prompt = prompt
    text = ""
    for _ in range(max_attempts):
        body = caller(attempt_prompt, model=model, api_key=api_key, api=api).strip()
        text = "\n\n".join([body] + links) if links else body
        if fits(text):
            break
        attempt_prompt = (f"{prompt}\n\nYour previous draft weighed {weighted_length(body)} but "
                          f"the limit for the body is {budget}. Shorten it:\n{body}")
    return {"mode": "grok", "model": model, "prompt": prompt, "text": text,
            "weight": weighted_length(text), "fits": fits(text), "intent_url": intent_url(text)}
