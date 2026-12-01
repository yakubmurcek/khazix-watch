"""Build data/climb.json for the page's "Climb in your rank" card from the climb-levers research rows.

    python3 scripts/climb_card.py [research.json] [out.json]

Per rank three tiles:
- ban: the ban worth most per game
- skills: the skill max order that beats the default, or the default when nothing beats it
- watch: the biggest draft danger the player can react to

A row counts only when it is a Kha'Zix finding: it beats sampling noise after the FDR pass over every test
(survives_fdr), is kha-specific or kha-leaning (worst/best of 9 junglers), replicates on 16.13-16.20 and is a
lever (not a descriptive row or a negative ban). One exception, by design: when a rank has no such draft
danger, the watch tile falls back to the strongest teammate/enemy row that beats noise but was never checked
against other junglers ("real, specificity unchecked"), and says so (checked: false).

Standard library only, no network. Rerun after the research JSON changes.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

from common import to_label, write_json

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "docs" / "research" / "climb-levers-2026-12-01.json"
OUT = ROOT / "data" / "climb.json"
RANKS = ["Iron-Silver", "Gold-Plat", "Emerald", "Diamond", "Master+"]
DEFAULT_ORDER = "QWE"  # his most common max order in every rank (86% of Emerald games)
Z95 = 1.96

# Data Dragon ids that don't follow "drop spaces, dots and the apostrophe, lower-case what follows it".
DDRAGON = {
    "Kog'Maw": "KogMaw",
    "Rek'Sai": "RekSai",
    "Wukong": "MonkeyKing",
    "LeBlanc": "Leblanc",
    "Nunu & Willump": "Nunu",
    "Renata Glasc": "Renata",
    "Fiddlesticks": "Fiddlesticks",
}

# "his WR vs Yuumi -3.81 +- 0.82 vs his other games" in a ban row's note: the matchup itself, with its SE.
MATCHUP = re.compile(r"his WR vs (.+?) ([+-]?\d+(?:\.\d+)?) \+- (\d+(?:\.\d+)?)")
# The research window in game versions: "16.13-16.20".
WINDOW = re.compile(r"(\d+\.\d+)-(\d+\.\d+)")


def ddragon_id(name):
    if name in DDRAGON:
        return DDRAGON[name]
    head, _, tail = name.partition("'")
    return re.sub(r"[^A-Za-z]", "", head + tail.lower())


def champ(name):
    return {"name": name, "img": ddragon_id(name)}


def strict(r):
    rep = r.get("replication_16_13_20") or {}
    return bool(
        r.get("survives_fdr")
        and (r.get("kha_specific") or r.get("kha_leaning"))
        and rep.get("ok")
        and r.get("is_lever")
    )


def unchecked(r):
    """Beats noise after FDR, but no control junglers to compare with (teammate rows)."""
    return bool(
        r.get("survives_fdr")
        and r.get("is_lever")
        and not r.get("vsControls")
        and r.get("grade", "").startswith("real, specificity unchecked")
    )


def grade_word(r):
    return "kha-specific" if r.get("kha_specific") else "kha-leaning" if r.get("kha_leaning") else "unchecked"


def others(r):
    vc = r.get("vsControls") or {}
    return round(vc["ctrlMean"], 2) if "ctrlMean" in vc else None


def matchup(r):
    """(enemy name, his WR vs them minus his other games, SE) from a ban row's note, else None."""
    m = MATCHUP.search(r.get("note", ""))
    return (m.group(1), float(m.group(2)), float(m.group(3))) if m else None


def ban_name(lever):
    """'Ban Kai'Sa (bot)' -> ("Kai'Sa", "bot")."""
    m = re.match(r"Ban (.+?)(?: \((\w+)\))?$", lever)
    return (m.group(1), m.group(2)) if m else (lever, None)


def faces(lever):
    """Champions a draft row names: 'ally Zed or Yasuo mid', 'enemy engage support (Alistar, Leona, ...)',
    'ally support Nautilus'. Groups without names (ally engage support) give []."""
    m = re.search(r"\(([^)]+)\)", lever)
    if m:
        return [champ(n.strip()) for n in m.group(1).split(",")]
    m = re.match(
        r"(?:ally|enemy) (?:support |jungle |top |mid |bot )?(.+?)(?: (?:top|jungle|mid|bot|support))?$", lever
    )
    if not m or re.search(r"\b(engage|peel|AP|AD|mage|tank)\b", m.group(1)):
        return []
    return [champ(n.strip()) for n in m.group(1).split(" or ")]


def pick_ban(rows):
    bans = [r for r in rows if r["family"] == "ban" and strict(r) and r["per_game"] > 0]
    bans.sort(key=lambda r: -r["per_game"])
    if not bans:
        return None
    out = []
    for r in bans[:3]:
        name, lane = ban_name(r["lever"])
        mu = matchup(r)
        out.append(
            {
                **champ(name),
                "lane": lane,
                "perGame": round(r["per_game"], 2),
                "ci": [r["ci_low"], r["ci_high"]],
                "meet": round(r["applies"] * 100, 1),
                "vs": round(mu[1], 1) if mu else None,
                "othersVs": others(r),
                "grade": grade_word(r),
            }
        )
    best = out[0]
    best["next"] = [{"name": o["name"], "img": o["img"], "perGame": o["perGame"]} for o in out[1:]]
    return best


