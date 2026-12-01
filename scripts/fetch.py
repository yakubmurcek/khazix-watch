#!/usr/bin/env python3
"""Fetch Kha'Zix jungle stats per patch (Lolalytics, Emerald+) and his patch changes
(riftpatchnotes.com), write data/khazix.json. Standard library only.

Never overwrites the JSON with a broken scrape: it exits non-zero instead.
"""

from __future__ import annotations

import datetime as dt
import itertools
import json
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import insights
from common import (
    EARLY_GAMES,
    FIRST_YEAR_LABEL,
    HTTP_NOT_FOUND,
    UA,  # noqa: F401 - re-exported: scripts/research read fetch.UA
    WR_VAR_PTS2,
    build_share,
    get,
    melee_type,  # re-exported: scripts/research read fetch.melee_type
    norm,
    qwik_objects,
    text_of,
    to_label,
    utc_today,
    write_json,
)

OUT = Path(__file__).resolve().parent.parent / "data" / "khazix.json"
LOLA = "https://lolalytics.com/lol/khazix/build/?lane=jungle&tier=emerald_plus"
RPN = "https://www.riftpatchnotes.com/lol/champion/khazix"
RPN_PATCH = "https://www.riftpatchnotes.com/lol/patch/{}"
SCHEDULE = "https://support.riotgames.com/en-us/league-of-legends/gameplay/patch-schedule-league-of-legends"
SCHEDULE_DAY = re.compile(r"[A-Z][a-z]+ \d{1,2}, \d{4}")
MAX_PATCHES = 30
MIN_SHARE = 5  # % of his games: below this an item or rune change doesn't count as hitting him
DONE_Z = 2  # a finished patch: a "real" move is beyond 2 x sqrt(SE^2 + drift^2)
# Live patch, re-checked every 6 h for ~21 days: 2 would call several times more false changes than a finished
# patch (docs/methods.md, "Verdict band and live threshold").
LIVE_Z = 2.54
# Drift: how far he moves between patches with nothing changed for him. His own estimate rests on a handful of
# untouched patches (docs/methods.md, "Verdict band and live threshold", Caveats: 9 deltas gave a 95% CI of
# [0, 0.34]), so it is shrunk toward the value pooled over all untouched champions there, 0.23 pts:
# drift^2 = (n x his own moment estimate + DRIFT_PRIOR_PATCHES x 0.23^2) / (n + DRIFT_PRIOR_PATCHES), n = his
# untouched finished patches. The pooled value counts as that many patches of his own, so with the 4-9 untouched
# patches Lolalytics keeps it carries most of the weight.
DRIFT_POOLED = 0.23
DRIFT_PRIOR_PATCHES = 10
MIN_RUNE_ID = 8000  # rune ids are 8000 and up; the lower ids in Lolalytics' rune stats are stat shards (5xxx)
MIN_CHANGES_PARSED = 10  # he has 65+ changes since release: fewer parsed means riftpatchnotes changed its layout
SCHEDULE_CELLS = 2  # a schedule row needs at least the patch cell and its date cell
# Forecast of the live patch's final gap (docs/methods.md, "Live-patch forecast"), in points
# of win rate vs the average champion. Prior = last patch's gap + the typical effect of his own buff/nerf label.
FC_PRIOR = (0.014, 0.968)
FC_LABEL = {"none": 0.0, "buff": 0.79, "nerf": -0.88, "change": -0.07}
FC_SD = {"none": 0.30, "buff": 0.62, "nerf": 0.90, "change": 0.69}
FC_TAU = 0.03  # in-patch drift
FC_Z80 = 1.2816
# System sections that hit every jungler (riftpatchnotes slugs).
JUNGLE_SYSTEMS = {"jungle", "dragons", "baron-nashor", "rift-herald", "void-grubs", "atakhan"}
# Inside any other system section, only the parts that name the jungle or his summoner spells count.
JUNGLE_WORDS = re.compile(r"\b(jungl\w*|smite|flash|camps?|monsters?)\b", re.I)


class ParseError(Exception):
    """A page that exists no longer reads as expected (the site changed its layout)."""


