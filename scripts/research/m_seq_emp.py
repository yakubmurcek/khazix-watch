"""Empirical check of the live-verdict rules on real daily data of all champions (research, stdlib, no network).

    python3 scripts/research/m_seq_emp.py <h1_cache_dir> <out_dir>

Data: Lolalytics build-page `graph` (daily Emerald+ = emerald + diamond_plus, 2026-10-28..12-01) for every champion's
main lane, cached by h_fetch.py; tier lists 16.21-16.23; patch notes (who was changed).
For 16.22 (14 days, finished) and 16.23 (14 of 21 days so far) we replay the page's rule one look per day:
delta_t = (live cumulative WR - day's average champion) - (last patch WR - its average), band 2 sqrt(se^2 + drift^2),
first look once the champion has 20k games. Null set = champions not changed this patch nor the one before.
Also: overdispersion of daily win rates (is the binomial SE right?) and the day-1/day-2 bias.
"""
import datetime as dt
import glob
import json
import math
import os
import re
import sys

CACHE, OUT = sys.argv[1], sys.argv[2]
PATCH_DAY = {"16.21": "2026-10-21", "16.22": "2026-11-04", "16.23": "2026-11-18", "16.24": "2026-12-09"}
DRIFT = 0.234  # pooled, unchanged champions 16.14-16.23 (h1)
GATE = 20000
C_LIVE = 2.5   # candidate live constant from m_seq.py


def load(name):
    with open(os.path.join(CACHE, name)) as f:
        return json.load(f)


champs = load("champions.json")
BY_NAME = {re.sub(r"[^a-z]", "", c["name"].lower()): c["key"] for c in champs.values()}
BY_NAME.update({re.sub(r"[^a-z]", "", c["id"].lower()): c["key"] for c in champs.values()})
NAME = {c["key"]: c["name"] for c in champs.values()}
TL = {n: load(f"tl_all_16_{n}.json") for n in (21, 22, 23)}
changed = {}
for n in (21, 22, 23):
    for e in load(f"notes_26_{n}.json").get("champions", []):
        cid = BY_NAME.get(re.sub(r"[^a-z]", "", e["name"].lower().replace("&willump", "")))
        if cid:
            changed[(n, cid)] = e["type"]


def daily(b):
    g = b["graph"]
    out = {}
    for i, day in enumerate(g["dates"]):
        ne, nd = g["n"]["emerald"][i], g["n"]["diamond_plus"][i]
        if ne + nd:
            out[day] = (ne + nd, (g["wr"]["emerald"][i] * ne + g["wr"]["diamond_plus"][i] * nd) / (ne + nd))
    return out


main_lane = {cid: r["lane"] for cid, r in TL[23]["rows"].items()}
series = {}
for p in glob.glob(os.path.join(CACHE, "build_*_*.json")):
    cid, lane = re.match(r"build_(\d+)_(\w+)\.json", os.path.basename(p)).groups()
    if main_lane.get(cid) == lane:
        b = load(os.path.basename(p))
        if b and "graph" in b:
            series[cid] = daily(b)
dates = sorted({d for s in series.values() for d in s})
avg_day = {}
for d in dates:
    w = sum(s[d][0] for s in series.values() if d in s)
    avg_day[d] = sum(s[d][0] * s[d][1] for s in series.values() if d in s) / w


def days_of(label):
    start = dt.date.fromisoformat(PATCH_DAY[label])
    nxt = {"16.22": "16.23", "16.23": "16.24"}[label]
    end = min(dt.date.fromisoformat(PATCH_DAY[nxt]) - dt.timedelta(days=1), dt.date.fromisoformat(dates[-1]))
    return [(start + dt.timedelta(days=k)).isoformat() for k in range((end - start).days + 1)]


def se2(p, n):
    return 1e4 * p / 100 * (1 - p / 100) / n


res = {"nSeries": len(series), "dates": [dates[0], dates[-1]], "drift": DRIFT}

# Offset check: full-patch 16.22 relative WR from the graph vs from the tier list
offs = []
for cid, s in series.items():
    r = TL[22]["rows"].get(cid)
    ds = [d for d in days_of("16.22") if d in s]
    g = sum(s[d][0] for d in ds)
    if r and r["games"] >= 20000 and r["lane"] == main_lane[cid] and g:
        offs.append(sum(s[d][0] * (s[d][1] - avg_day[d]) for d in ds) / g - (r["wr"] - TL[22]["avg"]))
