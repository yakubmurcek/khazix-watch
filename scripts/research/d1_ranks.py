"""Deep-dive item 4: per-rank speed. Do high-elo players adopt buffs / drop nerfed champions faster, and does a
change's WR effect show up sooner (or only) in high elo? Adaptation vs skill vs regression to the mean.

    D1_H1=<round-1 cache> D1_H2=<h2 cache> python3 scripts/research/d1_ranks.py <out_dir>

A. Tier lists per rank, 16.13-16.23 (patch level): WR vs that rank's average and pick rate, for the change patch t
   and the next patch t+1 (no new change); untouched champions in the same rank as control, regression to the mean
   removed per rank (start level slope fit on untouched champions of that rank).
B. Daily build-page graph (35 days, 2 patch starts, 7 graph ranks): pick-rate and WR trajectories by rank.
"""
import json
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import d1_common as C  # noqa: E402

OUT = sys.argv[1]
TYPES = C.changed_types()
RT = C.rank_tierlists()
res = {}
GROUPS = {"Iron-Silver": ["iron", "bronze", "silver"], "Gold-Plat": ["gold", "platinum"], "Emerald": ["emerald"],
          "Diamond": ["diamond"], "Master+": ["master_plus"]}


def row(rank, n, cid):
    t = RT.get((rank, n))
    if not t:
        return None
    return t["rows"].get(cid), t["avg"]


# ---------- A. patch-level per rank ----------
recs = []  # per (rank, n, cid)
for rank in C.RANKS:
    for n in range(C.FIRST + 1, C.LAST + 1):
        tA, tB = RT[(rank, n - 1)], RT[(rank, n)]
        tN = RT.get((rank, n + 1))
        for cid, rb in tB["rows"].items():
            ra = tA["rows"].get(cid)
            if not ra or ra["lane"] != rb["lane"] or min(ra["games"], rb["games"]) < 1000:
                continue
            rn = tN["rows"].get(cid) if tN else None
            nxt_ok = rn and rn["lane"] == rb["lane"] and rn["games"] >= 1000 and TYPES.get((n + 1, cid), "none") == "none"
            recs.append({
                "rank": rank, "n": n, "cid": cid, "type": TYPES.get((n, cid), "none"),
                "relA": ra["wr"] - tA["avg"], "relB": rb["wr"] - tB["avg"], "gA": ra["games"], "gB": rb["games"],
                "dpr": math.log(rb["pr"] / ra["pr"]) if ra["pr"] and rb["pr"] else None,
                "dNext": (rn["wr"] - tN["avg"]) - (rb["wr"] - tB["avg"]) if nxt_ok else None,
                "dprNext": math.log(rn["pr"] / rb["pr"]) if nxt_ok and rn["pr"] and rb["pr"] else None,
                "prA": ra["pr"],
            })
for r in recs:
    r["d"] = r["relB"] - r["relA"]