def must(m: re.Match | None, what: str) -> re.Match:
    """A regex match a scraped page must have: ParseError(what) when it is missing, not an AttributeError later."""
    if m is None:
        raise ParseError(what)
    return m


def num(s):
    return float(s.replace(",", ""))


def qwik_state(h: str) -> dict | None:
    """The build blocks of a Lolalytics page's Qwik state, or None when the page has none."""
    q = qwik_objects(h)
    if not q:
        return None
    objs, r = q
    root = next((o for o in objs if isinstance(o, dict) and "popularItem" in o), None)
    return {k: r(root[k]) for k in ("popularItem", "startItem", "boots", "runes", "spells")} if root else None


def build_of(state: dict | None) -> dict | None:
    """What he builds and how often: item/rune id -> % of games (only >= 1%)."""
    if not state:
        return None

    def rows(k):
        return {str(row[0]): row[2] for row in state.get(k) or [] if row[2] >= 1}

    runes = {}
    for rid, entries in ((state.get("runes") or {}).get("stats") or {}).items():
        if rid.isdigit() and int(rid) >= MIN_RUNE_ID and entries:
            runes[rid] = round(sum(e[0] for e in entries), 2)  # primary + secondary tree
    # His win rate when he builds it: [win rate, games], for "should I still build it?"
    wr = {
        str(row[0]): [row[1], row[3]]
        for k in ("popularItem", "startItem", "boots")
        for row in state.get(k) or []
        if row[2] >= 1
    }
    return {
        "items": rows("popularItem"),
        "start": rows("startItem"),
        "boots": rows("boots"),
        "runes": {k: v for k, v in runes.items() if v >= 1},
        "itemWr": wr,
    }


LOLA_SENTENCE = re.compile(
    r"has a ([\d.]+)% win rate in (\S+) on Patch ([\d.]+) coming in at rank (\d+) of (\d+)"
    r" and graded (\S+) Tier"
)


def lola_patch(patch: str | None = None) -> dict | None:
    """One patch's stats (the live one when patch is None). None only when Lolalytics has no page for it (404:
    it keeps the last ~11 patches). A page that exists but lacks the summary sentence or any of pick rate, ban
    rate, games or the average champion's win rate raises ParseError: a layout change must stop the run, not
    quietly end the history at that patch."""
    try:
        h = get(LOLA + (f"&patch={patch}" if patch else ""))
    except urllib.error.HTTPError as e:
        if e.code == HTTP_NOT_FOUND:
            e.close()
            return None
        raise
    t = text_of(h)
    m = LOLA_SENTENCE.search(t)
    s = t[t.find("% Win Rate") :]
    found = {
        "summary sentence": m,
        "pick rate": re.search(r"([\d.]+) % Pick Rate", s),
        "ban rate": re.search(r"([\d.]+) % Ban Rate", s),
        "games": re.search(r"([\d,]+) Games", s),
        "average win rate": re.search(r"Average \S+ Win Rate: ([\d.]+)", t),
    }
    missing = [k for k, v in found.items() if not v]
    if missing:
        raise ParseError(f"lolalytics patch {patch or 'live'}: no {', '.join(missing)}")
    return {
        "patch": m.group(3),
        "wr": num(m.group(1)),
        "pr": num(found["pick rate"].group(1)),
        "br": num(found["ban rate"].group(1)),
        "games": int(num(found["games"].group(1))),
        "rank": int(m.group(4)),
        "of": int(m.group(5)),
        "tier": m.group(6),
        "avgWr": num(found["average win rate"].group(1)),
        "elo": m.group(2),
        "build": build_of(qwik_state(h)),
    }


def prev_patch(p: str) -> str:
    """The patch before p in game versions: "16.5" -> "16.4", "16.1" -> "15.24" (24 patches a year)."""
    major, minor = map(int, p.split("."))
    return f"{major}.{minor - 1}" if minor > 1 else f"{major - 1}.24"


def game_version(p: str) -> str:
    """Riot's 2025+ names (25.x, 26.x) are game versions 15.x, 16.x, which Lolalytics uses."""
    major, rest = p.split(".", 1)
    return f"{int(major) - 10}.{rest}" if int(major) >= FIRST_YEAR_LABEL else p