offs.sort()
res["offsetGraphMinusTierlist16_22"] = {"n": len(offs), "median": round(offs[len(offs) // 2], 3),
                                         "mad": round(sorted(abs(o - offs[len(offs) // 2]) for o in offs)[len(offs) // 2], 3)}


OFFSET = res["offsetGraphMinusTierlist16_22"]["median"]  # graph scale minus tier-list scale, same for every champion


def replay(label, n, prev_from):
    """Per champion: list of (day index, delta, band sd) per daily look after the gate, plus type."""
    out = {}
    ds = days_of(label)
    for cid, s in series.items():
        if prev_from == "tierlist":
            r = TL[n - 1]["rows"].get(cid)
            if not r or r["lane"] != main_lane[cid] or r["games"] < 20000:
                continue
            prev_rel, prev_n, prev_wr = r["wr"] - TL[n - 1]["avg"], r["games"], r["wr"]
        else:  # graph: the full patch before, from the same daily series
            pd_ = [d for d in days_of(prev_from) if d in s]
            prev_n = sum(s[d][0] for d in pd_)
            if prev_n < 20000:
                continue
            prev_rel = sum(s[d][0] * (s[d][1] - avg_day[d]) for d in pd_) / prev_n
            prev_wr = sum(s[d][0] * s[d][1] for d in pd_) / prev_n
        g = w = a = 0.0
        looks = []
        for k, d in enumerate(ds):
            if d not in s:
                continue
            gd, wd = s[d]
            g += gd
            w += gd * wd
            a += gd * avg_day[d]
            if g >= GATE:
                delta = (w - a) / g - prev_rel - (OFFSET if prev_from == "tierlist" else 0.0)
                sd = math.sqrt(se2(prev_wr, prev_n) + se2(w / g, g) + DRIFT ** 2)
                looks.append((k + 1, delta, sd))
        if looks:
            t = changed.get((n, cid), "none")
            out[cid] = {"type": t, "clean": t == "none" and (n - 1, cid) not in changed, "looks": looks}
    return out


def score(rep, c_live, c_final=2.0, sel=lambda r: r["clean"]):
    rows = [r for r in rep.values() if sel(r)]
    ever = final = retract = live = 0
    for r in rows:
        L = r["looks"]
        cl = [abs(d) >= c_live * sd for _, d, sd in L[:-1]]
        fin = abs(L[-1][1]) >= c_final * L[-1][2]
        live += any(cl)
        final += fin
        ever += any(cl) or fin
        retract += any(cl) and not fin
    k = len(rows)
    return {"n": k, "anyClaim": round(ever / k * 100, 1), "liveClaim": round(live / k * 100, 1),
            "final": round(final / k * 100, 1), "retract": round(retract / k * 100, 1)}


def first_day(rep, c, sel):
    out = []
    for r in rep.values():
        if sel(r):
            out.append(next((k for k, d, sd in r["looks"] if abs(d) >= c * sd and d * {"buff": 1, "nerf": -1}[r["type"]] > 0), None))
    return out


E = {}
for label, n, prev in (("16.22", 22, "tierlist"), ("16.23", 23, "tierlist"), ("16.23", 23, "16.22")):
    rep = replay(label, n, prev)
    key = f"{label}/prev={prev}"
    E[key] = {"current(2 live, 2 done)": score(rep, 2.0), f"live {C_LIVE}, done 2": score(rep, C_LIVE),
              "live 2.55, done 2": score(rep, 2.55), "live 2.75, done 2": score(rep, 2.75)}
    bn = lambda r: r["type"] in ("buff", "nerf")
    for c in (2.0, C_LIVE):
        fd = first_day(rep, c, bn)
        E[key][f"buffNerf firstRightClaimDay c={c}"] = {"n": len(fd), "claimed": sum(x is not None for x in fd),
                                                        "days": sorted(x for x in fd if x is not None)}
    # How the null claims are distributed over days (are early days worse than the Gaussian model says?)
    byday = {}
    for r in rep.values():
        if r["clean"]:
            for k, d, sd in r["looks"]:
                b = byday.setdefault(k, [0, 0])
                b[0] += 1
                b[1] += abs(d) >= 2 * sd
    E[key]["nullClaimShareByDay"] = {k: round(v[1] / v[0] * 100, 1) for k, v in sorted(byday.items())}
    # z-scores of the null at each day: sd of delta/sd should be ~1 if the model is right
    zs = {}
    for r in rep.values():
        if r["clean"]:
            for k, d, sd in r["looks"]:
                zs.setdefault(k, []).append(d / sd)
    E[key]["nullZsdByDay"] = {k: round(math.sqrt(sum(z * z for z in v) / len(v)), 2) for k, v in sorted(zs.items())}
    print(key, json.dumps(E[key]), flush=True)
res["replay"] = E

# Overdispersion: within a patch, do daily win rates scatter more than binomial? phi = mean of
# (rel_day - rel_patch)^2 / (p(1-p)/n_day) over days 3+ (days 1-2 excluded: early-patch shift)
phis = []
for label in ("16.22", "16.23"):
    ds = days_of(label)[2:]
    for cid, s in series.items():
        xs = [(s[d][0], s[d][1] - avg_day[d]) for d in ds if d in s and s[d][0] >= 500]
        if len(xs) < 8:
            continue
        g = sum(x[0] for x in xs)
        m = sum(x[0] * x[1] for x in xs) / g
        p = 0.5
        phis.append(sum((x[1] - m) ** 2 / (1e4 * p * (1 - p) / x[0]) for x in xs) / (len(xs) - 1))
phis.sort()
res["overdispersion"] = {"n": len(phis), "median": round(phis[len(phis) // 2], 2), "mean": round(sum(phis) / len(phis), 2),
                         "p25": round(phis[len(phis) // 4], 2), "p75": round(phis[3 * len(phis) // 4], 2)}
print("overdispersion", res["overdispersion"])

# Day-1/2 bias: (cumulative rel after day k) - (rel over the whole patch), clean champions
bias = {}
for label in ("16.22", "16.23"):
    ds = days_of(label)
    for cid, s in series.items():
        if (int(label[3:]), cid) in changed or (int(label[3:]) - 1, cid) in changed:
            continue
        xs = [(s[d][0], s[d][1] - avg_day[d]) for d in ds if d in s]
        G = sum(x[0] for x in xs)
        if G < 40000:
            continue
        fin = sum(x[0] * x[1] for x in xs) / G
        g = w = 0
        for k, x in enumerate(xs[:5]):
            g += x[0]
            w += x[0] * x[1]
            bias.setdefault(f"{label}/day{k + 1}", []).append(w / g - fin)
res["earlyBias"] = {k: {"n": len(v), "mean": round(sum(v) / len(v), 3),
                        "rms": round(math.sqrt(sum(x * x for x in v) / len(v)), 3)} for k, v in bias.items()}
print("earlyBias", res["earlyBias"])
res["offset"] = res.pop("offsetGraphMinusTierlist16_22")
print("offset", res["offset"])
json.dump(res, open(os.path.join(OUT, "seq_empirical.json"), "w"), indent=1)

# His own live replay for 16.23 (page scale: tier-list 16.22 before, graph live corrected for the offset)
kz = replay("16.23", 23, "tierlist").get("121")
res["khaLive16_23"] = [{"day": k, "delta": round(d, 2), "z": round(d / sd, 2), "band2": round(2 * sd, 2)} for k, d, sd in kz["looks"]]
print("kha", res["khaLive16_23"])

# In-patch drift: error of the day-k cumulative read vs the whole patch, minus what sampling alone gives
# (sigma^2 (1/n_k - 1/N) for the part of the patch not yet seen). Clean champions with >= 40k games.
ipd = {}
for label in ("16.22",):  # the finished patch only
    ds = days_of(label)
    for cid, s in series.items():
        if (22, cid) in changed or (21, cid) in changed:
            continue
        xs = [(s[d][0], s[d][1] - avg_day[d], s[d][1]) for d in ds if d in s]
        G = sum(x[0] for x in xs)
        if G < 40000:
            continue
        fin = sum(x[0] * x[1] for x in xs) / G
        p = sum(x[0] * x[2] for x in xs) / G / 100
        g = w = 0
        for k, x in enumerate(xs[:10]):
            g += x[0]
            w += x[0] * x[1]
            ipd.setdefault(k + 1, []).append(((w / g - fin) ** 2, 1e4 * p * (1 - p) * (1 / g - 1 / G)))
res["inPatchDrift16_22"] = {k: {"n": len(v), "rmsErr": round(math.sqrt(sum(a for a, _ in v) / len(v)), 3),
                                "rmsSampling": round(math.sqrt(sum(b for _, b in v) / len(v)), 3),
                                "excessSd": round(math.sqrt(max(sum(a - b for a, b in v) / len(v), 0)), 3)} for k, v in ipd.items()}
print("inPatchDrift", res["inPatchDrift16_22"])
json.dump(res, open(os.path.join(OUT, "seq_empirical.json"), "w"), indent=1)
