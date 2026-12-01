"""Deeper reads of the live patch for the page's Insights card:

- nerf: how far he is from Riot's own nerf and buff lines (Champion Balance Framework), with the odds those
  distances carried in a backtest
- sites: why stat sites print different win rates for him, and what they agree on
- ranks: his win rate in each rank against that rank's average champion
- counters: enemy junglers with small-sample luck taken out (empirical Bayes), and the most useful ban
- items: item win rates against what their completion minute predicts (items finished later win more, mostly
  because you only get that far ahead or that many items in games that are going well)

Standard library only. Each part fails soft: when its page doesn't parse, the last run's value stays if it is
from the same patch, else the part is dropped. Every part carries the patch it was read on.
Pages are fetched at most once a day per patch (fetch.py runs every 6 h).
"""

from __future__ import annotations

import html
import json
import math
import re
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from common import EARLY_GAMES, WR_VAR_PTS2, get, qwik_objects, text_of, utc_today

CID = "121"  # Kha'Zix
BUILD = "https://lolalytics.com/lol/khazix/build/?lane=jungle&tier={}"
TIERLIST = "https://lolalytics.com/lol/tierlist/?lane=all&tier={}"
OPGG = "https://op.gg/lol/champions/khazix/build/jungle"
READINGS = Path(__file__).resolve().parent.parent / "data" / "site-readings.json"
PAUSE = 1.5

# Rank pages: one per rank up to Diamond, then Master+ together (Grandmaster and Challenger alone are a few
# hundred games a patch, too few to read).
RANKS = [
    ("iron", "Iron"),
    ("bronze", "Bronze"),
    ("silver", "Silver"),
    ("gold", "Gold"),
    ("platinum", "Platinum"),
    ("emerald", "Emerald"),
    ("diamond", "Diamond"),
    ("master_plus", "Master+"),
]

# Riot's Champion Balance Framework as updated 2020-06-30 (dev-balance-framework-update; the numbers are images
# there, text via devtrackers.gg). Nerf when over the line in ANY group, buff only when under in ALL.
# The win-rate line slides from hi to lo as the ban rate goes from `from` to `to` (%).
FRAMEWORK = {
    "low": {"name": "Iron to Gold", "hi": 54.0, "lo": 52.5, "from": 7.0, "to": 35.0},
    "high": {"name": "Platinum to Diamond 3", "hi": 53.5, "lo": 52.0, "from": 0.0, "to": 35.0},
    # Elite is also over when banned in more than half of games on this patch and the one before.
    "elite": {"name": "Diamond 2 and up", "hi": 54.0, "lo": 52.5, "from": 7.0, "to": 35.0, "ban": 50.0},
}
BUFF_WR = 48.5  # win rate in Iron to Diamond 3
BUFF_PRESENCE = 7.5  # pick + ban rate in Diamond 2 and up (pro play, the third buff line, is not read here)
FRAMEWORK_SOURCE = "https://www.leagueoflegends.com/en-us/news/dev/dev-balance-framework-update/"
# Lolalytics tier lists the groups are cut from: all - platinum_plus = Iron to Gold, platinum_plus - d2_plus =
# Platinum to Diamond 3, d2_plus = Diamond 2 and up.
GROUP_TIERS = ("all", "platinum_plus", "d2_plus")
# Backtest (scripts/research/backtest.py, 2026-12-01): champion-patches 16.13-16.21, nerfed in one of the next two
# patches (Riot's "nerf" label; mixed "change" entries not counted), by distance in points to the nearest nerf
# line. (from, to, nerfed, of, ...)
# Bins 0.5 pts wider or narrower move the odds by a few points (backtest prints it); read them as "about".
NERF_BINS = [
    (0, 99, 6, 11, 5, 5),
    (-1, 0, 9, 68, 20, 6),
    (-2, -1, 20, 250, 61, 12),
    (-4, -2, 38, 913, 136, 22),
    (-99, -4, 9, 315, 62, 5),
]  # + distinct champions in the bin, distinct champions nerfed
NERF_BASE = (82, 1557)
BUFF_ALL_UNDER = (28, 161)  # under both buff lines: buffed within two patches (all champion-patches: 137/1,557)
VERSION = 4  # bump when the shape of the output changes: fetch.py then re-reads the same day
EARLY = EARLY_GAMES  # games: under this the patch is a day or two old and every read here is early
# Counters card: a matchup with this many games is solid enough to rank as hardest or easiest.
SOLID_MATCHUP_GAMES = 300
# A "fluke": a thinner matchup (this many games and up) whose raw win rate the shrinkage moved by this many points.
FLUKE_MIN_GAMES = 50
FLUKE_SHRINK_PTS = 5
MIN_SHRINK_ROWS = 5  # fewer matchups with enough games can't estimate the true spread
Z95 = 1.96  # a matchup or ban is shown only when its shrunk 95% interval leaves out 0
# Items: Benjamini-Hochberg false discovery rate over all items tested at once (docs/methods.md, "Items vs finish
# minute"): of the items drawn as better or worse than their timing, at most this share is expected to be luck.
ITEM_FDR = 0.05
MIN_TIMED_ITEMS = 6  # finished items needed to fit win rate vs finish minute with one left out
# Items people buy into specific enemies (healing, shields, magic damage): their win rate says more about
# those games than about the item.
REACTIVE = {6695, 3033, 3123, 6609, 3156}