def rsc_payload(h: str) -> str:
    """The React Server Components stream a Next.js page pushes in `self.__next_f.push([1, "..."])` chunks."""
    chunks = re.findall(r'self\.__next_f\.push\(\[1,"(.*?)"\]\)', h, flags=re.S)
    return "".join(json.loads('"' + c + '"') for c in chunks)


RSC_REF = re.compile(r'"\$L?([0-9a-f]{1,3})"')


def rsc_inline(s: str) -> str:
    """The champion page streams some ability blocks as separate rows ("c0:[...]") that a patch block points at
    ("$Lc0"). Cutting the raw stream at each "data-patch" put those lines under the last block (the 2012 release)
    and took them from their own patch (otherwise 4.9 loses its W buffs). Put every row back where it is
    referenced, starting from the patch rows no other patch row points at."""
    marks = [(m.start(), m.group(1), m.end()) for m in re.finditer(r"(?m)^([0-9a-f]{1,3}):", s)]
    body = {}
    for i, (_, k, b) in enumerate(marks):
        body.setdefault(k, s[b : marks[i + 1][0] if i + 1 < len(marks) else len(s)].rstrip("\n"))

    def expand(t, seen):
        def sub(m):
            k, v = m.group(1), body.get(m.group(1))
            return expand(v, seen | {k}) if v and k not in seen and v[:1] in "[{" else m.group(0)

        return RSC_REF.sub(sub, t)

    rows = [k for k, v in body.items() if '"data-patch"' in v]
    pointed = {r for k in rows for r in RSC_REF.findall(body[k])}
    roots = [k for k in rows if k not in pointed]
    return "".join(expand(body[k], {k}) for k in roots) if roots else s


def changes() -> tuple[list[dict], dict[str, str]]:
    """His change history from riftpatchnotes, newest first, and the notes date per game version."""
    raw = rsc_payload(get(RPN))
    s = rsc_inline(raw)
    patches = must(re.search(r'"currentGamePatches":(\[.*?\])', raw), "riftpatchnotes: no currentGamePatches list")
    try:
        dates = {game_version(p["version"]): p["date"] for p in json.loads(patches.group(1))}
    except (KeyError, TypeError, ValueError) as e:  # json.JSONDecodeError is a ValueError
        raise ParseError(f"riftpatchnotes: unreadable currentGamePatches ({e!r})") from e
    out = []
    starts = [m.start() for m in re.finditer(r'"data-patch":"', s)]
    for i, a in enumerate(starts):
        block = s[a : starts[i + 1] if i + 1 < len(starts) else len(s)]
        name = must(
            re.match(r'"data-patch":"([^"]+)"', block), "riftpatchnotes: a data-patch block without a name"
        ).group(1)
        status = re.search(r"capitalize bg-(\w+)/10", block)
        date = re.search(r'"dateTime":"([\d-]+)"', block)
        note = re.search(r'italic","children":\["((?:[^"\\]|\\.)*)"\]', block)
        abilities = []
        parts = block.split('"data-ability":"')[1:]
        for part in parts:
            m = re.match(r'((?:[^"\\]|\\.)*)","data-ability-ids":"([^"]*)"', part)
            ab, ids = must(m, f"riftpatchnotes {name}: an ability block without data-ability-ids").groups()
            lines = re.findall(r'"li","\d+",\{"className":"[^"]*","children":"((?:[^"\\]|\\.)*)"', part)
            abilities.append(
                {
                    "name": json.loads(f'"{ab}"'),
                    "ids": ids.split("|"),
                    "lines": [json.loads(f'"{line}"') for line in lines],
                }
            )
        out.append(
            {
                "patch": game_version(name),
                "label": name,
                "date": date.group(1) if date else None,
                "type": {"adjust": "change"}.get(status.group(1), status.group(1)) if status else "change",
                "note": json.loads(f'"{note.group(1)}"') if note else None,
                "abilities": abilities,
            }
        )
    return out, dates


