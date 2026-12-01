"""H1-H4 on the pages h_fetch.py cached (stdlib only, no network).

    python3 scripts/research/h_analyze.py <cache_dir> <out_dir>

H1  Do Riot's champion changes move win rate beyond noise? (per patch, WR vs the average champion)
H2  Regression to the mean: nerf effect net of what unchanged champions with the same start do anyway
H3  Does the early-patch WR predict the end of the patch? raw vs shrunk toward last patch
H4  How fast does pick rate react to buffs and nerfs? (daily graph)
Writes results.json to out_dir and prints the numbers the report quotes.
"""
import datetime as dt
import glob
import json
import math
import os
import re
import statistics as st
import sys

CACHE, OUT = sys.argv[1], sys.argv[2]
FIRST, LAST = 13, 23
LIVE = 23  # 16.23 is live (14 of its 21 days): its tier list row is a partial patch
KHA = "121"
MIN_GAMES = 1000
PATCH_DAY = {"16.21": "2026-10-21", "16.22": "2026-11-04", "16.23": "2026-11-18", "16.24": "2026-12-09"}
res = {}


def load(name):
    p = os.path.join(CACHE, name)
    if not os.path.exists(p):
        return None
    with open(p) as f:
        return json.load(f)


champs = load("champions.json")
NAME = {c["key"]: c["name"] for c in champs.values()}
BY_NAME = {re.sub(r"[^a-z]", "", c["name"].lower()): c["key"] for c in champs.values()}
BY_NAME.update({re.sub(r"[^a-z]", "", c["id"].lower()): c["key"] for c in champs.values()})
TL = {n: load(f"tl_all_16_{n}.json") for n in range(FIRST, LAST + 1)}
for n, t in TL.items():
    assert t and t.get("patch") == f"16.{n}", (n, t and t.get("patch"))
NOTES = {n: load(f"notes_26_{n}.json") for n in range(FIRST, LAST + 1)}


def cid_of(name):
    return BY_NAME.get(re.sub(r"[^a-z]", "", name.lower().replace("&willump", "")))


# ---------- tiny stats helpers ----------

def mean(x):
    return sum(x) / len(x) if x else float("nan")


def se_mean(x):
    return st.stdev(x) / math.sqrt(len(x)) if len(x) > 1 else float("nan")


def pearson(x, y):
    mx, my = mean(x), mean(y)
    sx = math.sqrt(sum((a - mx) ** 2 for a in x))
    sy = math.sqrt(sum((b - my) ** 2 for b in y))
    return sum((a - mx) * (b - my) for a, b in zip(x, y)) / (sx * sy)


def solve(A, b):
    n = len(A)
    M = [row[:] + [b[i]] for i, row in enumerate(A)]
    for i in range(n):
        p = max(range(i, n), key=lambda r: abs(M[r][i]))
        M[i], M[p] = M[p], M[i]
        for r in range(n):
            if r != i:
                f = M[r][i] / M[i][i]
                M[r] = [a - f * c for a, c in zip(M[r], M[i])]
    return [M[i][n] / M[i][i] for i in range(n)]


def inv(A):
    n = len(A)
    cols = [solve(A, [1.0 if i == j else 0.0 for i in range(n)]) for j in range(n)]
    return [[cols[j][i] for j in range(n)] for i in range(n)]


def ols(X, y, w=None, names=None):
    """Weighted least squares with heteroskedasticity-robust (HC1) standard errors."""
    w = w or [1.0] * len(y)
    k = len(X[0])
    XtWX = [[sum(w[i] * X[i][a] * X[i][b] for i in range(len(y))) for b in range(k)] for a in range(k)]
    XtWy = [sum(w[i] * X[i][a] * y[i] for i in range(len(y))) for a in range(k)]
    beta = solve(XtWX, XtWy)
    Ainv = inv(XtWX)
    e = [y[i] - sum(X[i][a] * beta[a] for a in range(k)) for i in range(len(y))]
    meat = [[sum((w[i] * e[i]) ** 2 * X[i][a] * X[i][b] for i in range(len(y))) for b in range(k)] for a in range(k)]
    V = [[sum(Ainv[a][c] * meat[c][d] * Ainv[d][b] for c in range(k) for d in range(k)) for b in range(k)] for a in range(k)]
    adj = len(y) / (len(y) - k)
    return {(names[a] if names else a): (round(beta[a], 3), round(math.sqrt(V[a][a] * adj), 3)) for a in range(k)}