# ---------- parsing ----------


def qwik(h: str) -> tuple[list, Callable[[Any], Any]]:
    """All Qwik objects of a Lolalytics page and a resolver for base-36 references. ValueError without them."""
    q = qwik_objects(h)
    if not q:
        raise ValueError("no qwik/json")
    return q


def page_avg(h):
    """The rank's average champion win rate, from the page's own sentence ("Average Emerald+ Win Rate: 51.68%").
    Never header.avgWr / avgWrDelta: those are this champion's win rate at the game-averaged tier (Lolalytics'
    "Game Avg WR") and its difference to the shown one, not the rank's average champion."""
    m = re.search(r"Average [\w+ ]+ Win Rate:\s*([\d.]+)", text_of(h))
    if not m:
        raise ValueError("no average win rate")
    return float(m.group(1))


def build_page(h):
    """Header numbers plus the raw blocks the parts below need."""
    objs, r = qwik(h)
    root = next(o for o in objs if isinstance(o, dict) and "popularItem" in o)
    hd = r(root["header"])
    return {
        "patch": hd["patch"],
        "wr": hd["wr"],
        "games": r(root["n"]),
        "tier": hd["tier"],
        "avg": page_avg(h),
        "enemy": r(root["enemy"]).get("jungle", []),
        "items": r(root["popularItem"]),
    }


def tierlist(h):
    """Per-champion rows of a Lolalytics tier list (lane=all: each champion's main lane) and the page average."""
    objs, r = qwik(h)
    rows = {}
    for o in objs:
        if isinstance(o, dict) and "row" in o and "cid" in o:
            rows.setdefault(str(r(o["cid"])), r(o["row"]))
    got = re.search(r"Patch (\d+\.\d+)", text_of(h))
    return {"rows": rows, "avg": page_avg(h), "patch": got.group(1) if got else None}


def opgg(h):
    """op.gg's one-line summary:
    "141,619 games (Ranked Solo/Duo, Emerald+, ...) ... Win rate 49.41% (95% CI ±0.3 pp)"."""
    meta = re.search(r'<meta name="description" content="([^"]*)"', h)
    t = html.unescape(meta.group(1)) + " " + text_of(h) if meta else text_of(h)
    wr = re.search(r"Win rate ([\d.]+)% \(95% CI ±([\d.]+)", t)
    games = re.search(r"([\d,]+) games \(Ranked Solo/Duo, ([\w+]+)", t)
    tier = re.search(r"Patch [\d.]+ (\d) Tier", t)
    patch = re.search(r"patch (\d+\.\d+)", html.unescape(meta.group(1)) if meta else t, re.I)
    if not (wr and games):
        raise ValueError("op.gg summary not found")
    return {
        "wr": float(wr.group(1)),
        "ci": float(wr.group(2)),
        "games": int(games.group(1).replace(",", "")),
        "filter": games.group(2),
        "tier": f"Tier {tier.group(1)}" if tier else None,
        "patchSeen": patch.group(1) if patch else None,
    }