WIKI = "https://wiki.leagueoflegends.com/en-us/Kha%27Zix/Patch_history"
FIXES = Path(__file__).resolve().parent.parent / "data" / "history-fixes.json"


def fix_history(chg: list[dict]) -> list[dict]:
    """Apply the hand-checked corrections in data/history-fixes.json: wrong buff/nerf labels, lines and whole
    patches the source misses (all checked against the LoL Wiki). Newest first, like the source."""
    if not FIXES.exists():
        return chg
    fx = json.loads(FIXES.read_text())
    by = {c["label"]: c for c in chg}
    for label, (typ, _why) in fx.get("type", {}).items():
        if label in by:
            by[label]["type"] = typ
    for label, by_ability in fx.get("replace", {}).items():
        for a in by[label]["abilities"] if label in by else []:
            if a["name"] in by_ability:
                a["lines"] = by_ability[a["name"]]
    for label, extra in fx.get("lines", {}).items():
        if label in by:
            have = {line for a in by[label]["abilities"] for line in a["lines"]}
            by[label]["abilities"] += [a for a in extra if not set(a["lines"]) <= have]
    chg = chg + [dict(a, source="wiki") for a in fx.get("add", []) if a["label"] not in by]
    return sorted(chg, key=lambda c: c["date"] or "", reverse=True)


def array_at(s: str, i: int) -> Any:
    """Parse the JSON array starting at s[i] == '['."""
    depth, instr, esc = 0, False, False
    for j in range(i, len(s)):
        c = s[j]
        if instr:
            esc = not esc and c == "\\"
            if c == '"' and not esc:
                instr = False
            continue
        if c == '"':
            instr = True
        elif c in "[{":
            depth += 1
        elif c in "]}":
            depth -= 1
            if depth == 0:
                return json.loads(s[i : j + 1])


def icon_id(e):
    m = re.search(r"/(\d+)\.png", e.get("iconSrc") or "")
    return m.group(1) if m else None


def patch_notes(label: str) -> dict | None:
    """Every champion, item, rune and system change of one patch ("26.23"), or None before it's out."""
    try:
        s = rsc_payload(get(RPN_PATCH.format(label.replace(".", "-"))))
    except urllib.error.HTTPError as e:
        if e.code == HTTP_NOT_FOUND:
            e.close()
            return None
        raise
    out = {}
    for key in ("champions", "items", "runes", "systems"):
        for m in re.finditer(f'"{key}":\\[', s):
            arr = array_at(s, m.end() - 1)
            if arr and isinstance(arr[0], dict) and "changes" in arr[0]:
                out[key] = [
                    {
                        "name": e["name"],
                        "slug": e.get("slug"),
                        "id": icon_id(e),
                        "type": e.get("type", "change"),
                        "summary": None if e.get("summary") in (None, "$undefined") else e["summary"],
                        "changes": [
                            {"ability": c.get("ability"), "details": c.get("details", [])} for c in e["changes"]
                        ],
                    }
                    for e in arr
                ]
                break
        out.setdefault(key, [])
    return out


def riot_ids(version: str) -> dict[str, dict[str, str]]:
    """Riot's item and rune names -> id, for patch-note entries without an icon ("Bastion Breaker", 26.21)."""
    base = f"https://ddragon.leagueoflegends.com/cdn/{version}/data/en_US/"
    items = {
        norm(v["name"]): i
        for i, v in json.loads(get(base + "item.json"))["data"].items()
        if v.get("maps", {}).get("11")
    }
    runes = {
        norm(r["name"]): str(r["id"])
        for t in json.loads(get(base + "runesReforged.json"))
        for sl in t["slots"]
        for r in sl["runes"]
    }
    return {"item": items, "rune": runes}


COSMETIC = re.compile(r"^bug fix|\bicons?\b|\bvfx\b|\bsfx\b|visual|tooltip|texture|\bskins?\b|chroma|splash art", re.I)


def is_bug_fix(c: dict) -> bool:
    """Nothing a player feels: bug fixes and looks only. Health Potion's 26.23 "icons temporarily changed" for the
    winter map counted as a change that reached him."""
    return all(COSMETIC.search(d) for d in c["details"] or ["bug fix"])


