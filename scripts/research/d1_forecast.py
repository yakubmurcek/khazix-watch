"""Deep-dive item 3: early-patch forecast of the end-of-patch WR (vs the average champion) with honest intervals.

    D1_H1=<round-1 cache> python3 scripts/research/d1_forecast.py <out_dir>

Model (all in points of WR vs the average champion, Emerald+, main lane):
  prior    theta ~ N(m, s_L^2), m = a + rho * (last patch, tier list) + typical(label L); a, rho, typical, s_L fit on
           tier-list patches 16.14-16.21 only (no leak into the two patches scored here)
  data     raw WR after day k (cumulative, g games): r ~ N(theta, 2500/g + tau^2)   (tau = in-patch drift)
  forecast final F = w r + (1 - w) r_rest, w = g / G (G = games expected by the end), r_rest ~ N(post mean,
           post var + tau^2 + 2500/(G - g))
tau is the only tuned constant: fit by likelihood on the OTHER patch (cross-fit) and scored on this one.
Scored on 16.22 (full patch, 14 days) and 16.23 (first 12 days of 21: "vs day 12", not end of patch).
"""
import json
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import d1_common as C  # noqa: E402

OUT = sys.argv[1]
TL = C.tierlists()
TYPES = C.changed_types()
B = C.builds()
main_lane = {cid: r["lane"] for cid, r in TL[C.LAST]["rows"].items()}
series = {cid: C.daily(B[(cid, ln)]) for cid, ln in main_lane.items() if (cid, ln) in B}
dates = [d for d, *_ in next(iter(series.values()))]
avg_day = {}
for i, d in enumerate(dates):
    w = sum(s[i][1] for s in series.values() if s[i][2] is not None)
    avg_day[d] = sum(s[i][1] * s[i][2] for s in series.values() if s[i][2] is not None) / w
res = {}

# ---------- prior from tier lists, patches 16.14-16.21 ----------
rows = []
for n in range(C.FIRST + 1, C.LAST + 1):
    for cid, rb in TL[n]["rows"].items():
        ra = TL[n - 1]["rows"].get(cid)
        if not ra or ra["lane"] != rb["lane"] or min(ra["games"], rb["games"]) < 1000:
            continue
        rows.append({"n": n, "cid": cid, "relA": ra["wr"] - TL[n - 1]["avg"], "relB": rb["wr"] - TL[n]["avg"],
                     "gB": rb["games"], "type": TYPES.get((n, cid), "none")})
fit_rows = [r for r in rows if r["n"] <= 21]
un = [r for r in fit_rows if r["type"] == "none"]
_, (a0, rho) = C.ols([[1.0, r["relA"]] for r in un], [r["relB"] for r in un])
typ, s_lab = {}, {}
for t in ("none", "buff", "nerf", "change"):
    g = [r for r in fit_rows if r["type"] == t]
    resid = [r["relB"] - a0 - rho * r["relA"] for r in g]
    typ[t] = C.mean(resid) if t != "none" else 0.0
    s2 = C.mean([(e - typ[t]) ** 2 for e in resid]) - C.mean([2500 / r["gB"] for r in g])
    s_lab[t] = math.sqrt(max(s2, 0.01))
res["prior"] = {"a": round(a0, 3), "rho": round(rho, 3), "typical": {k: round(v, 3) for k, v in typ.items()},
                "s": {k: round(v, 3) for k, v in s_lab.items()},
                "k0_pseudoGames": {k: round(2500 / v ** 2) for k, v in s_lab.items()},
                "nFit": {t: sum(1 for r in fit_rows if r["type"] == t) for t in s_lab}}


def graph_rel(s, d0, d1_incl):
    xs = [x for x in s if d0 <= x[0] <= d1_incl and x[1]]
    g = sum(x[1] for x in xs)
    if not g:
        return None, 0
    return sum(x[1] * (x[2] - avg_day[x[0]]) for x in xs) / g, g