# ---------- math ----------


def se_pts(p, n):
    """Sampling error of a win rate in points (p in %)."""
    q = p / 100
    return math.sqrt(q * (1 - q) / n) * 100 if n else None


def wilson(k, n, z=1.96):
    """95% interval of k out of n, in %."""
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return round((c - h) * 100), round((c + h) * 100)


def nerf_line(br, f):
    """Riot's win-rate line for ban rate br: f["hi"] up to f["from"] % bans, sliding to f["lo"] at f["to"] %."""
    x = min(max((br - f["from"]) / (f["to"] - f["from"]), 0), 1)
    return f["hi"] - (f["hi"] - f["lo"]) * x


def _counts(tl):
    """A tier list as counts per champion: games, wins, bans; plus the bracket's games (games / pick rate)."""
    rows = {
        c: r
        for c, r in tl["rows"].items()
        if all(isinstance(r.get(k), (int, float)) for k in ("wr", "pr", "br", "games")) and r["games"] > 0
    }
    tot = sorted(r["games"] * 100 / r["pr"] for r in rows.values() if r["pr"] > 0)
    if not tot:
        raise ValueError("empty tier list")
    total = tot[len(tot) // 2]
    return total, {
        c: (r["games"], r["games"] * r["wr"] / 100, r["br"] / 100 * total, r.get("lane")) for c, r in rows.items()
    }


def groups(lists):
    """lists: tier -> tierlist() for GROUP_TIERS. Cuts Riot's groups out of Lolalytics' nested brackets by
    subtraction. Returns group -> {"rows": champion -> (win rate vs the group's average champion + 50, ban %,
    pick + ban %, games), "games": bracket games}. Win rates are set against the average champion of the same
    games because Lolalytics files a game under each player's own rank, so a bracket's average is not 50."""
    T, C = zip(*(_counts(lists[t]) for t in GROUP_TIERS), strict=True)
    blocks = {"low": (0, 1), "high": (1, 2), "elite": (2, None), "irond3": (0, 2)}
    out = {}
    for g, (a, b) in blocks.items():
        total = T[a] - (T[b] if b is not None else 0)
        cnt = {}
        for c, (n_a, w_a, k_a, lane) in C[a].items():
            n2, w2, k2 = 0, 0, 0
            if b is not None:
                n2, w2, k2, lane2 = C[b].get(c, (0, 0, 0, lane))
                if lane2 != lane:  # tier lists show each champion's main lane, which can differ by bracket
                    continue
            n, w, k = n_a - n2, w_a - w2, k_a - k2
            if n > 0:
                cnt[c] = (n, w, max(k, 0))
        avg = sum(w for _, w, _ in cnt.values()) / sum(n for n, _, _ in cnt.values()) * 100
        out[g] = {
            "games": total,
            "rows": {
                c: (w / n * 100 - avg + 50, k / total * 100, (n + k) / total * 100, n) for c, (n, w, k) in cnt.items()
            },
        }
    return out


def framework(gr, cid, prev_elite_br=None, min_games=1000):
    """Distance of one champion to each nerf line (wr - line, points) and the buff checks. None when too few games."""
    aud = []
    for g, f in FRAMEWORK.items():
        r = gr[g]["rows"].get(cid)
        if not r or r[3] < min_games:
            continue
        wr, br, _, n = r
        line = nerf_line(br, f)
        a = {
            "group": g,
            "name": f["name"],
            "wr": round(wr, 2),
            "line": round(line, 2),
            "gap": round(wr - line, 2),
            "br": round(br, 1),
            "games": round(n),
        }
        if f.get("ban") and br > f["ban"] and (prev_elite_br or 0) > f["ban"]:
            a["banRule"] = True
            a["gap"] = max(a["gap"], 0.01)
        aud.append(a)
    if not aud:
        return None
    lo = gr["irond3"]["rows"].get(cid)
    el = gr["elite"]["rows"].get(cid)
    buff = [
        {
            "name": "Iron to Diamond 3",
            "what": "win rate",
            "value": round(lo[0], 2) if lo else None,
            "line": BUFF_WR,
            "under": bool(lo) and lo[0] < BUFF_WR,
        },
        {
            "name": "Diamond 2 and up",
            "what": "picked or banned",
            "value": round(el[2], 1) if el else None,
            "line": BUFF_PRESENCE,
            "under": bool(el) and el[2] < BUFF_PRESENCE,
        },
    ]
    return {
        "groups": aud,
        "near": max(aud, key=lambda a: a["gap"]),
        "buff": buff,
        "buffAll": all(b["under"] for b in buff),
    }


def nerf_odds(lists, prev_elite_br=None):
    """Where he stands on Riot's lines this patch, and how often champions that close got nerfed (backtest)."""
    fw = framework(groups(lists), CID, prev_elite_br)
    if not fw:
        raise ValueError("too few games in every group")
    gap = fw["near"]["gap"]
    lo, hi, k, n, champs, nerfed = next(b for b in NERF_BINS if b[0] < gap <= b[1])
    return {
        "groups": fw["groups"],
        "nearest": fw["near"]["name"],
        "gap": gap,
        "odds": round(k / n * 100),
        "oddsRange": wilson(k, n),
        "oddsOf": [k, n],
        "oddsChamps": champs,
        "oddsNerfed": nerfed,
        "banRule": any(a.get("banRule") for a in fw["groups"]),
        "bin": [lo, hi],
        "base": round(NERF_BASE[0] / NERF_BASE[1] * 100, 1),
        "baseOf": list(NERF_BASE),
        "buff": fw["buff"],
        "buffAll": fw["buffAll"],
        "buffOdds": round(BUFF_ALL_UNDER[0] / BUFF_ALL_UNDER[1] * 100) if fw["buffAll"] else None,
        "buffOf": list(BUFF_ALL_UNDER),
        "source": FRAMEWORK_SOURCE,
    }


def shrink(rows, center=0.0, min_games=200):
    """Empirical Bayes. rows: [(value in points, games)], each value's sampling variance ~ WR_VAR_PTS2/games
    pts^2 (a win rate near 50%). Pulls each value toward `center` by how noisy it is next to the true spread, estimated
    from rows with min_games or more. Returns (true spread sd, average noise sd, rows used, shrunk values)."""
    obs = [(v, n) for v, n in rows if n >= min_games]
    if len(obs) < MIN_SHRINK_ROWS:
        raise ValueError("too few matchups to estimate the spread")
    var = sum((v - center) ** 2 for v, _ in obs) / len(obs)
    noise = sum(WR_VAR_PTS2 / n for _, n in obs) / len(obs)
    tau2 = max(var - noise, 1e-6)
    out = [center + tau2 / (tau2 + WR_VAR_PTS2 / n) * (v - center) for v, n in rows]
    return math.sqrt(tau2), math.sqrt(noise), len(obs), out


def shrunk_sd(spread, n):
    """Posterior sd of a value shrunk by shrink() (normal-normal): true spread sd `spread`, n games."""
    tau2, s2 = spread * spread, WR_VAR_PTS2 / n
    return math.sqrt(tau2 * s2 / (tau2 + s2))


def bh(pvals, q):
    """Benjamini-Hochberg: which of the p-values are discoveries at false discovery rate q."""
    order = sorted(range(len(pvals)), key=lambda i: pvals[i])
    k = max((r for r, i in enumerate(order, 1) if pvals[i] <= r / len(pvals) * q), default=0)
    keep = set(order[:k])
    return [i in keep for i in range(len(pvals))]


def counters(enemy, base, names):
    """Enemy junglers. names: champion key -> {"name", "img"} (ddragon). Lolalytics rows: [champion id, his win
    rate vs them, his wr - (100 - their wr), matchup effect with both champions' overall strength taken out,
    meet % (sums to 100), games]. Ranked by the matchup effect (shrunk): who is hard for HIM, not who is strong
    in general. Hardest and easiest list only matchups whose shrunk effect is clear of 0 (95%, "clear"): fewer
    than three, or none, when the rest could be luck. A ban is ranked by what it gives back, how often you meet
    them x how much below his average he wins there, among those where that deficit is clear of 0 ("banClear")."""
    rows = [e for e in enemy if e[5] > 0]
    spread, noise, used, eff = shrink([(e[3], e[5]) for e in rows])
    wspread, _, _, wrs = shrink([(e[1] - base, e[5]) for e in rows])
    out = []
    for e, f, w in zip(rows, eff, wrs, strict=True):
        c = names.get(str(e[0])) or {"name": str(e[0]), "img": None}
        sd, wsd = shrunk_sd(spread, e[5]), shrunk_sd(wspread, e[5])
        out.append(
            {
                "id": e[0],
                "name": c["name"],
                "img": c["img"],
                "raw": e[1],
                "wr": round(base + w, 1),
                "rawEffect": round(e[3], 2),
                "effect": round(f, 2),
                "sd": round(sd, 2),
                "clear": abs(f) > Z95 * sd,
                "games": e[5],
                "meet": e[4],
                "banValue": round(e[4] / 100 * -w, 3),
                "banClear": -w > Z95 * wsd,
            }
        )
    big = [o for o in out if o["games"] >= SOLID_MATCHUP_GAMES and o["clear"]]
    hard = sorted((o for o in big if o["effect"] < 0), key=lambda o: o["effect"])[:3]
    easy = sorted((o for o in big if o["effect"] > 0), key=lambda o: -o["effect"])[:3]
    flukes = sorted(
        [
            o
            for o in out
            if FLUKE_MIN_GAMES <= o["games"] < SOLID_MATCHUP_GAMES and abs(o["raw"] - o["wr"]) >= FLUKE_SHRINK_PTS
        ],
        key=lambda o: -abs(o["raw"] - o["wr"]),
    )[:3]
    bans = sorted((o for o in out if o["banClear"]), key=lambda o: -o["banValue"])[:3]
    return {
        "base": base,
        "spread": round(spread, 2),
        "noise": round(noise, 2),
        "used": used,
        "hardest": hard,
        "easiest": easy,
        "flukes": flukes,
        "bans": bans,
    }


def _wls(pts):
    """Games-weighted line wr ~ minute. Returns (slope, intercept, residual variance of an average-games item,
    sum of weights, weighted mean minute, weighted Sxx)."""
    mg = sum(i[3] for i in pts) / len(pts)
    w = [i[3] / mg for i in pts]
    sw = sum(w)
    mx = sum(wi * i[4] for wi, i in zip(w, pts, strict=True)) / sw
    my = sum(wi * i[1] for wi, i in zip(w, pts, strict=True)) / sw
    sxx = sum(wi * (i[4] - mx) ** 2 for wi, i in zip(w, pts, strict=True))
    if sxx <= 0:
        raise ValueError("all items finish at the same minute")
    slope = sum(wi * (i[4] - mx) * (i[1] - my) for wi, i in zip(w, pts, strict=True)) / sxx
    icpt = my - slope * mx
    s2 = sum(wi * (i[1] - icpt - slope * i[4]) ** 2 for wi, i in zip(w, pts, strict=True)) / (len(pts) - 2)
    return slope, icpt, s2, sw, mx, sxx


def item_timing(items, names, min_games=2000):
    """Items: [id, wr, pick %, games, completion minute]. Fits wr ~ minute over his most-built finished items,
    weighted by games. Each item is set against a line fitted WITHOUT it (so an item alone at its minute can't
    pull the line to itself). "clear" = further than 2 x (its sampling error and that line's error at its
    minute) combined; "ci" is that same half-width, for the whisker. "clear" = the gap survives a
    Benjamini-Hochberg pass at ITEM_FDR over all items tested ("p": two-sided, z = gap / (ci / 2))."""
    pts = [i for i in items if i[3] >= min_games and i[4]]
    if len(pts) < MIN_TIMED_ITEMS:
        raise ValueError("too few finished items")
    slope, _, s2, _, _, _ = _wls(pts)
    rows = []
    for j, i in enumerate(pts):
        sl, ic, s2j, sw, mx, sxx = _wls(pts[:j] + pts[j + 1 :])
        exp = ic + sl * i[4]
        r = i[1] - exp
        se = se_pts(i[1], i[3])
        ci = 2 * math.sqrt(se * se + s2j * (1 / sw + (i[4] - mx) ** 2 / sxx))
        p = math.erfc(abs(r) / (ci / 2) / math.sqrt(2))
        rows.append(
            {
                "id": i[0],
                "name": names.get(str(i[0]), str(i[0])),
                "wr": i[1],
                "minute": i[4],
                "share": i[2],
                "games": i[3],
                "expected": round(exp, 1),
                "vs": round(r, 1),
                "se": round(se, 2),
                "ci": round(ci, 2),
                "p": p,
                "reactive": i[0] in REACTIVE,
            }
        )
    for row, keep in zip(rows, bh([row["p"] for row in rows], ITEM_FDR), strict=True):
        row["clear"] = keep
        row["p"] = round(row["p"], 4)
    rows.sort(key=lambda x: -x["vs"])
    return {"slope": round(slope, 2), "sd": round(math.sqrt(s2), 1), "fdr": ITEM_FDR, "items": rows}


def rank_curve(pages):
    """pages: [(label, build_page())]. His win rate minus each rank's average champion, with sampling error."""
    out = []
    for label, p in pages:
        if not p.get("games"):
            continue
        out.append(
            {
                "rank": label,
                "wr": p["wr"],
                "avg": p["avg"],
                "vs": round(p["wr"] - p["avg"], 2),
                "games": p["games"],
                "se": round(se_pts(p["wr"], p["games"]), 2),
            }
        )
    return out


def sites(emerald, plat, allr, op, readings):
    """The same patch as each site prints it, and against the average champion of the same games ("fair").
    Lolalytics files a game under each player's own rank, so its bracket average is not 50 and it prints that
    average. op.gg doesn't print its average champion's win rate, so its fair number is unknown."""
    rows = [
        {
            "site": "Lolalytics",
            "filter": f"{label}, ranked solo/duo, jungle",
            "wr": p["wr"],
            "tier": p["tier"],
            "avg": p["avg"],
            "fair": round(p["wr"] - p["avg"] + 50, 2),
            "games": p["games"],
            "live": True,
            "url": BUILD.format(t),
        }
        for label, t, p in (
            ("Emerald+", "emerald_plus", emerald),
            ("Platinum+", "platinum_plus", plat),
            ("All ranks", "all", allr),
        )
    ]
    if op:
        rows.append(
            {
                "site": "op.gg",
                "filter": f"{op['filter']}, ranked solo/duo, jungle",
                "wr": op["wr"],
                "tier": op["tier"],
                "avg": None,
                "fair": None,
                "games": op["games"],
                "ci": op["ci"],
                "live": True,
                "url": OPGG,
            }
        )
    for r in readings:  # read by hand on a past day; only shown while that patch is live
        if r.get("patch") == emerald["patch"]:
            rows.append({**r, "live": False})
    fair = [r["fair"] for r in rows if r.get("fair") is not None]
    return {"rows": rows, "fairLow": min(fair), "fairHigh": max(fair)}


# ---------- run ----------


def fetch_all():
    def pause():
        time.sleep(PAUSE)

    em = build_page(get(BUILD.format("emerald_plus")))
    pause()
    ranks = []
    for tier, label in RANKS:
        ranks.append((label, build_page(get(BUILD.format(tier)))))
        pause()
    plat = build_page(get(BUILD.format("platinum_plus")))
    pause()
    allr = build_page(get(BUILD.format("all")))
    pause()
    lists = {}
    for t in GROUP_TIERS:
        lists[t] = tierlist(get(TIERLIST.format(t)))
        pause()
    pages = [em, plat, allr] + [p for _, p in ranks] + list(lists.values())
    seen = {p["patch"] for p in pages}
    if seen != {em["patch"]}:
        raise ValueError(f"pages on different patches: {sorted(map(str, seen))}")
    prev_br = None
    el = lists["d2_plus"]["rows"].get(CID) or {}
    if (el.get("br") or 0) > FRAMEWORK["elite"]["ban"]:  # the two-patch ban rule needs the patch before
        major, minor = em["patch"].split(".")
        if int(minor) > 1:  # at a season's first patch the one before has another major number: skip the rule
            want = f"{major}.{int(minor) - 1}"
            prev = tierlist(get(TIERLIST.format("d2_plus") + f"&patch={want}"))
            if prev["patch"] == want:
                prev_br = (prev["rows"].get(CID) or {}).get("br")
    try:
        op = opgg(get(OPGG))
        if op.get("patchSeen") != em["patch"]:
            op = None
    except Exception:
        op = None
    return em, ranks, plat, allr, lists, op, prev_br


def load_readings(path: Path | None = None) -> list[dict]:
    """The hand-read site rows (data/site-readings.json by default), [] when there are none."""
    path = path or READINGS
    if not path.exists():
        return []
    rows = json.loads(path.read_text())
    if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
        raise ValueError(f"{path.name}: expected a list of objects")
    return rows


def build(old: dict, names: dict, item_names: dict, today: str | None = None) -> dict:
    """old: last run's insights (or {}). today: the run's UTC date (YYYY-MM-DD), default now.
    Returns new insights; never raises."""
    today = today or utc_today()
    try:
        em, ranks, plat, allr, lists, op, prev_br = fetch_all()
    except Exception as e:  # a site changed or is down: keep what we had
        err = f"{type(e).__name__}: {e}"[:200]
        return {**old, "error": err} if old else {"error": err}
    out = {"v": VERSION, "date": today, "patch": em["patch"], "games": em["games"], "early": em["games"] < EARLY}
    try:
        readings = load_readings()
    except Exception as e:  # a bad hand edit must not cost the live rows
        print(f"insights: site readings unreadable, {type(e).__name__}: {e}", file=sys.stderr)
        out.setdefault("errors", {})["siteReadings"] = f"{type(e).__name__}: {e}"[:200]
        readings = []
    parts = {
        "nerf": lambda: nerf_odds(lists, prev_br),
        "sites": lambda: sites(em, plat, allr, op, readings),
        "ranks": lambda: rank_curve(ranks),
        "counters": lambda: counters(em["enemy"], em["wr"], names),
        "items": lambda: item_timing(em["items"], item_names),
    }
    for k, f in parts.items():
        try:
            v = f()
            out[k] = {**(v if k != "ranks" else {"rows": v}), "patch": em["patch"], "date": today}
        except Exception as e:
            # Only a part of the same shape: an older VERSION would be stamped with the new one.
            if old.get("v") == VERSION and isinstance(old.get(k), dict) and old[k].get("patch") == em["patch"]:
                out[k] = old[k]
            out.setdefault("errors", {})[k] = f"{type(e).__name__}: {e}"[:200]
    return out