def hits_of(notes: dict | None, build: dict | None, ids: dict | None = None) -> list[dict] | None:
    """The changes in one patch that reach Kha'Zix: his own, his items and runes, and the jungle."""
    if not notes:
        return None
    share = build_share(build)
    out = []
    for e in notes["champions"]:
        if e["slug"] == "khazix":
            out.append({"kind": "champion", **e, "share": 100})
    for kind, key in (("item", "items"), ("rune", "runes")):
        for e in notes[key]:
            iid = (
                e["id"]
                or (ids or {}).get(kind, {}).get(norm(e["name"]))
                or (ids or {}).get(kind, {}).get(norm(e["slug"]))
            )
            v = share.get((kind, iid), 0)
            parts = [c for c in e["changes"] if not is_bug_fix(c)]
            if v >= MIN_SHARE and parts:
                out.append(
                    {"kind": kind, **e, "id": iid, "changes": parts, "type": melee_type(e), "share": round(v, 1)}
                )
    for e in notes["systems"]:
        parts = (
            e["changes"]
            if e["slug"] in JUNGLE_SYSTEMS
            else [c for c in e["changes"] if JUNGLE_WORDS.search(" ".join([c["ability"] or ""] + c["details"]))]
        )
        parts = [c for c in parts if not is_bug_fix(c)]
        if parts:
            out.append({"kind": "jungle", **e, "changes": parts, "share": 100})
    order = {"champion": 0, "item": 1, "rune": 2, "jungle": 3}
    return sorted(out, key=lambda h: (order[h["kind"]], -h["share"]))


def measure(a: dict, b: dict) -> dict:
    """How far his strength moved from patch a to b: win rate minus the average champion's, so a patch
    where everyone's win rate shifts (or the first days of a patch) doesn't count."""
    rel_a, rel_b = a["wr"] - a["avgWr"], b["wr"] - b["avgWr"]
    p = (a["wr"] + b["wr"]) / 200
    se = 100 * (p * (1 - p) * (1 / a["games"] + 1 / b["games"])) ** 0.5
    d = rel_b - rel_a
    return {
        "delta": round(d, 2),
        "se": round(se, 2),
        "relBefore": round(rel_a, 2),
        "relAfter": round(rel_b, 2),
        "games": b["games"],
        "rankBefore": a["rank"],
        "rankAfter": b["rank"],
        "prBefore": a["pr"],
        "prAfter": b["pr"],
        "prDelta": round(b["pr"] - a["pr"], 2),
    }


def next_label(label: str, sched: dict | None) -> str | None:
    """The patch after "26.23" by Riot's schedule ("26.24", or "27.1" over new year), None when Riot hasn't
    listed it."""
    major, minor = map(int, label.split("."))
    return next((n for n in (f"{major}.{minor + 1}", f"{major + 1}.1") if n in (sched or {})), None)


def is_live(label: str, sched: dict | None, today: str) -> bool:
    """Live until Riot's schedule says the next patch is out (Lolalytics can lag a day behind)."""
    nxt = next_label(label, sched)
    return not nxt or today < sched[nxt]


def drift_of(deltas: list[dict], hits: list[list[dict] | None]) -> float:
    """Drift in points from finished patch moves (measure()) and what reached him in each (hits_of(), same order).
    Only moves of patches with nothing in them for him count (no change of his own, no item or rune in
    MIN_SHARE % of his games, no jungle change; unreadable notes count as touched): a real effect is not drift.
    His method-of-moments estimate mean(delta^2) - mean(SE^2) is shrunk toward DRIFT_POOLED^2 (see there)
    before it is clipped at 0."""
    quiet = [m for m, h in zip(deltas, hits, strict=False) if h == []]
    n = len(quiet)
    own = sum(m["delta"] ** 2 - m["se"] ** 2 for m in quiet) / n if n else 0.0
    var = (n * own + DRIFT_PRIOR_PATCHES * DRIFT_POOLED**2) / (n + DRIFT_PRIOR_PATCHES)
    return max(0.0, var) ** 0.5


