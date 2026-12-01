#!/usr/bin/env python3
"""Deep-dive 3, item 2: Kha'Zix "danger map". For common squishy targets (ADCs, mids) and each minute, can his
most common 26.23 build kill them with one isolated full combo, and how wide is that answer over the things we
don't know (his level vs theirs, an armor item, keystone)?

Reuses killmath.py (round 1) for the kit, items and combo, so the two can't drift apart.

Usage: python3 scripts/research/d3_danger.py H3_RAW_DIR OUT_DIR
"""
import itertools
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import killmath as km  # noqa: E402

VERSION = "16.23"
ADCS = ["Jinx", "Kai'Sa", "Ezreal", "Caitlyn", "Jhin", "Miss Fortune", "Ashe", "Smolder", "Vayne", "Xayah", "Lucian",
        "Draven", "Sivir", "Tristana", "Samira", "Varus", "Kog'Maw", "Twitch", "Aphelios", "Zeri"]
MIDS = ["Ahri", "Syndra", "Orianna", "Viktor", "Yone", "Yasuo", "Sylas", "Akali", "Zed", "Katarina", "LeBlanc", "Vex",
        "Hwei", "Aurora", "Lux", "Veigar", "Annie", "Malzahar", "Taliyah", "Ekko", "Twisted Fate", "Kassadin", "Mel",
        "Aurelion Sol", "Galio"]
MINUTES = [14, 20, 25]
# Kha'Zix level by minute observed in 2024 EUW ranked (HF AngryBacteria data, n=344 games, medians at
# 3/6/8/10/14/20/25/30/35 min); killmath.LEVEL_AT runs ~2 levels higher through mid-game. Enemy mid ~1.3 levels
# above him, ADC ~0.4 below (same data).
LEVEL_OBSERVED = [(0, 1), (3, 3), (6, 4), (8, 6), (10, 7), (14, 9), (20, 11), (25, 13), (30, 15), (35, 17), (40, 18)]
TARGET_OFFSET = {"ADC": 0, "MID": 0}
SOULS = {14: 4, 20: 7, 25: 9}


def build_at(minute, order, mins):
    """Items in build order; the n-th is done once every item before it is (Lolalytics minutes are per item,
    not cumulative, so Bastionbreaker's 21 must not land before the 24-minute 3rd item)."""
    done = []
    for i in order:
        if max(mins.get(j, 99) for j in done + [i]) > minute:
            break
        done.append(i)
    return done + [3158]


def target(champ, level, role, minute, armor_item):
    """Squishy at its own level with its lane starter + HP shards. armor_item: ADC Plated Steelcaps (+25);
    mid Seeker's Armguard (+15) before 20 min, Zhonya's (+50) from 20 min (active not modeled)."""
    extra = 0
    if armor_item:
        extra = 25 if role == "ADC" else (15 if minute < 20 else 50)
    t = km.adc_target(champ, level, extra_armor=extra, extra_hp=(10 if role == "MID" else 0))  # Doran's Ring 90 vs Blade 80
    return t


def pct(kz, champ, role, minute, order, mins, dlv=0, armor_item=False, keystone="FS", isolated=True):
    lv = km.level_at(minute)
    st = km.kz_state(VERSION, max(1, min(18, lv + dlv)), build_at(minute, order, mins), kz)
    t = target(champ, max(1, min(18, lv + TARGET_OFFSET[role])), role, minute, armor_item)
    tot, parts = km.combo(st, t, keystone, True, SOULS.get(minute, minute // 3), isolated=isolated)
    return 100 * tot / t["hp"], parts, t


def main():
    raw, out = Path(sys.argv[1]), Path(sys.argv[2])
    out.mkdir(parents=True, exist_ok=True)
    tag = ""
    if len(sys.argv) > 3 and sys.argv[3] == "observed":  # 2024-observed levels, mid one level up
        km.LEVEL_AT[:] = LEVEL_OBSERVED
        TARGET_OFFSET["MID"] = 1
        tag = "_observed"
    d = json.loads((km.ROOT / "data" / "khazix.json").read_text())
    champs = km.parse_champdata(raw / "ChampionData.lua")
    kz = champs["Kha'Zix"]
    mins = km.item_minutes(d)
    order = km.build_order(d["patches"][-1])
    res = {"version": VERSION, "build": [km.ITEMS[i]["name"] for i in order],
           "itemMinutes": {km.ITEMS[i]["name"]: mins.get(i) for i in order}, "targets": []}
    for role, names in (("ADC", ADCS), ("MID", MIDS)):
        for name in names:
            c = champs[name]
            row = {"name": name, "role": role, "cells": {}, "window": []}
            for m in MINUTES:
                central, parts, t = pct(kz, c, role, m, order, mins)
                grid = [pct(kz, c, role, m, order, mins, dl, ai, ks)[0]
                        for dl, ai, ks in itertools.product((-1, 0, 1), (False, True), ("FS", "DH"))]
                row["cells"][m] = {"central": round(central, 1), "lo": round(min(grid), 1), "hi": round(max(grid), 1),
                                   "notIsolated": round(pct(kz, c, role, m, order, mins, isolated=False)[0], 1),
                                   "hp": round(t["hp"]), "armor": round(t["armor_base"], 1)}
            for m in range(8, 41):  # minutes where the central case kills
                row["window"].append(round(pct(kz, c, role, m, order, mins)[0], 1))
            res["targets"].append(row)
    (out / f"danger{tag}.json").write_text(json.dumps(res, indent=1))
    L = [f"Build {VERSION}: " + " > ".join(res["build"][:3]) + f" (completion min {res['itemMinutes']})", "",
         "| Target | Role | 14 min central [range] / not isolated | 20 min | 25 min | central kill minutes (8-40) |",
         "|---|---|---|---|---|---|"]
    for r in sorted(res["targets"], key=lambda r: -r["cells"][20]["central"]):
        cells = []
        for m in MINUTES:
            x = r["cells"][m]
            cells.append(f"{x['central']} [{x['lo']}-{x['hi']}] / {x['notIsolated']}")
        killm = [8 + i for i, v in enumerate(r["window"]) if v >= 100]
        span = f"{killm[0]}-{killm[-1]}" if killm else "never"
        if killm and len(killm) != killm[-1] - killm[0] + 1:
            span += " (gaps)"
        L.append(f"| {r['name']} | {r['role']} | " + " | ".join(cells) + f" | {span} |")
    (out / f"danger{tag}.md").write_text("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main()
