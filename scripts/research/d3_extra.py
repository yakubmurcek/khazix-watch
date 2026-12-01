#!/usr/bin/env python3
"""Deep-dive 3 follow-ups on d3_analyze.py outputs.

  a) P6 mixture: the ~2x Q-damage pile is one isolated Q (2.1x) or two plain Qs (2.0x). Per kill they overlap (the
     plain-Q peak is +-4 % wide), so fit the share by EM, using the plain-Q peak itself as the error shape.
  b) P2 vs other junglers: share of kills with no assist / strict 1v1 (no other champion in the death recap).
  c) P4 conversion: each jungler's actual WR minus the WR predicted from its gold diff vs the enemy jungler at
     minute 10/15 (pooled logistic over all junglers) = "does he win more or less than his lead says".

Usage: python3 scripts/research/d3_extra.py DEEP3_DIR
"""
import collections as C
import glob
import gzip
import json
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from d3_analyze import DRAFT_QUEUES, auc, logit_slope  # noqa: E402


def mixture(kills):
    clean = [k["ratio"] for k in kills if k.get("ratio") and not k["boughtSinceFrame"]]
    s = sorted(r for r in clean if 0.85 <= r <= 1.2)  # error shape of one plain Q
    bw = 0.02

    def dens(x):  # Gaussian KDE of s at x
        return sum(math.exp(-0.5 * ((x - v) / bw) ** 2) for v in s) / (len(s) * bw * math.sqrt(2 * math.pi))

    out = {}
    for name, comps, lo, hi in (("2x", (2.0, 2.1), 1.85, 2.5), ("4x", (4.0, 4.1, 4.2), 3.8, 4.8),
                                ("3x", (3.0, 3.1), 2.85, 3.6)):
        xs = [r for r in clean if lo <= r <= hi]
        L = [[dens(x / c) / c for c in comps] + [1 / (hi - lo)] for x in xs]  # + flat background
        w = [1 / (len(comps) + 1)] * (len(comps) + 1)
        for _ in range(300):
            resp = []
            for li in L:
                z = sum(wi * lv for wi, lv in zip(w, li)) or 1e-300
                resp.append([wi * lv / z for wi, lv in zip(w, li)])
            w = [sum(r[j] for r in resp) / len(resp) for j in range(len(w))]
        ll = sum(math.log(sum(wi * lv for wi, lv in zip(w, li)) or 1e-300) for li in L)
        # bootstrap CI on the isolated share among the non-background part
        out[name] = {"n": len(xs), "weights": {str(c): round(x, 3) for c, x in zip(list(comps) + ["background"], w)},
                     "logLik": round(ll, 1)}
    out["plainPeak"] = {"n": len(s), "median": s[len(s) // 2], "p10": s[len(s) // 10], "p90": s[9 * len(s) // 10]}
    return out


def mixture_ci(kills, reps=200, seed=3):
    import random
    rnd = random.Random(seed)
    vals = []
    for _ in range(reps):
        smp = [rnd.choice(kills) for _ in kills]
        w = mixture(smp)["2x"]["weights"]
        vals.append(w["2.1"] / max(1e-9, w["2.1"] + w["2.0"]))
    vals.sort()
    return round(vals[int(.025 * reps)], 3), round(vals[int(.975 * reps) - 1], 3)


def main():
    d3 = Path(sys.argv[1])
    kills = [json.loads(x) for x in open(d3 / "kz_kills.jsonl") if x.strip()]
    res = {"mixture": mixture(kills)}
    [k for k in kills if k.get("ratio") and not k["boughtSinceFrame"] and 1.85 <= k["ratio"] <= 2.5]
    res["mixture"]["isoShareOf2x_ci95"] = mixture_ci([k for k in kills if k.get("ratio") and not k["boughtSinceFrame"]], reps=60)

    matches = {}
    for line in gzip.open(d3 / "matches.jsonl.gz", "rt"):
        r = json.loads(line)
        matches[r["matchId"]] = r
    iso = C.defaultdict(C.Counter)
    gd = {10: [], 15: []}  # (champ, gold diff, win)
    for fn in sorted(glob.glob(str(d3 / "tl_*.jsonl.gz"))):
        for line in gzip.open(fn, "rt"):
            t = json.loads(line)
            m = matches.get(t["matchId"])
            if not m or m["queueId"] not in DRAFT_QUEUES or m["gameDuration"] < 900:
                continue
            by_puuid = {p["puuid"]: p for p in m["participants"]}
            part = {int(pid): by_puuid.get(pu) for pid, pu in t["participants"].items()}
            if any(v is None for v in part.values()):
                continue
            jg = {p["teamId"]: pid for pid, p in part.items() if p["teamPosition"] == "JUNGLE"}
            if len(jg) != 2:
                continue
            jset = set(jg.values())
            for e in t["events"]:
                if e["type"] != "CHAMPION_KILL" or e.get("killerId") not in jset:
                    continue
                ch = part[e["killerId"]]["championName"]
                vdr = e.get("victimDamageReceived") or []
                champs = {x["participantId"] for x in vdr if x.get("type") == "OTHER" and 1 <= x["participantId"] <= 10}
                c = iso[ch]
                c["kills"] += 1
                if not e.get("assistingParticipantIds"):
                    c["noAssist"] += 1
                    if champs <= {e["killerId"]}:
                        c["strict"] += 1
                if e["timestamp"] < 15 * 60000:
                    c["kills<15"] += 1
            for team, pid in jg.items():
                en = jg[300 - team]
                for mi in (10, 15):
                    fr = t["frames"][mi] if len(t["frames"]) > mi else None
                    if fr and str(pid) in fr and str(en) in fr:
                        gd[mi].append((part[pid]["championName"], fr[str(pid)][0] - fr[str(en)][0], int(part[pid]["win"])))

    rows = []
    for ch, c in iso.items():
        if c["kills"] < 300:
            continue
        p = c["noAssist"] / c["kills"]
        rows.append({"champ": ch, "kills": c["kills"], "noAssist": round(p, 3),
                     "noAssistSe": round(math.sqrt(p * (1 - p) / c["kills"]), 3),
                     "strict1v1": round(c["strict"] / c["kills"], 3)})
    rows.sort(key=lambda r: -r["noAssist"])
    res["isolationByJungler"] = rows

    conv = {}
    for mi, v in gd.items():
        a, b, se = logit_slope([x[1] / 1000 for x in v], [x[2] for x in v])
        per = C.defaultdict(lambda: [0, 0.0, 0, []])
        for ch, g, w in v:
            pr = 1 / (1 + math.exp(-(a + b * g / 1000)))
            s = per[ch]
            s[0] += w
            s[1] += pr
            s[2] += 1
            s[3].append((g, w))
        tab = []
        for ch, (w, e, n, gw) in per.items():
            if n < 100:
                continue
            tab.append({"champ": ch, "n": n, "wr": round(100 * w / n, 1), "expectedFromGold": round(100 * e / n, 1),
                        "residual": round(100 * (w - e) / n, 1), "se": round(100 * math.sqrt(0.25 / n), 1),
                        "meanGoldDiff": round(sum(g for g, _ in gw) / n), "auc": round(auc([g for g, _ in gw], [x for _, x in gw]), 3)})
        tab.sort(key=lambda r: r["residual"])
        conv[mi] = {"pooledSlopePer1k": round(b, 3), "table": tab,
                    "khazixRankFromBottom": [i + 1 for i, r in enumerate(tab) if r["champ"] == "Khazix"], "of": len(tab),
                    "aucRank": sorted([r["auc"] for r in tab], reverse=True).index(
                        next(r["auc"] for r in tab if r["champ"] == "Khazix")) + 1}
    res["conversion"] = conv
    (d3 / "extra.json").write_text(json.dumps(res, indent=1))
    print(json.dumps(res["mixture"], indent=1))
    kzrow = [r for r in rows if r["champ"] == "Khazix"]
    print("isolation rank", [i + 1 for i, r in enumerate(rows) if r["champ"] == "Khazix"], "of", len(rows), kzrow)
    print("top", rows[:8])
    for mi, c in conv.items():
        print(mi, "pooled slope", c["pooledSlopePer1k"], "kz rank from bottom", c["khazixRankFromBottom"], "of", c["of"],
              "auc rank", c["aucRank"], [r for r in c["table"] if r["champ"] == "Khazix"])
        print("  bottom5", [(r["champ"], r["residual"], r["meanGoldDiff"]) for r in c["table"][:5]])
        print("  top5", [(r["champ"], r["residual"], r["meanGoldDiff"]) for r in c["table"][-5:]])


if __name__ == "__main__":
    main()