def se_pts(p1, n1, p2, n2):
    p = (p1 + p2) / 200
    return 100 * math.sqrt(p * (1 - p) * (1 / n1 + 1 / n2))


# ---------- change size from the patch-note lines ----------
NUM = r"\d+(?:\.\d+)?%?(?:\s*/\s*\d+(?:\.\d+)?%?)*"
TO_FROM = re.compile(rf"\bto\s+(?:[^\d]{{0,25}}?)({NUM})[^.;]*?\bfrom\s+(?:[^\d]{{0,25}}?)({NUM})", re.I)


def nums(s):
    return [float(x) for x in re.findall(r"\d+(?:\.\d+)?", s)]


def line_size(text):
    """|log(new/old)| averaged over ranks for one "... to A from B" line, None when no numbers pair up."""
    m = TO_FROM.search(text)
    if not m:
        return None
    a, b = nums(m.group(1)), nums(m.group(2))
    if len(a) == 1 and len(b) > 1:
        a = a * len(b)
    if len(b) == 1 and len(a) > 1:
        b = b * len(a)
    if len(a) != len(b) or not a:
        return None
    r = [abs(math.log(x / y)) for x, y in zip(a, b) if x > 0 and y > 0]
    return mean(r) if r else None


def change_of(entry):
    lines = [d for c in entry["changes"] for d in c["details"]]
    sizes = [s for s in (line_size(t) for t in lines) if s is not None]
    return {"type": entry["type"], "lines": len(lines), "parsed": len(sizes), "size": sum(sizes),
            "maxSize": max(sizes) if sizes else 0.0}


changed = {}  # (n, cid) -> change
unmatched = set()
for n, notes in NOTES.items():
    for e in (notes or {}).get("champions", []):
        cid = cid_of(e["name"])
        if not cid:
            unmatched.add(e["name"])
            continue
        changed[(n, cid)] = change_of(e)
res["unmatchedNames"] = sorted(unmatched)

# ---------- H1 / H2 rows: one per champion-patch ----------
rows = []
for n in range(FIRST + 1, LAST + 1):
    a, b = TL[n - 1], TL[n]
    for cid, rb in b["rows"].items():
        ra = a["rows"].get(cid)
        if not ra or ra["lane"] != rb["lane"] or min(ra["games"], rb["games"]) < MIN_GAMES:
            continue
        rel_a, rel_b = ra["wr"] - a["avg"], rb["wr"] - b["avg"]
        prev = TL.get(n - 2, {}).get("rows", {}).get(cid) if n - 2 >= FIRST else None
        ch = changed.get((n, cid))
        rows.append({
            "n": n, "cid": cid, "name": NAME.get(cid, cid), "lane": rb["lane"],
            "relA": rel_a, "relB": rel_b, "d": rel_b - rel_a,
            "se": se_pts(ra["wr"], ra["games"], rb["wr"], rb["games"]),
            "gA": ra["games"], "gB": rb["games"], "prA": ra["pr"], "prB": rb["pr"],
            "relPrev": (prev["wr"] - TL[n - 2]["avg"]) if prev and prev["lane"] == rb["lane"] and prev["games"] >= MIN_GAMES else None,
            "type": ch["type"] if ch else "none", "ch": ch,
            "chPrev": (n - 1, cid) in changed,
        })

unch = [r for r in rows if r["type"] == "none"]
drift2 = mean([r["d"] ** 2 for r in unch]) - mean([r["se"] ** 2 for r in unch])
drift = math.sqrt(max(drift2, 0))
for r in rows:
    r["band"] = 2 * math.sqrt(r["se"] ** 2 + drift ** 2)
    r["beyond"] = abs(r["d"]) >= r["band"]
    r["sgn"] = {"buff": 1, "nerf": -1}.get(r["type"], 0)

h1 = {"rows": len(rows), "patches": f"16.{FIRST + 1}-16.{LAST}", "drift": round(drift, 3),
      "medianSe": round(st.median(r["se"] for r in rows), 3), "medianBand": round(st.median(r["band"] for r in rows), 3)}