def verdicts(
    patches: list[dict],
    notes_by_patch: dict,
    ids: dict | None = None,
    sched: dict | None = None,
    today: str | None = None,
) -> tuple[list[dict], float]:
    """One verdict per tracked patch: what reached him, and what it did.
    A move counts only beyond z x sqrt(sampling SE^2 + drift^2): drift is how much he moves between patches on
    his own (meta, other champions), from his finished patches that nothing reached (drift_of). z is DONE_Z for
    a finished patch and LIVE_Z for the live one (looked at again every run). Below that: "same" for a finished
    patch, "unclear" for the live one (it can still settle either way)."""
    today = today or utc_today()
    for i, p in enumerate(patches):
        p["early"] = i == len(patches) - 1 and p["games"] < EARLY_GAMES
    deltas = [measure(a, b) for a, b in itertools.pairwise(patches)]
    hits = [
        hits_of(notes_by_patch.get(to_label(p["patch"])), (patches[i - 1] if i else p)["build"], ids)
        for i, p in enumerate(patches)
    ]
    drift = drift_of(deltas[:-1] or deltas, hits[1:])
    out = []
    for i, p in enumerate(patches):
        label = to_label(p["patch"])
        v = {"patch": p["patch"], "label": label, "hits": hits[i]}
        if i:
            m = deltas[i - 1]
            live = i == len(patches) - 1 and is_live(label, sched, today)
            m["band"] = round((LIVE_Z if live else DONE_Z) * (m["se"] ** 2 + drift**2) ** 0.5, 2)
            if abs(m["delta"]) >= m["band"] and not p["early"]:
                m["verdict"] = "stronger" if m["delta"] > 0 else "weaker"
            else:
                m["verdict"] = "unclear" if live else "same"
            v["measured"] = m
        out.append(v)
    return out, round(drift, 2)


def forecast(
    patches: list[dict], sched: dict | None, direct: str | None, now: dt.datetime, drift: float | None = None
) -> dict | None:
    """Where the live patch's gap (his win rate minus the average champion's) should end, with an 80% range.
    A prior from last patch's gap and his own buff/nerf label, updated with the games so far; the games still to
    come are weighted by w = games so far / games expected (pace so far x patch length from Riot's schedule).
    None when an input is missing, the patch is over, or he got a direct change and has < EARLY_GAMES games.
    With drift (verdicts()), also "band": the move a finished patch with the expected games will need to count as
    real (DONE_Z x sqrt(SE^2 + drift^2)). The 80% range is where the measured number should end, so it leaves
    drift out; the band is what the verdict then compares that number with."""
    try:
        cur, prev = patches[-1], patches[-2]
        label = to_label(cur["patch"])
        start = dt.date.fromisoformat((sched or {}).get(label) or cur["date"])
        nxt = next_label(label, sched)
        end = dt.date.fromisoformat(sched[nxt]) if nxt else start + dt.timedelta(days=14)
        g, last, r = cur["games"], prev["wr"] - prev["avgWr"], cur["wr"] - cur["avgWr"]
        elapsed = (now - dt.datetime.combine(start, dt.time(), dt.UTC)).total_seconds() / 86400
    except (IndexError, KeyError, TypeError, ValueError):
        return None
    if direct not in FC_LABEL:  # unknown (notes not readable yet): wait like a direct change, then use the wide prior
        direct = "change"
    length = (end - start).days
    if not g or elapsed <= 0 or length <= 0 or now.date() >= end or (direct != "none" and g < EARLY_GAMES):
        return None
    m = FC_PRIOR[0] + FC_PRIOR[1] * last + FC_LABEL[direct]
    s2, v = FC_SD[direct] ** 2, WR_VAR_PTS2 / g + FC_TAU**2
    post_var = 1 / (1 / s2 + 1 / v)
    post = post_var * (m / s2 + r / v)
    big_g = g / max(elapsed, 1) * length  # the first day counts as a whole one: a few hours of games make a wild pace
    w = min(1.0, g / big_g)
    f = w * r + (1 - w) * post
    sd = (1 - w) * (post_var + FC_TAU**2 + WR_VAR_PTS2 / max(big_g - g, 1)) ** 0.5
    lo, hi = f - FC_Z80 * sd, f + FC_Z80 * sd
    band = None
    if drift is not None:
        p = (prev["wr"] + cur["wr"]) / 200
        se = 100 * (p * (1 - p) * (1 / prev["games"] + 1 / big_g)) ** 0.5
        band = round(DONE_Z * (se**2 + drift**2) ** 0.5, 2)
    return {
        "patch": cur["patch"],
        "label": label,
        "change": direct,
        "games": g,
        "gamesExpected": round(big_g),
        "gapNow": round(r, 2),
        "gapBefore": round(last, 2),
        "gap": round(f, 2),
        "lo": round(lo, 2),
        "hi": round(hi, 2),
        "delta": round(f - last, 2),
        "deltaLo": round(lo - last, 2),
        "deltaHi": round(hi - last, 2),
        "band": band,
    }