# Offset: graph-based rel (daily main-lane average) vs tier-list rel (page average), per patch
def offset(n, d0, d1_incl):
    diffs = []
    for cid, s in series.items():
        t = TL[n]["rows"].get(cid)
        r, g = graph_rel(s, d0, d1_incl)
        if t and r is not None and g > 5000 and t["games"] > 20000:
            diffs.append(r - (t["wr"] - TL[n]["avg"]))
    return sorted(diffs)[len(diffs) // 2], len(diffs)


OFF = {22: offset(21, "2026-10-28", "2026-11-03"), 23: offset(22, "2026-11-04", "2026-11-17")}
res["offsetGraphMinusTierlist"] = {f"16.{k}": [round(v[0], 3), v[1]] for k, v in OFF.items()}

PATCHES = {22: ("2026-11-04", "2026-11-17"), 23: ("2026-11-18", "2026-11-29")}


def cases(n):
    """One record per champion: daily (date, g, rel) inside the patch window, final rel, prior mean, label."""
    start, end = PATCHES[n]
    out = []
    for cid, s in series.items():
        xs = [(x[0], x[1], x[2] - avg_day[x[0]]) for x in s if start <= x[0] <= end and x[1]]
        G = sum(x[1] for x in xs)
        prev = TL[n - 1]["rows"].get(cid)
        if G < 20000 or not prev or prev["lane"] != main_lane[cid] or prev["games"] < 1000:
            continue
        lab = TYPES.get((n, cid), "none")
        m = a0 + rho * (prev["wr"] - TL[n - 1]["avg"]) + typ[lab] + OFF[n][0]
        out.append({"cid": cid, "lab": lab, "xs": xs, "G": G, "final": sum(x[1] * x[2] for x in xs) / G, "m": m,
                    "days": len(xs)})
    return out


def forecast(c, k, tau, use_prior=True, s_scale=1.0):
    xs = c["xs"][:k]
    g = sum(x[1] for x in xs)
    r = sum(x[1] * x[2] for x in xs) / g
    G_hat = g / k * c["days"]  # pace so far times patch length; the page knows the length from Riot's schedule
    w = min(1.0, g / G_hat)
    s2 = (s_lab[c["lab"]] * s_scale) ** 2 if use_prior else 1e6
    v_data = 2500 / g + tau ** 2
    post_var = 1 / (1 / s2 + 1 / v_data)
    post = post_var * (c["m"] / s2 + r / v_data)
    g_rest = max(G_hat - g, 1.0)
    F = w * r + (1 - w) * post
    var = (1 - w) ** 2 * (post_var + tau ** 2) + (1 - w) ** 2 * 2500 / g_rest
    return F, math.sqrt(var), r, g


def loglik(cs, k, tau):
    ll = 0.0
    for c in cs:
        F, s, *_ = forecast(c, k, tau)
        ll += -0.5 * ((c["final"] - F) / s) ** 2 - math.log(s)
    return ll


CS = {n: cases(n) for n in PATCHES}
TAUS = [x / 100 for x in range(0, 81, 2)]
res["tauFit"] = {}
for n in PATCHES:
    other = 23 if n == 22 else 22
    # one tau per patch, fit on the other patch over days 1-5 jointly
    best = max(TAUS, key=lambda t: sum(loglik(CS[other], k, t) for k in (1, 2, 3, 5)))
    res["tauFit"][f"16.{n}"] = best

Z80, Z95 = 1.2816, 1.96
out = {}
for n in PATCHES:
    tau = res["tauFit"][f"16.{n}"]
    per = {}
    for k in (1, 2, 3, 5, 7):
        recs = []
        for c in CS[n]:
            F, s, r, g = forecast(c, k, tau)
            raw_err = r - c["final"]
            recs.append({"cid": c["cid"], "lab": c["lab"], "err": F - c["final"], "z": (c["final"] - F) / s, "s": s,
                         "rawErr": raw_err, "g": g, "gpd": c["G"] / c["days"]})

        def summ(rs):
            if not rs:
                return None
            return {"n": len(rs), "mae": round(C.mean(abs(x["err"]) for x in rs), 3),
                    "maeRaw": round(C.mean(abs(x["rawErr"]) for x in rs), 3),
                    "in80": round(sum(abs(x["z"]) <= Z80 for x in rs) / len(rs) * 100, 1),
                    "in95": round(sum(abs(x["z"]) <= Z95 for x in rs) / len(rs) * 100, 1),
                    "medianHalfWidth80": round(sorted(Z80 * x["s"] for x in rs)[len(rs) // 2], 3),
                    "medianHalfWidth95": round(sorted(Z95 * x["s"] for x in rs)[len(rs) // 2], 3),
                    "meanSignedErr": round(C.mean(x["err"] for x in rs), 3)}
        per[k] = {"all": summ(recs),
                  "buffNerf": summ([x for x in recs if x["lab"] in ("buff", "nerf")]),
                  "unchanged": summ([x for x in recs if x["lab"] == "none"]),
                  "khaLikeVolume_5to10kPerDay": summ([x for x in recs if 5000 <= x["gpd"] <= 10000])}
        if k == 2:
            per["day2_byLabelSignedErr"] = {t: round(C.mean(x["err"] for x in recs if x["lab"] == t), 3)
                                            for t in ("buff", "nerf", "change", "none") if any(x["lab"] == t for x in recs)}
    out[f"16.{n}"] = per
res["coverage"] = out

# Sensitivity: no prior (raw + drift interval only) and the prior sd halved/doubled, day 2
sens = {}
for n in PATCHES:
    tau = res["tauFit"][f"16.{n}"]
    for name, kw in (("rawOnly", {"use_prior": False}), ("sHalf", {"s_scale": 0.5}), ("sDouble", {"s_scale": 2.0})):
        rs = [forecast(c, 2, tau, **kw) + (c["final"],) for c in CS[n]]
        sens[f"16.{n}/{name}"] = {"mae": round(C.mean(abs(F - f) for F, s, r, g, f in rs), 3),
                                  "in80": round(sum(abs(f - F) <= Z80 * s for F, s, r, g, f in rs) / len(rs) * 100, 1),
                                  "in95": round(sum(abs(f - F) <= Z95 * s for F, s, r, g, f in rs) / len(rs) * 100, 1)}
res["sensitivityDay2"] = sens

# Kha'Zix worked example, 16.23 (jungle is his main lane)
kc = next(c for c in CS[23] if c["cid"] == C.KHA)
tau = res["tauFit"]["16.23"]
res["kha16.23"] = {"label": kc["lab"], "priorMean": round(kc["m"], 2), "priorSd": round(s_lab[kc["lab"]], 2),
                   "finalDay12": round(kc["final"], 2), "gamesPerDay": round(kc["G"] / kc["days"]),
                   "byDay": {k: dict(zip(("forecast", "sd", "raw", "games"), [round(v, 2) for v in forecast(kc, k, tau)]))
                             for k in (1, 2, 3, 5, 7, 12)}}
kc22 = next((c for c in CS[22] if c["cid"] == C.KHA), None)
if kc22:
    tau = res["tauFit"]["16.22"]
    res["kha16.22"] = {"finalDay14": round(kc22["final"], 2), "priorMean": round(kc22["m"], 2),
                       "byDay": {k: dict(zip(("forecast", "sd", "raw", "games"), [round(v, 2) for v in forecast(kc22, k, tau)]))
                                 for k in (1, 2, 5)}}
os.makedirs(OUT, exist_ok=True)
with open(os.path.join(OUT, "forecast.json"), "w") as f:
    json.dump(res, f, indent=1)
print(json.dumps(res, indent=1))