for t in ("buff", "nerf", "change", "none"):
    g = [r for r in rows if r["type"] == t]
    up = sum(1 for r in g if r["beyond"] and r["d"] > 0)
    dn = sum(1 for r in g if r["beyond"] and r["d"] < 0)
    h1[t] = {"n": len(g), "beyond": sum(r["beyond"] for r in g), "up": up, "down": dn,
             "beyondShare": round(sum(r["beyond"] for r in g) / len(g) * 100, 1),
             "meanD": round(mean([r["d"] for r in g]), 3), "seMeanD": round(se_mean([r["d"] for r in g]), 3),
             "medianD": round(st.median(r["d"] for r in g), 3),
             "meanAbsD": round(mean([abs(r["d"]) for r in g]), 3),
             "excessVar": round(mean([r["d"] ** 2 for r in g]) - mean([r["se"] ** 2 for r in g]), 3),
             "meanPrChangeRel": round(mean([(r["prB"] / r["prA"] - 1) * 100 for r in g if r["prA"]]), 1)}
# Wrong-way moves: a buff that ended clearly weaker, a nerf clearly stronger
h1["buff"]["wrongWay"] = h1["buff"]["down"]
h1["nerf"]["wrongWay"] = h1["nerf"]["up"]
# Excluding the live, partial patch (16.23)
h1["fullPatchesOnly"] = {t: round(sum(r["beyond"] for r in rows if r["type"] == t and r["n"] < LIVE) /
                                  max(1, sum(1 for r in rows if r["type"] == t and r["n"] < LIVE)) * 100, 1)
                         for t in ("buff", "nerf", "change", "none")}
# Clean control: unchanged this patch AND the one before
cl = [r for r in unch if not r["chPrev"]]
h1["noneClean"] = {"n": len(cl), "beyondShare": round(sum(r["beyond"] for r in cl) / len(cl) * 100, 1)}