def direct_label(verdict: dict, chg: list[dict]) -> str | None:
    """His own label for a patch (buff, nerf, change or none): the patch notes first, else his change history.
    Bug fixes and looks-only entries count as none. None when the patch notes aren't readable yet and his
    history doesn't list the patch either: the forecast then waits as for a direct change."""
    hits = verdict.get("hits")
    t = next(
        (
            h["type"]
            for h in hits or []
            if h["kind"] == "champion" and not (h.get("changes") and all(is_bug_fix(c) for c in h["changes"]))
        ),
        None,
    )
    t = t or next((c["type"] for c in chg if c["label"] == verdict["label"]), None)
    if t is None:
        return "none" if hits is not None else None
    return "none" if t == "cosmetic" else t if t in FC_LABEL else "change"


def schedule(old: dict | None, today: str | None = None) -> dict[str, str]:
    """Riot's own go-live dates per patch label ({"26.24": "2026-12-09"}). Patches are not always two weeks
    apart (26.24 comes three weeks after 26.23), so the page must not guess. Past dates Riot no longer lists
    are kept from the last run. This page is optional: whatever goes wrong, the old dates stay and the job goes on."""
    old = dict(old or {})
    try:
        page = get(SCHEDULE)
    except Exception as e:
        print(f"riot patch schedule: {e}, keeping the old dates", file=sys.stderr)
        return old
    new = {}
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", page, re.S):
        cells = [text_of(c).strip() for c in re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)]
        if len(cells) < SCHEDULE_CELLS or not re.fullmatch(r"\d\d\.\d\d?", cells[0]):
            continue
        day = SCHEDULE_DAY.search(cells[1])  # the cell can carry a weekday: "January 8, 2026 (Thursday)"
        try:
            date = dt.datetime.strptime(day.group(0), "%B %d, %Y").date().isoformat()
        except (AttributeError, ValueError):
            print(f"riot patch schedule: can't read the date of {cells[0]}: {cells[1]!r}", file=sys.stderr)
            continue
        major, minor = cells[0].split(".")
        new[f"{major}.{int(minor)}"] = date
    if not new:
        print("riot patch schedule: no rows parsed, keeping the old dates", file=sys.stderr)
        return old
    # A future patch Riot dropped or renumbered must not linger; past ones are history.
    today = today or utc_today()
    return {**{k: v for k, v in old.items() if v < today}, **new}


def ddragon() -> dict:
    """Riot's CDN: current version and rune id -> icon path, so the page can show item and rune icons."""
    v = json.loads(get("https://ddragon.leagueoflegends.com/api/versions.json"))[0]
    runes = {}
    for tree in json.loads(get(f"https://ddragon.leagueoflegends.com/cdn/{v}/data/en_US/runesReforged.json")):
        for slot in tree["slots"]:
            for r in slot["runes"]:
                runes[str(r["id"])] = r["icon"]
    return {"version": v, "runeIcons": runes}