# Regression to the mean per rank from untouched champions (no change at t)
rtm = {}
for rank in C.RANKS:
    un = [r for r in recs if r["rank"] == rank and r["type"] == "none"]
    fit, beta = C.ols([[1.0, r["relA"]] for r in un], [r["d"] for r in un], names=["const", "slope"])
    un_next = [r for r in un if r["dNext"] is not None]
    rtm[rank] = {"const": beta[0], "slope": beta[1], "fit": fit, "n": len(un),
                 "sdUntouched": round(C.sd(r["d"] for r in un), 3),
                 "medianGames": sorted(r["gB"] for r in un)[len(un) // 2],
                 "prSdUntouched": round(C.sd(r["dpr"] for r in un if r["dpr"] is not None), 3)}
for r in recs:
    k = rtm[r["rank"]]
    r["net"] = r["d"] - (k["const"] + k["slope"] * r["relA"])
res["rtmPerRank"] = {k: {kk: (round(vv, 3) if isinstance(vv, float) else vv) for kk, vv in v.items()} for k, v in rtm.items()}


def summary(rank_list, t, field):
    xs = [r[field] for r in recs if r["rank"] in rank_list and r["type"] == t and r[field] is not None]
    return {"n": len(xs), "mean": round(C.mean(xs), 3), "se": round(C.se_mean(xs), 3)} if xs else None


A = {}
for t in ("nerf", "buff"):
    A[t] = {}
    for rank in C.RANKS:
        A[t][rank] = {f: summary([rank], t, f) for f in ("d", "net", "dNext", "dpr", "dprNext", "relA")}
    # untouched control for the next-patch move (champions untouched at t and t+1)
    A["none_dNext"] = {rank: summary([rank], "none", "dNext") for rank in C.RANKS}
res["A_byRank"] = A

# Matched-champion contrast (same champion-patch present in both low and high ranks): high minus low
pairs = {}
for r in recs:
    pairs.setdefault((r["n"], r["cid"]), {})[r["rank"]] = r
contrast = {}
for t in ("nerf", "buff"):
    out = {}
    for f in ("d", "net", "dNext", "dpr", "dprNext"):
        xs = []
        for (n, cid), by in pairs.items():
            lo = [by[k][f] for k in ("iron", "bronze", "silver", "gold") if k in by and by[k]["type"] == t and by[k][f] is not None]
            hi = [by[k][f] for k in ("diamond", "master_plus") if k in by and by[k]["type"] == t and by[k][f] is not None]
            if lo and hi:
                xs.append(C.mean(hi) - C.mean(lo))
        out[f] = {"n": len(xs), "highMinusLow": round(C.mean(xs), 3), "se": round(C.se_mean(xs), 3)} if xs else None
    contrast[t] = out
res["A_highMinusLow_sameChampion"] = contrast

# Two-patch total: t plus t+1, per rank (does low elo catch up?)
two = {}
for t in ("nerf", "buff"):
    two[t] = {}
    for rank in C.RANKS:
        xs = [r for r in recs if r["rank"] == rank and r["type"] == t and r["dNext"] is not None]
        if xs:
            un_next = C.mean(r["dNext"] for r in recs if r["rank"] == rank and r["type"] == "none" and r["dNext"] is not None)
            two[t][rank] = {"n": len(xs), "t": round(C.mean(r["net"] for r in xs), 3),
                            "tPlus1": round(C.mean(r["dNext"] for r in xs) - un_next, 3),
                            "seTPlus1": round(C.se_mean(r["dNext"] for r in xs), 3),
                            "shareAtT_pick": None}
            pk = [(r["dpr"], r["dprNext"]) for r in xs if r["dpr"] is not None and r["dprNext"] is not None]
            if pk:
                a, b = C.mean(p[0] for p in pk), C.mean(p[1] for p in pk)
                two[t][rank]["pickT"] = round(a, 3)
                two[t][rank]["pickTPlus1"] = round(b, 3)
res["A_twoPatch"] = two

# Abandonment / composition: across champion-patches, is a bigger high-elo pick drop linked to a smaller WR drop?
comp = {}
for t in ("nerf", "buff"):
    for rank in C.RANKS:
        xs = [r for r in recs if r["rank"] == rank and r["type"] == t and r["dpr"] is not None]
        if len(xs) > 8:
            comp[f"{t}/{rank}"] = {"n": len(xs), "r(dpr, net)": round(C.pearson([r["dpr"] for r in xs], [r["net"] for r in xs]), 3)}
res["A_pickVsWr"] = comp

# Start level by rank of the nerfed champions: does Riot nerf champions that are strongest in high elo?
res["A_nerfStartByRank"] = {rank: summary([rank], "nerf", "relA") for rank in C.RANKS}

# Kha'Zix 16.19 per rank
res["kha_16.19"] = {r["rank"]: {"d": round(r["d"], 2), "net": round(r["net"], 2),
                                "dNext": round(r["dNext"], 2) if r["dNext"] is not None else None,
                                "dpr%": round((math.exp(r["dpr"]) - 1) * 100) if r["dpr"] is not None else None,
                                "games": r["gB"]}
                    for r in recs if r["cid"] == C.KHA and r["n"] == 19}

# ---------- B. daily graph per rank (2 patch starts) ----------
TL = C.tierlists()
B = C.builds()
main_lane = {cid: r["lane"] for cid, r in TL[C.LAST]["rows"].items()}
per_rank = {rk: {cid: C.daily(B[(cid, ln)], ranks=(rk,)) for cid, ln in main_lane.items() if (cid, ln) in B}
            for rk in C.GRAPH_RANKS}
dates = [d for d, *_ in next(iter(per_rank["emerald"].values()))]
avg_rank_day = {}
for rk, ser in per_rank.items():
    for i, d in enumerate(dates):
        w = sum(s[i][1] for s in ser.values() if s[i][2] is not None)
        avg_rank_day[(rk, d)] = sum(s[i][1] * s[i][2] for s in ser.values() if s[i][2] is not None) / w
starts = {22: "2026-11-04", 23: "2026-11-18"}
traj = {}
for t in ("buff", "nerf"):
    traj[t] = {}
    for rk in C.GRAPH_RANKS:
        pick_paths, wr_paths, n_ok = [], [], 0
        for n, st_ in starts.items():
            for cid, s in per_rank[rk].items():
                if TYPES.get((n, cid)) != t:
                    continue
                by = {x[0]: x for x in s if x[1]}
                base_days = [C.day(st_, -k) for k in range(1, 6)]
                if not all(d in by for d in base_days):
                    continue
                prb = C.mean(by[d][3] for d in base_days)
                gb = sum(by[d][1] for d in base_days)
                wrb = sum(by[d][1] * (by[d][2] - avg_rank_day[(rk, d)]) for d in base_days) / gb
                pp, ww = [], []
                for k in range(0, 13):
                    d = C.day(st_, k)
                    if d in by and d <= "2026-11-30":
                        pp.append(math.log(by[d][3] / prb) if by[d][3] and prb else None)
                        ww.append((by[d][1], by[d][2] - avg_rank_day[(rk, d)] - wrb))
                    else:
                        pp.append(None)
                        ww.append(None)
                pick_paths.append(pp)
                wr_paths.append(ww)
                n_ok += 1
        # mean log pick change per day; WR change pooled over day windows (games-weighted)
        mp = [C.mean(p[k] for p in pick_paths if p[k] is not None) for k in range(13)]

        def win(a, b):
            xs = [w[k] for w in wr_paths for k in range(a, b + 1) if w[k] is not None]
            g = sum(x[0] for x in xs)
            return round(sum(x[0] * x[1] for x in xs) / g, 3) if g else None, g
        plat = C.mean(mp[7:13])
        traj[t][rk] = {"n": n_ok, "logPick_day0to12": [round(x, 3) for x in mp],
                       "pickShareOfPlateau_day0_1_2": [round(mp[k] / plat, 2) if plat else None for k in (0, 1, 2)],
                       "pickPlateauPct": round((math.exp(plat) - 1) * 100, 1),
                       "wrDays0to2": win(0, 2), "wrDays3to6": win(3, 6), "wrDays7to12": win(7, 12)}
res["B_dailyByRank"] = traj

os.makedirs(OUT, exist_ok=True)
with open(os.path.join(OUT, "ranks.json"), "w") as f:
    json.dump(res, f, indent=1)
print(json.dumps(res, indent=1))

# ---------- C. targeting vs general skill: within a champion-patch, do ranks where the champion was stronger
# lose more (nerf) / gain less (buff)? Champion-patch fixed effects (demeaned), RTM already removed in "net".
ctest = {}
for t in ("nerf", "buff", "none"):
    xs, ys = [], []
    for (n, cid), by in pairs.items():
        rs = [r for r in by.values() if r["type"] == t]
        if len(rs) < 6:
            continue
        mx, my = C.mean(r["relA"] for r in rs), C.mean(r["net"] for r in rs)
        xs += [r["relA"] - mx for r in rs]
        ys += [r["net"] - my for r in rs]
    fit, beta = C.ols([[1.0, x] for x in xs], ys, names=["const", "slopeWithinChampion"])
    ctest[t] = {"nObs": len(xs), "fit": fit}
    # does the champion's own rank gradient (master+ minus iron-silver start) predict the high-minus-low effect?
    gx, gy = [], []
    for (n, cid), by in pairs.items():
        lo = [by[k] for k in ("iron", "bronze", "silver") if k in by and by[k]["type"] == t]
        hi = [by[k] for k in ("diamond", "master_plus") if k in by and by[k]["type"] == t]
        if lo and hi:
            gx.append(C.mean(r["relA"] for r in hi) - C.mean(r["relA"] for r in lo))
            gy.append(C.mean(r["net"] for r in hi) - C.mean(r["net"] for r in lo))
    if len(gx) > 5:
        ctest[t]["gradient"] = {"n": len(gx), "fit": C.ols([[1.0, x] for x in gx], gy, names=["const", "slope"])[0],
                                "meanGradient": round(C.mean(gx), 3)}
res["C_targeting"] = ctest
with open(os.path.join(OUT, "ranks.json"), "w") as f:
    json.dump(res, f, indent=1)
print(json.dumps(ctest, indent=1))