# Games bins: does a change move low-game champions more? (signed effect: + = moved the way Riot meant)
bins = sorted(r["gB"] for r in rows)
cuts = [bins[len(bins) // 3], bins[2 * len(bins) // 3]]
h1["gameBins"] = []
for lo, hi in ((0, cuts[0]), (cuts[0], cuts[1]), (cuts[1], 10 ** 9)):
    g = [r for r in rows if lo <= r["gB"] < hi]
    bn = [r for r in g if r["sgn"]]
    un = [r for r in g if r["type"] == "none"]
    h1["gameBins"].append({
        "games": [lo, hi if hi < 10 ** 9 else None], "nBuffNerf": len(bn), "nNone": len(un),
        "signedEffect": round(mean([r["sgn"] * r["d"] for r in bn]), 3), "seSigned": round(se_mean([r["sgn"] * r["d"] for r in bn]), 3),
        "excessVarChanged": round(mean([r["d"] ** 2 - r["se"] ** 2 for r in bn]), 3),
        "excessVarNone": round(mean([r["d"] ** 2 - r["se"] ** 2 for r in un]), 3),
        "beyondChanged": round(sum(r["beyond"] for r in bn) / len(bn) * 100, 1),
        "beyondNone": round(sum(r["beyond"] for r in un) / len(un) * 100, 1)})
bn = [r for r in rows if r["sgn"]]
h1["signedVsLogGames"] = {"r": round(pearson([math.log(r["gB"]) for r in bn], [r["sgn"] * r["d"] for r in bn]), 3), "n": len(bn)}

# Dose-response: signed effect vs number of lines and vs parsed size
dz = [r for r in bn if r["ch"]["parsed"]]
h1["dose"] = {
    "nWithLines": len(bn), "nWithNumbers": len(dz),
    "rLines": round(pearson([r["ch"]["lines"] for r in bn], [r["sgn"] * r["d"] for r in bn]), 3),
    "rSize": round(pearson([r["ch"]["size"] for r in dz], [r["sgn"] * r["d"] for r in dz]), 3),
    "rSizeLog": round(pearson([math.log(r["ch"]["size"] + 0.01) for r in dz], [r["sgn"] * r["d"] for r in dz]), 3),
    "fit": ols([[1.0, r["ch"]["size"]] for r in dz], [r["sgn"] * r["d"] for r in dz], names=["const", "size"]),
    "medianSize": round(st.median(r["ch"]["size"] for r in dz), 3),
}
q = sorted(dz, key=lambda r: r["ch"]["size"])
third = len(q) // 3
h1["dose"]["tertiles"] = [{"sizeRange": [round(g[0]["ch"]["size"], 3), round(g[-1]["ch"]["size"], 3)], "n": len(g),
                           "signed": round(mean([r["sgn"] * r["d"] for r in g]), 3), "se": round(se_mean([r["sgn"] * r["d"] for r in g]), 3),
                           "beyondRightWay": round(sum(1 for r in g if r["beyond"] and r["sgn"] * r["d"] > 0) / len(g) * 100, 1)}
                          for g in (q[:third], q[third:2 * third], q[2 * third:])]
# Biggest movers, for the report
h1["biggestBuffs"] = [(r["name"], f"16.{r['n']}", round(r["d"], 2), round(r["band"], 2)) for r in sorted([r for r in rows if r["type"] == "buff"], key=lambda r: -r["d"])[:5]]
h1["biggestNerfs"] = [(r["name"], f"16.{r['n']}", round(r["d"], 2), round(r["band"], 2)) for r in sorted([r for r in rows if r["type"] == "nerf"], key=lambda r: r["d"])[:5]]
h1["kha"] = [(f"16.{r['n']}", r["type"], round(r["d"], 2), round(r["band"], 2), r["beyond"]) for r in rows if r["cid"] == KHA]
res["H1"] = h1

# ---------- H2: regression to the mean ----------
X, y, w = [], [], []
for r in rows:
    X.append([1.0, r["relA"], r["relA"] * 100000 / r["gA"], 1.0 if r["type"] == "nerf" else 0.0,
              1.0 if r["type"] == "buff" else 0.0, 1.0 if r["type"] == "change" else 0.0])
    y.append(r["d"])
names = ["const", "startRel", "startRel_x_100kOverGames", "nerf", "buff", "adjust"]
h2 = {"n": len(rows), "fit": ols(X, y, names=names)}
h2["fitNoRtm"] = ols([x[:1] + x[3:] for x in X], y, names=["const", "nerf", "buff", "adjust"])
# Unchanged only: how much of a start above average melts away by itself
h2["unchangedSlope"] = ols([[1.0, r["relA"]] for r in unch], [r["d"] for r in unch], names=["const", "startRel"])
# Matched comparison: champions nerfed off a strong patch vs unchanged champions with the same start (0.5-pt bins)
hot = [r for r in rows if r["type"] == "nerf" and r["relA"] >= 1.0]
pool = [r for r in unch if r["relA"] >= 0.5]
match = []
for r in hot:
    near = sorted(pool, key=lambda u: abs(u["relA"] - r["relA"]) + 0.3 * abs(math.log(u["gA"] / r["gA"])))[:10]
    match.append(mean([u["d"] for u in near]))
h2["matched"] = {"nNerfedHot": len(hot), "startMean": round(mean([r["relA"] for r in hot]), 2),
                 "nerfedDrop": round(mean([r["d"] for r in hot]), 3), "seNerfed": round(se_mean([r["d"] for r in hot]), 3),
                 "unchangedSameStartDrop": round(mean(match), 3),
                 "net": round(mean([r["d"] for r in hot]) - mean(match), 3),
                 "seNet": round(se_mean([r["d"] - m for r, m in zip(hot, match)]), 3),
                 "shareOfDropFromRtm": round(mean(match) / mean([r["d"] for r in hot]) * 100, 1)}
allnerf = [r for r in rows if r["type"] == "nerf"]
h2["allNerfs"] = {"n": len(allnerf), "startMean": round(mean([r["relA"] for r in allnerf]), 2),
                  "rawDrop": round(mean([r["d"] for r in allnerf]), 3)}
allbuff = [r for r in rows if r["type"] == "buff"]
h2["allBuffs"] = {"n": len(allbuff), "startMean": round(mean([r["relA"] for r in allbuff]), 2),
                  "rawGain": round(mean([r["d"] for r in allbuff]), 3)}
# Start WR -> two patches later (relPrev available): is a high WR sticky or does it melt?
nxt_ = {(r["n"], r["cid"]): r for r in rows}
for t in ("nerf", "buff"):
    after = [nxt_[(r["n"] + 1, r["cid"])] for r in rows if r["type"] == t and (r["n"] + 1, r["cid"]) in nxt_
             and nxt_[(r["n"] + 1, r["cid"])]["type"] == "none"]
    h2[f"{t}NextPatchUnchanged"] = {"n": len(after), "meanD": round(mean([a["d"] for a in after]), 3),
                                     "se": round(se_mean([a["d"] for a in after]), 3)}
res["H2"] = h2
kb = [r for r in rows if r["type"] == "buff"]
kz = [r for r in kb if r["cid"] == KHA]
if kz:
    res["H1"]["khaBuffPercentile"] = [(f"16.{r['n']}", round(sum(1 for b in kb if b["d"] < r["d"]) / len(kb) * 100)) for r in kz]

# ---------- daily graph (H3, H4) ----------
DAYS = None


def daily(b):
    """Emerald+ daily series from a build page graph: emerald + diamond_plus, games-weighted."""
    g = b["graph"]
    out = []
    for i, day in enumerate(g["dates"]):
        ne, nd = g["n"]["emerald"][i], g["n"]["diamond_plus"][i]
        if not ne + nd:
            out.append((day, 0, None, None))
            continue
        wr = (g["wr"]["emerald"][i] * ne + g["wr"]["diamond_plus"][i] * nd) / (ne + nd)
        pe, pd = g["pr"]["emerald"][i], g["pr"]["diamond_plus"][i]
        tot = (ne / pe * 100 if pe else 0) + (nd / pd * 100 if pd else 0)
        out.append((day, ne + nd, wr, (ne + nd) / tot * 100 if tot else None))
    return out


builds = {}
for p in glob.glob(os.path.join(CACHE, "build_*_*.json")):
    cid, lane = re.match(r"build_(\d+)_(\w+)\.json", os.path.basename(p)).groups()
    b = load(os.path.basename(p))
    if b and "graph" in b:
        builds[(cid, lane)] = b
main_lane = {cid: r["lane"] for cid, r in TL[LAST]["rows"].items()}
series = {cid: daily(builds[(cid, ln)]) for cid, ln in main_lane.items() if (cid, ln) in builds}
dates = next(iter(series.values()))
dates = [d for d, *_ in dates]
res["graphDates"] = [dates[0], dates[-1]]

# Validation: graph Emerald+ games over a patch's days vs the tier list's games for that patch
val = []
for cid, s in series.items():
    for label, n in (("16.22", 22),):
        rows_tl = TL[n]["rows"].get(cid)
        if not rows_tl:
            continue
        d0, d1 = PATCH_DAY[label], PATCH_DAY["16.23"]
        g_all = sum(x[1] for x in s if d0 <= x[0] < d1)
        g_no0 = sum(x[1] for x in s if d0 < x[0] < d1)
        g_with_next = sum(x[1] for x in s if d0 <= x[0] <= d1)
        val.append((rows_tl["games"], g_all, g_no0, g_with_next))
res["validation"] = {
    "n": len(val),
    "ratio_patchday_to_dayBeforeNext": round(st.median(v[1] / v[0] for v in val), 3),
    "ratio_dayAfterPatch_to_dayBeforeNext": round(st.median(v[2] / v[0] for v in val), 3),
    "ratio_patchday_to_nextPatchDay": round(st.median(v[3] / v[0] for v in val), 3),
}
# WR check: graph-weighted WR over the 16.22 days vs tier list 16.22 WR
wr_err = []
for cid, s in series.items():
    t = TL[22]["rows"].get(cid)
    xs = [x for x in s if PATCH_DAY["16.22"] <= x[0] < PATCH_DAY["16.23"] and x[1]]
    if t and xs and t["games"] > 20000:
        wr_err.append(sum(x[1] * x[2] for x in xs) / sum(x[1] for x in xs) - t["wr"])
res["validation"]["wrGraphMinusTierlist_median"] = round(st.median(wr_err), 3)
res["validation"]["wrGraphMinusTierlist_mad"] = round(st.median(abs(e) for e in wr_err), 3)

# Daily average champion (all champions' main-lane games): the day's baseline
avg_day = {}
for i, d in enumerate(dates):
    w = sum(s[i][1] for s in series.values() if s[i][2] is not None)
    avg_day[d] = sum(s[i][1] * s[i][2] for s in series.values() if s[i][2] is not None) / w if w else None


# ---------- H3: early read vs final ----------
def cum(s, start, end_excl, upto):
    """Games and wins from start (incl) through upto (incl) before end_excl."""
    xs = [x for x in s if start <= x[0] <= upto and x[0] < end_excl and x[1]]
    g = sum(x[1] for x in xs)
    return g, sum(x[1] * x[2] / 100 for x in xs)


def day(start, k):
    return (dt.date.fromisoformat(start) + dt.timedelta(days=k)).isoformat()


jungle_top = [cid for cid, _ in sorted(load(f"tl_jungle_16_{LAST}.json")["rows"].items(), key=lambda kv: -kv[1]["games"])[:30]]
jseries = {cid: daily(builds[(cid, "jungle")]) for cid in jungle_top if (cid, "jungle") in builds}


def graph_rel(s, d0, d1):
    """WR vs the daily average champion over [d0, d1) from the graph itself (same lane as the series).
    For 16.21 the graph holds only its last 7 days (10-28 .. 11-03)."""
    xs = [x for x in s if d0 <= x[0] < d1 and x[1]]
    g = sum(x[1] for x in xs)
    if g < 5000:
        return None
    return sum(x[1] * (x[2] - avg_day[x[0]]) for x in xs) / g


def h3_patch(sers, label, n, final_upto, kgrid=(0, 2000, 5000, 10000, 20000, 40000, 80000, 160000), prior="prev"):
    """Errors (points) of the cumulative WR after day k vs the patch's final WR, raw and shrunk toward the
    patch before (pseudo-games k0). Day 1 = Riot's patch day: the graph's days from patch day to the day before
    the next patch add up to the tier list's games for the patch (see validation), so patch day is the patch's first day.
    prior: "prev" = last patch's WR vs average; "prevPlusTypical" = that plus the typical effect of the change type (H1)."""
    start, nxt = PATCH_DAY[label], PATCH_DAY.get(f"16.{n + 1}")
    out = {}
    for k0 in kgrid:
        per_day = {}
        for dd in range(0, 12):
            errs, errs_rest, errs_ch, errs_un, signed = [], [], [], [], {}
            upto = day(start, dd)
            if upto > final_upto:
                break
            for cid, s in sers.items():
                prev = graph_rel(s, PATCH_DAY[f"16.{n - 1}"], start)
                gF, wF = cum(s, start, nxt, final_upto)
                g, w = cum(s, start, nxt, upto)
                if not prev or gF < 20000 or not g:
                    continue
                prev_rel = prev
                ct = changed.get((n, cid), {}).get("type", "none")
                if prior == "prevPlusTypical":
                    prev_rel += TYPICAL.get(ct, 0.0)
                # targets and forecasts as WR vs the average champion of the same days
                avgF = sum(avg_day[x[0]] * x[1] for x in s if start <= x[0] <= final_upto) / gF
                avgK = sum(avg_day[x[0]] * x[1] for x in s if start <= x[0] <= upto) / g
                final = wF / gF * 100 - avgF
                raw = w / g * 100 - avgK
                pred = (g * raw + k0 * prev_rel) / (g + k0)
                errs.append(pred - final)
                (errs_ch if ct in ("buff", "nerf") else errs_un).append(pred - final)
                signed.setdefault(ct, []).append(pred - final)
                gR, wR = gF - g, wF - w
                if gR > 5000:
                    avgR = (avgF * gF - avgK * g) / gR
                    errs_rest.append(pred - (wR / gR * 100 - avgR))
            if errs:
                per_day[dd + 1] = {"n": len(errs), "mae": round(mean([abs(e) for e in errs]), 3),
                                   "rmse": round(math.sqrt(mean([e * e for e in errs])), 3),
                                   "maeRest": round(mean([abs(e) for e in errs_rest]), 3) if errs_rest else None,
                                   "within05": round(sum(abs(e) <= 0.5 for e in errs) / len(errs) * 100),
                                   "maeBuffNerf": round(mean([abs(e) for e in errs_ch]), 3) if errs_ch else None, "nBuffNerf": len(errs_ch),
                                   "maeUnchanged": round(mean([abs(e) for e in errs_un]), 3),
                                   "meanSignedErr": {t: round(mean(v), 3) for t, v in signed.items()}}
        out[k0] = per_day
    return out


# Typical effect per label from patches before the two forecast here (16.14-16.21), so 26.22/26.23 don't leak in
TYPICAL = {t: mean([r["d"] for r in rows if r["type"] == t and r["n"] <= 21]) for t in ("buff", "nerf")}
res["H3typical"] = {t: round(v, 3) for t, v in TYPICAL.items()}
h3 = {}
for nm_, sers in (("allMainLane", series), ("top30Junglers", jseries)):
    for pr_ in ("prev", "prevPlusTypical"):
        h3[f"{nm_}/{pr_}"] = {"16.22": h3_patch(sers, "16.22", 22, day(PATCH_DAY["16.23"], -1), prior=pr_),
                              "16.23_upto_11-29": h3_patch(sers, "16.23", 23, "2026-11-29", prior=pr_)}
# Changed vs unchanged champions at day 2, raw vs best shrink (16.22, all main lane)
res["H3"] = h3


# ---------- H4: pick rate reaction ----------
def h4_patch(sers, label, n, last_day):
    base_days = [day(PATCH_DAY[label], -k) for k in range(1, 6)]
    plat_days = [day(PATCH_DAY[label], k) for k in range(7, 14) if day(PATCH_DAY[label], k) <= last_day]
    out = []
    for cid, s in sers.items():
        by = {x[0]: x[3] for x in s if x[3] is not None}
        if not all(d in by for d in base_days + plat_days):
            continue
        base = mean([by[d] for d in base_days])
        noise = st.stdev([by[d] for d in base_days])
        plat = mean([by[d] for d in plat_days])
        tr = [(by.get(day(PATCH_DAY[label], k)) - base) / (plat - base) if plat != base and by.get(day(PATCH_DAY[label], k)) is not None else None
              for k in range(0, 14)]
        ch = changed.get((n, cid))
        out.append({"cid": cid, "name": NAME.get(cid, cid), "type": ch["type"] if ch else "none", "base": base, "plat": plat,
                    "rel": (plat / base - 1) * 100 if base else 0, "clear": abs(plat - base) > max(3 * noise, 0.1 * base),
                    "traj": tr, "raw": [by.get(day(PATCH_DAY[label], k)) for k in range(-5, 14)]})
    return out


h4rows = h4_patch(series, "16.22", 22, "2026-11-17") + h4_patch(series, "16.23", 23, "2026-11-30")
h4 = {}
for t in ("buff", "nerf", "change", "none"):
    g = [r for r in h4rows if r["type"] == t]
    c = [r for r in g if r["clear"]]
    half = []
    for r in c:
        k = next((i for i, v in enumerate(r["traj"]) if v is not None and v >= 0.5), None)
        half.append(k)
    pooled = [round(st.median(r["traj"][i] for r in c if r["traj"][i] is not None), 2) if c else None for i in range(0, 14)]
    agg = []
    for i in range(0, 14):
        num_ = sum(abs((r["raw"][5 + i] or r["base"]) - r["base"]) * (1 if (r["plat"] - r["base"]) * ((r["raw"][5 + i] or r["base"]) - r["base"]) >= 0 else -1) for r in g)
        den_ = sum(abs(r["plat"] - r["base"]) for r in g)
        agg.append(round(num_ / den_, 2) if den_ else None)
    h4[t] = {"n": len(g), "clear": len(c), "pooledShareOfChange_day0to13": agg, "medianRelPrChange": round(st.median(r["rel"] for r in g), 1) if g else None,
             "meanRelPrChange": round(mean([r["rel"] for r in g]), 1) if g else None,
             "halfDay": sorted(x for x in half if x is not None), "medianHalfDay": st.median([x for x in half if x is not None]) if any(x is not None for x in half) else None,
             "medianTrajectory_day0to13": pooled,
             "clearList": [(r["name"], round(r["rel"]), next((i for i, v in enumerate(r["traj"]) if v is not None and v >= 0.5), None)) for r in c]}
# Day-of-week / patch-day effect on everyone: unchanged champions' median relative PR by day
h4["kha"] = [(r["type"], round(r["base"], 2), round(r["plat"], 2), [round(x, 2) if x else None for x in r["raw"]]) for r in h4rows if r["cid"] == KHA]
res["H4"] = h4

os.makedirs(OUT, exist_ok=True)
with open(os.path.join(OUT, "results.json"), "w") as f:
    json.dump(res, f, indent=1, default=str)
with open(os.path.join(OUT, "h1_rows.json"), "w") as f:
    json.dump([{k: v for k, v in r.items()} for r in rows], f, default=str)
print(json.dumps(res, indent=1, default=str))