def deep_reads(old: dict, patch: str, version: str, today: str | None = None) -> dict:
    """The Insights card (scripts/insights.py): ~15 pages, so once a day per patch; never fails the refresh."""
    today = today or utc_today()
    if (
        old.get("date") == today
        and old.get("patch") == patch
        and not old.get("error")
        and old.get("v") == insights.VERSION
    ):
        return old
    try:
        champs = json.loads(get(f"https://ddragon.leagueoflegends.com/cdn/{version}/data/en_US/champion.json"))["data"]
        items = json.loads(get(f"https://ddragon.leagueoflegends.com/cdn/{version}/data/en_US/item.json"))["data"]
    except Exception as e:
        return {**old, "error": f"ddragon: {e}"[:200]}
    names = {c["key"]: {"name": c["name"], "img": c["id"]} for c in champs.values()}
    item_names = {k: v["name"] for k, v in items.items()}
    return insights.build(old, names, item_names, today)


def lola_history() -> list[dict]:
    """The live patch and every older one Lolalytics still has (up to MAX_PATCHES), oldest first."""
    cur = lola_patch()
    if not cur:
        raise ParseError("lolalytics: no page for the live patch")
    patches = [cur]
    p = cur["patch"]
    while len(patches) < MAX_PATCHES:
        p = prev_patch(p)
        time.sleep(1)
        row = lola_patch(p)
        if not row:  # 404: the end of what Lolalytics keeps
            break
        patches.append(row)
    return patches[::-1]


def main() -> None:
    old = json.loads(OUT.read_text()) if OUT.exists() else {}
    now = dt.datetime.now(dt.UTC)
    today = now.date().isoformat()
    try:
        patches = lola_history()
    except ParseError as e:
        sys.exit(f"{e}, keeping old data")
    cur = patches[-1]

    try:
        chg, dates = changes()
    except ParseError as e:
        sys.exit(f"{e}, keeping old data")
    if len(chg) < MIN_CHANGES_PARSED:
        sys.exit(f"riftpatchnotes: only {len(chg)} changes parsed, keeping old data")
    chg = fix_history(chg)
    for row in patches:  # riftpatchnotes dates the notes; the patch goes live the next day
        d = dates.get(row["patch"])
        row["date"] = (dt.date.fromisoformat(d) + dt.timedelta(days=1)).isoformat() if d else None

    # Patch notes: old patches never change, so only the last two are fetched again.
    cache = old.get("patchNotes", {})
    notes = {}
    for i, row in enumerate(patches):
        label = to_label(row["patch"])
        if label in cache and i < len(patches) - 2:
            notes[label] = cache[label]
        else:
            time.sleep(1)
            notes[label] = patch_notes(label)
    dd = ddragon()
    sched = schedule(old.get("schedule"), today)
    ver, drift = verdicts(patches, notes, riot_ids(dd["version"]), sched, today)
    fc = forecast(patches, sched, direct_label(ver[-1], chg), now, drift)
    ins = deep_reads(old.get("insights") or {}, cur["patch"], dd["version"], today)

    snaps = [s for s in old.get("snapshots", []) if s["date"] != today]
    snaps.append(
        {"date": today, "patch": cur["patch"], "wr": cur["wr"], "pr": cur["pr"], "br": cur["br"], "games": cur["games"]}
    )

    for c in chg:  # riftpatchnotes dates recent patches by their notes, a day before go-live: Riot's schedule wins
        if (sched or {}).get(c["label"]):
            c["date"] = sched[c["label"]]

    data = {
        "champion": "Kha'Zix",
        "lane": "jungle",
        "elo": cur["elo"],
        "updated": now.isoformat(timespec="minutes"),
        "sources": {"stats": LOLA, "changes": RPN, "schedule": SCHEDULE, "wiki": WIKI},
        "patches": patches,
        "changes": chg,
        "verdicts": ver,
        "forecast": fc,
        "ddragon": dd,
        "drift": drift,
        "schedule": sched,
        "patchNotes": notes,
        "snapshots": snaps[-400:],
        "insights": ins,
    }
    write_json(OUT, data)
    print(
        f"{len(patches)} patches ({patches[0]['patch']}..{patches[-1]['patch']}), {len(chg)} changes, "
        f"{sum(len(v['hits'] or []) for v in ver)} hits"
    )


if __name__ == "__main__":
    main()
