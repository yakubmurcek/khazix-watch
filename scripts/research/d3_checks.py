#!/usr/bin/env python3
"""Deep-dive 3 robustness checks (review round):

  1. P3 evolve: 2nd-evolve choice vs win, controlled for his gold diff vs the enemy jungler at that minute
     (actual minus expected WR from a logit on gold diff over all his games).
  2. P6: 2x-pile median / 1x-pile median with a bootstrap CI over kills, and the largest share of "two plain Qs"
     (2.0x) that the CI still allows (simulated with the 1x pile as the error shape).
  3. Level schedule: his 1st/2nd legendary completion minute and level in 2024 ranked, vs Lolalytics 11/17.
  4. P4 conversion at 15 min without games that include any of the 10 crawl-seed accounts.

Usage: python3 scripts/research/d3_checks.py DEEP3_DIR
"""
import collections as C
import glob
import gzip
import json
import math
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from d3_analyze import DRAFT_QUEUES, logit_slope  # noqa: E402


def med(xs):
    xs = sorted(xs)
    return xs[len(xs) // 2]


def p3_adjusted(games):
    rows = []
    for g in games:
        if len(g["evolves"]) >= 2:
            mi = str(int(g["evolveMin"][1]))
            if mi in g["gd"]:
                rows.append(("".join(g["evolves"][:2]), g["gd"][mi] / 1000, g["win"]))
    a, b, se = logit_slope([x for _, x, _ in rows], [w for *_, w in rows])
    out = {"n": len(rows), "slopePer1k": round(b, 3), "groups": {}}
    grp = C.defaultdict(list)
    for k, x, w in rows:
        grp[k].append((x, w))
    for k, v in sorted(grp.items(), key=lambda x: -len(x[1])):
        if len(v) < 15:
            continue
        exp = sum(1 / (1 + math.exp(-(a + b * x))) for x, _ in v) / len(v)
        wr = sum(w for _, w in v) / len(v)
        out["groups"][k] = {"n": len(v), "wr": round(100 * wr, 1), "expected": round(100 * exp, 1),
                            "residual": round(100 * (wr - exp), 1), "se": round(100 * math.sqrt(.25 / len(v)), 1)}
    return out


def p6_ratio(kills, reps=1000, seed=11):
    rs = [k["ratio"] for k in kills if k.get("ratio") and not k["boughtSinceFrame"]]
    one = [r for r in rs if 0.85 <= r <= 1.2]
    two = [r for r in rs if 1.85 <= r <= 2.5]
    rnd = random.Random(seed)
    boots = sorted(med([rnd.choice(two) for _ in two]) / med([rnd.choice(one) for _ in one]) for _ in range(reps))
    lo, hi = boots[int(.025 * reps)], boots[int(.975 * reps) - 1]
    # median of a mix: f two-plain (2.0 * s) + (1 - f) isolated (2.1 * s), s drawn from the 1x pile
    sims = {}
    for f in [i / 20 for i in range(0, 21)]:
        xs = [(2.0 if rnd.random() < f else 2.1) * rnd.choice(one) for _ in range(20000)]
        sims[f] = med(xs) / med(one)
    fmax = max((f for f, m in sims.items() if m >= lo), default=0.0)
    return {"medianRatio": round(med(two) / med(one), 3), "ci95": [round(lo, 3), round(hi, 3)],
            "n1x": len(one), "n2x": len(two), "maxPlainPairShare": fmax,
            "simMedianRatioByPlainShare": {str(f): round(m, 3) for f, m in sims.items() if f in (0, .1, .2, .3, .5)}}


def main():
    d3 = Path(sys.argv[1])
    games = [json.loads(x) for x in open(d3 / "kz_games.jsonl") if x.strip()]
    kills = [json.loads(x) for x in open(d3 / "kz_kills.jsonl") if x.strip()]
    res = {"p3Adjusted": p3_adjusted(games), "p6MedianRatio": p6_ratio(kills)}

    dd = json.load(open(d3 / "raw_dd" / "item_14.10.json"))["data"]
    legend = {int(i) for i, it in dd.items() if not it.get("into") and it.get("gold", {}).get("total", 0) >= 2200
              and "Boots" not in it.get("tags", []) and it.get("maps", {}).get("11")}
    matches, seen = {}, C.Counter()
    for line in gzip.open(d3 / "matches.jsonl.gz", "rt"):
        r = json.loads(line)
        matches[r["matchId"]] = r
        for p in r["participants"]:
            seen[p["puuid"]] += 1
    seeds = {p for p, _ in seen.most_common(10)}
    leg_min = C.defaultdict(list)
    lvl_at_leg = C.defaultdict(list)
    gd = []  # (champ, gold diff at 15, win, seedgame)
    for fn in sorted(glob.glob(str(d3 / "tl_*.jsonl.gz"))):
        for line in gzip.open(fn, "rt"):
            t = json.loads(line)
            m = matches.get(t["matchId"])
            if not m or m["queueId"] not in DRAFT_QUEUES or m["gameDuration"] < 900:
                continue
            bp = {p["puuid"]: p for p in m["participants"]}
            part = {int(k): bp.get(v) for k, v in t["participants"].items()}
            if any(v is None for v in part.values()):
                continue
            jg = {p["teamId"]: k for k, p in part.items() if p["teamPosition"] == "JUNGLE"}
            if len(jg) != 2:
                continue
            seedgame = any(p["puuid"] in seeds for p in part.values())
            if len(t["frames"]) > 15:
                fr = t["frames"][15]
                for team, pid in jg.items():
                    en = jg[300 - team]
                    if str(pid) in fr and str(en) in fr:
                        gd.append((part[pid]["championName"], (fr[str(pid)][0] - fr[str(en)][0]) / 1000,
                                   int(part[pid]["win"]), seedgame))
            if m["queueId"] in (420, 440) and t.get("kz"):
                kz = [k for k, p in part.items() if p["championName"] == "Khazix" and p["teamPosition"] == "JUNGLE"]
                if kz:
                    done = [e["timestamp"] / 60000 for e in t["events"] if e["type"] == "ITEM_PURCHASED"
                            and e.get("participantId") == kz[0] and e["itemId"] in legend]
                    for i, x in enumerate(done[:3]):
                        leg_min[i + 1].append(x)
                        f = int(x)
                        if f < len(t["frames"]):
                            lvl_at_leg[i + 1].append(t["frames"][f][str(kz[0])][2])
    res["legendaryMinute2024Ranked"] = {k: {"median": round(med(v), 1), "n": len(v),
                                            "levelAtCompletion": med(lvl_at_leg[k])} for k, v in sorted(leg_min.items())}
    conv = {}
    for name, rows in (("all", gd), ("noSeedGames", [r for r in gd if not r[3]])):
        a, b, se = logit_slope([x for _, x, _, _ in rows], [w for _, _, w, _ in rows])
        kz = [(x, w) for c, x, w, _ in rows if c == "Khazix"]
        exp = sum(1 / (1 + math.exp(-(a + b * x))) for x, _ in kz) / len(kz)
        wr = sum(w for _, w in kz) / len(kz)
        conv[name] = {"nAll": len(rows), "nKz": len(kz), "wr": round(100 * wr, 1), "expected": round(100 * exp, 1),
                      "residual": round(100 * (wr - exp), 1), "se": round(100 * math.sqrt(.25 / len(kz)), 1),
                      "meanGoldDiff": round(1000 * sum(x for x, _ in kz) / len(kz))}
    res["p4ConversionSeedCheck"] = conv
    (d3 / "checks.json").write_text(json.dumps(res, indent=1))
    print(json.dumps(res, indent=1))


if __name__ == "__main__":
    main()