def pick_skills(rows):
    s = [r for r in rows if r["family"] == "skill order" and strict(r) and r["effect"] > 0]
    if not s:
        return {"order": DEFAULT_ORDER, "default": DEFAULT_ORDER, "edge": None}
    r = max(s, key=lambda r: r["effect"])
    order, _, base = r["lever"].partition(" instead of ")
    return {
        "order": order.strip(),
        "default": base.strip() or DEFAULT_ORDER,
        "edge": round(r["effect"], 2),
        "ci": [r["ci_low"], r["ci_high"]],
        "othersLeaving": others(r),
        "grade": grade_word(r),
        "winMore": "win-more" in r.get("note", ""),
    }


def label(lever):
    """'enemy engage support (Alistar, ...)' -> 'Enemy engage support'; 'ally Zed or Yasuo mid' as is, capitalised."""
    t = re.sub(r"\s*\([^)]*\)", "", lever).strip()
    t = re.sub(r"^(ally|enemy) support (.+)$", r"\1 \2 (support)", t)
    return t[:1].upper() + t[1:]


def watch_rows(rows):
    """Danger candidates: strict draft rows that hurt, and kha-specific bans read as the matchup itself
    (only those passed the controls' real spread, so the matchup is the finding, not the ban value)."""
    out = []
    for r in rows:
        if r["family"] == "draft" and strict(r) and r["effect"] < 0:
            out.append(
                {
                    "side": r["lever"].split()[0],
                    "what": label(r["lever"]),
                    "champs": faces(r["lever"]),
                    "effect": round(r["effect"], 2),
                    "ci": [r["ci_low"], r["ci_high"]],
                    "share": round(r["applies"] * 100, 1),
                    "others": others(r),
                    "grade": grade_word(r),
                    "checked": True,
                    "_rank": 0 if r.get("kha_specific") else 1,
                }
            )
        elif r["family"] == "ban" and r.get("kha_specific") and strict(r) and matchup(r):
            name, vs, se = matchup(r)
            out.append(
                {
                    "side": "enemy",
                    "what": f"Enemy {name}",
                    "champs": [champ(name)],
                    "effect": round(vs, 2),
                    "ci": [round(vs - Z95 * se, 1), round(vs + Z95 * se, 1)],
                    "share": round(r["applies"] * 100, 1),
                    "others": others(r),
                    "grade": "kha-specific",
                    "checked": True,
                    "_rank": 0,
                }
            )
    return out


def pick_watch(rows):
    cands = watch_rows(rows)
    if not cands:  # the one relaxed tile: teammate rows have no control junglers
        cands = [
            {
                "side": r["lever"].split()[0],
                "what": label(r["lever"]),
                "champs": faces(r["lever"]),
                "effect": round(r["effect"], 2),
                "ci": [r["ci_low"], r["ci_high"]],
                "share": round(r["applies"] * 100, 1),
                "others": None,
                "grade": "unchecked",
                "checked": False,
                "_rank": 2,
            }
            for r in rows
            if r["family"] == "draft" and unchecked(r) and r["effect"] < 0 and faces(r["lever"])
        ]
    if not cands:
        return None
    best = min(cands, key=lambda c: (c["_rank"], c["effect"]))
    best.pop("_rank")
    return best


def window_labels(window: str) -> tuple[str, str]:
    """'16.13-16.20' (game versions) -> ('26.13', '26.20'), the names players use."""
    m = WINDOW.match(window)
    if not m:
        raise ValueError(f"research window {window!r} is not 'A.B-C.D'")
    return to_label(m.group(1)), to_label(m.group(2))


def build(research: dict) -> dict:
    """The card's data from the research JSON: per rank the ban, skill order and watch tiles."""
    meta = research["meta"]
    lo, hi = window_labels(meta["window"])
    out = {
        "generated": meta["generated"],
        "stamp": f"Patches {lo}–{hi} · jungle, per rank · Lolalytics",
        "source": "docs/research/climb-levers-2026-12-01.json",
        "ranks": {},
    }
    for rank in RANKS:
        rows = research["ranks"][rank]
        summ = meta["summary"].get(rank, {})
        out["ranks"][rank] = {
            "games": summ.get("games"),
            "ban": pick_ban(rows),
            "skills": pick_skills(rows),
            "watch": pick_watch(rows),
        }
    return out


def main(argv: list[str]) -> None:
    args = argv[1:]
    src = Path(args[0]) if args else SRC
    dst = Path(args[1]) if len(args) > 1 else OUT
    data = build(json.loads(src.read_text()))
    write_json(dst, data)
    for rank, r in data["ranks"].items():
        b, s, w = r["ban"], r["skills"], r["watch"]
        print(
            f"{rank:12} ban {b and b['name']} +{b and b['perGame']} | {s['order']} {s['edge']} | "
            f"watch {w and w['what']} {w and w['effect']} ({w and w['grade']})"
        )


if __name__ == "__main__":
    main(sys.argv)
