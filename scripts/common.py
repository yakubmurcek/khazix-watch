"""Helpers shared by fetch.py, preview.py, insights.py and climb_card.py. Standard library only."""

from __future__ import annotations

import datetime as dt
import html
import json
import os
import re
import tempfile
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

# A patch with fewer games is a day or two old: it shows an early read, never a verdict.
EARLY_GAMES = 20000
# Sampling variance of a win rate near 50%, in points^2 per game: 100^2 x 0.5 x 0.5.
# A win rate over n games has variance WR_VAR_PTS2 / n.
WR_VAR_PTS2 = 2500
HTTP_NOT_FOUND = 404
# Game versions 15.x-24.x are Riot's 2025+ patch names 25.x-34.x ("16.23" is "26.23").
FIRST_YEAR_VERSION = 15  # game version of 2025, the first year Riot named patches after the year
FIRST_YEAR_LABEL = 25  # the year-style name of that same game version
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130 Safari/537.36"
HTTP_TIMEOUT = 30  # seconds per request


def get(url: str) -> str:
    """GET a page as text with a browser User-Agent; HTTP errors raise urllib.error.HTTPError, an unreachable
    host urllib.error.URLError, a stalled answer TimeoutError."""
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "en"})
    with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT) as r:
        return r.read().decode("utf-8", "replace")


def text_of(h: str) -> str:
    """A page's visible text: scripts and styles dropped, every tag a space, entities decoded, whitespace folded."""
    t = re.sub(r"<script.*?</script>|<style.*?</style>", "", h, flags=re.S)
    t = re.sub(r"<[^>]+>", " ", t)
    return re.sub(r"\s+", " ", html.unescape(t))


def utc_today() -> str:
    """Today's date in UTC as YYYY-MM-DD: the one calendar the timers, Riot's schedule and the JSON use."""
    return dt.datetime.now(dt.UTC).date().isoformat()


def to_label(p: str) -> str:
    """Game version -> the name players use: "16.23" -> "26.23". Other versions stay as they are."""
    major, rest = p.split(".", 1)
    return f"{int(major) + 10}.{rest}" if FIRST_YEAR_VERSION <= int(major) < FIRST_YEAR_LABEL else p


def norm(s: str | None) -> str:
    """Lower-case letters and digits only, for matching names across sources."""
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def write_json(path: Path, data: Any, ensure_ascii: bool = False) -> None:
    """Write data as JSON (indent 1, trailing newline) so a reader never sees half a file: write a temp file in
    the same directory, then rename it over the target."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(json.dumps(data, ensure_ascii=ensure_ascii, indent=1) + "\n")
        os.chmod(tmp, 0o644)  # mkstemp makes it 0600; the static server must still read it
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def build_share(build: dict | None) -> dict[tuple[str, str], float]:
    """("item" | "rune", id) -> % of his games with it, from a patch's build (fetch.build_of). An item listed as
    more than one of item, starter and boots keeps its biggest share. {} without a build. The one rule for "how
    much of his game a change touches", used by fetch.hits_of (live patch) and preview.py (next patch)."""
    share: dict[tuple[str, str], float] = {}
    for k in ("items", "start", "boots"):
        for i, v in ((build or {}).get(k) or {}).items():
            share[("item", i)] = max(v, share.get(("item", i), 0))
    for i, v in ((build or {}).get("runes") or {}).items():
        share[("rune", i)] = max(v, share.get(("rune", i), 0))
    return share


# A split value: riftpatchnotes "Melee: 18 (ranged: 12) from 15"; the preview image "[9% / 7%] ... → [8% / 6%]"
# or "Melee: 9% / Ranged: 7% → Melee: 8% / Ranged: 6%" (melee first).
MELEE_FROM_RX = re.compile(r"Melee:\s*([\d.]+).*?\bfrom\s*([\d.]+)", re.I)
MELEE_SIDE_RX = re.compile(r"Melee:?\s*([\d.]+)|\[\s*([\d.]+)%?\s*/", re.I)


def melee_moves(line: str) -> list[float]:
    """How the melee side of a split value moves in one change line (new - old), [] when the line has none."""
    moves = [float(a) - float(b) for a, b in MELEE_FROM_RX.findall(line)]
    if not moves and line.count("→") == 1:
        sides = [MELEE_SIDE_RX.search(s) for s in line.split("→")]
        if all(sides):
            old, new = (float(m.group(1) or m.group(2)) for m in sides)
            moves.append(new - old)
    return moves


def melee_type(e: dict) -> str:
    """Riot tags a split change by its ranged side ("Hubris nerf" in 26.21 raised the melee damage).
    Kha'Zix is melee: when every split line moves the melee number the same way, that way decides.
    e: {"type", "changes": [{"details": [line, ...]}]}."""
    moves = [m for c in e["changes"] for d in c["details"] for m in melee_moves(d)]
    if any(m > 0 for m in moves) and not any(m < 0 for m in moves):
        return "buff"
    if any(m < 0 for m in moves) and not any(m > 0 for m in moves):
        return "nerf"
    return e["type"]


QWIK_REF = re.compile(r"[0-9a-z]+")
QWIK_DEPTH = 12


def qwik_objects(h: str) -> tuple[list, Callable[[Any], Any]] | None:
    """Lolalytics renders with Qwik: its data sits in <script type="qwik/json">, objects referenced by their
    base-36 index. Returns (objects, resolver) or None when the page has no Qwik state. The resolver follows
    references up to QWIK_DEPTH levels and drops Qwik's own "$$" bookkeeping keys."""
    m = re.search(r'<script type="qwik/json">(.*?)</script>', h, re.S)
    if not m:
        return None
    objs = json.loads(m.group(1))["objs"]

    def resolve(v: Any, depth: int = 0) -> Any:
        if depth > QWIK_DEPTH:
            return None
        if isinstance(v, str) and QWIK_REF.fullmatch(v):
            try:
                return resolve(objs[int(v, 36)], depth + 1)
            except (ValueError, IndexError):
                return v
        if isinstance(v, dict):
            return {k: resolve(x, depth + 1) for k, x in v.items() if not k.startswith("$$")}
        if isinstance(v, list):
            return [resolve(x, depth + 1) for x in v]
        return v

    return objs, resolve
