"""Analysis for the H11-H14 research. Reads the h4_fetch.py cache folder, prints the numbers the report
quotes and writes JSON next to it. Standard library only.

    python3 h4_analyze.py DATA_DIR h12|h14|h13|h11
"""
import collections
import datetime as dt
import glob
import json
import math
import os
import random
import re
import statistics as st
import sys

D = sys.argv[1] if len(sys.argv) > 1 else "."
KHA = "121"
PATCHES = list(range(13, 24))
MIN_GAMES = 20000  # both patches: gap noise under ~0.35 pts, so the fit is about real moves


def load(name):
    p = os.path.join(D, name)
    if not os.path.exists(p):
        return None
    with open(p) as f:
        return json.load(f)


def norm(s):
    return re.sub(r"[^a-z0-9]", "", s.lower())


CHAMPS = load("champions.json")
NAME2CID = {norm(v["name"]): v["key"] for v in CHAMPS.values()}
CID2NAME = {v["key"]: v["name"] for v in CHAMPS.values()}


def tier_lists():
    """{n: {cid: row + gap}} for Emerald+ lane=all (each champion's main lane)."""
    out = {}
    for n in PATCHES:
        t = load(f"tl_all_16_{n}.json")
        assert t["patch"] == f"16.{n}"
        out[n] = {c: {**r, "gap": r["wr"] - t["avg"]} for c, r in t["rows"].items() if r.get("games")}
    return out


def decisions():
    """{n: {cid: type}} from riftpatchnotes 26.n (changes that go live in game version 16.n)."""
    out = {}
    for n in range(13, 25):
        notes = load(f"notes_26_{n}.json")
        if not notes:
            continue
        out[n] = {NAME2CID[norm(e["name"])]: e["type"] for e in notes["champions"]}
    return out


# ---------- small stats helpers ----------

def logistic(xs, ys, iters=50):
    """One-predictor logistic regression by Newton's method. Returns (a, b, loglik, se_b)."""
    a, b = 0.0, 0.0
    for _ in range(iters):
        ga = gb = haa = hab = hbb = 0.0
        for x, y in zip(xs, ys):
            p = 1 / (1 + math.exp(-(a + b * x)))
            ga += y - p
            gb += (y - p) * x
            w = p * (1 - p)
            haa += w
            hab += w * x
            hbb += w * x * x
        det = haa * hbb - hab * hab
        a += (hbb * ga - hab * gb) / det
        b += (haa * gb - hab * ga) / det
    ll = sum(y * math.log(p) + (1 - y) * math.log(1 - p)
             for x, y in zip(xs, ys) for p in [1 / (1 + math.exp(-(a + b * x)))])
    return a, b, ll, math.sqrt(haa / det)


def ols(X, y):
    """Least squares with intercept-free design X (rows). Returns coefficients and residual sd."""
    k = len(X[0])
    xtx = [[sum(r[i] * r[j] for r in X) for j in range(k)] for i in range(k)]
    xty = [sum(r[i] * v for r, v in zip(X, y)) for i in range(k)]
    # Gauss-Jordan
    m = [row[:] + [xty[i]] for i, row in enumerate(xtx)]
    for i in range(k):
        piv = max(range(i, k), key=lambda r: abs(m[r][i]))
        m[i], m[piv] = m[piv], m[i]
        for r in range(k):
            if r != i:
                f = m[r][i] / m[i][i]
                m[r] = [a - f * b for a, b in zip(m[r], m[i])]
    beta = [m[i][k] / m[i][i] for i in range(k)]
    res = [v - sum(b * x for b, x in zip(beta, r)) for r, v in zip(X, y)]
    sd = math.sqrt(sum(e * e for e in res) / (len(y) - k))
    return beta, sd


def corr(a, b):
    ma, mb = st.fmean(a), st.fmean(b)
    sa = math.sqrt(sum((x - ma) ** 2 for x in a))
    sb = math.sqrt(sum((x - mb) ** 2 for x in b))
    return sum((x - ma) * (y - mb) for x, y in zip(a, b)) / (sa * sb)


def wilson(k, n, z=1.96):
    if not n:
        return (0, 0)
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (round(100 * (c - h), 1), round(100 * (c + h), 1))


def q(xs, p):
    xs = sorted(xs)
    i = (len(xs) - 1) * p
    lo = int(i)
    return xs[lo] + (xs[min(lo + 1, len(xs) - 1)] - xs[lo]) * (i - lo)


# ---------- H12: Riot's thermostat ----------

def h12():
    tl, dec = tier_lists(), decisions()
    rows = []  # one per champion x transition into patch n
    for n in PATCHES[1:]:
        for c, r in tl[n].items():
            p1 = tl[n - 1].get(c)
            if not p1 or c not in tl.get(n - 2, {}) and n - 2 >= 13:
                pass
            if not p1:
                continue
            d = dec.get(n, {}).get(c, "none")
            rows.append({"n": n, "cid": c, "gap": r["gap"], "g1": p1["gap"],
                         "g2": tl[n - 2][c]["gap"] if n - 2 in tl and c in tl[n - 2] else None,
                         "d": d, "big": r["games"] >= MIN_GAMES and p1["games"] >= MIN_GAMES})
    print(f"H12 transitions: {len(rows)} champion-patches, 16.14-16.23; decisions",
          collections.Counter(r["d"] for r in rows))

    # 1) response function: P(nerf), P(buff) vs the gap Riot could see; lag 1 (patch before) vs lag 2
    both = [r for r in rows if r["g2"] is not None]
    fits = {}
    for kind in ("nerf", "buff"):
        for lag in ("g1", "g2"):
            a, b, ll, se = logistic([r[lag] for r in both], [int(r["d"] == kind) for r in both])
            fits[(kind, lag)] = (a, b, ll, se)
            print(f"  P({kind}) ~ gap {lag}: a {a:.2f} b {b:.2f} (se {se:.2f}) loglik {ll:.1f} n {len(both)}")
    bins = [(-99, -3), (-3, -2), (-2, -1), (-1, 0), (0, 1), (1, 2), (2, 99)]
    print("  gap at t-1 bin: nerf k/n, buff k/n, other change k/n")
    table = []
    for lo, hi in bins:
        b = [r for r in rows if lo < r["g1"] <= hi]
        kn, kb, kc = (sum(r["d"] == t for r in b) for t in ("nerf", "buff", "change"))
        table.append({"lo": lo, "hi": hi, "n": len(b), "nerf": kn, "buff": kb, "change": kc})
        print(f"   ({lo},{hi}] n {len(b)}: nerf {kn} ({100 * kn / max(len(b), 1):.0f}%), "
              f"buff {kb} ({100 * kb / max(len(b), 1):.0f}%), change {kc}")

    # 2) what each decision does: gap_t = rho * gap_{t-1} + delta_decision + e (big samples only)
    big = [r for r in rows if r["big"]]
    kinds = ["none", "buff", "nerf", "change"]
    X = [[r["g1"]] + [int(r["d"] == k) for k in kinds] for r in big]
    beta, sd = ols(X, [r["gap"] for r in big])
    print(f"  AR+decision (n {len(big)}): rho {beta[0]:.3f}, delta " +
          ", ".join(f"{k} {b:+.2f}" for k, b in zip(kinds, beta[1:])) + f", residual sd {sd:.2f}")
    raw = {k: [r["gap"] - r["g1"] for r in big if r["d"] == k] for k in kinds}
    for k in kinds:
        v = raw[k]
        print(f"   raw change in gap after {k}: mean {st.fmean(v):+.2f} median {st.median(v):+.2f} "
              f"sd {st.pstdev(v):.2f} n {len(v)}")
    by = {k: [r["gap"] - beta[0] * r["g1"] - beta[1 + kinds.index(k)] for r in big if r["d"] == k] for k in kinds}
    sds = {k: st.pstdev(v) for k, v in by.items()}
    print("   residual sd by decision", {k: round(v, 2) for k, v in sds.items()})

    # 3) holdout: fit on transitions into 16.14-16.19, forecast 16.20-16.23 from 16.19 for every champion
    def fit(train):
        b = [r for r in train if r["big"]]
        bt, s = ols([[r["g1"]] + [int(r["d"] == k) for k in kinds] for r in b], [r["gap"] for r in b])
        ar, s0 = ols([[r["g1"], 1] for r in b], [r["gap"] for r in b])
        res = {k: [r["gap"] - bt[0] * r["g1"] - bt[1 + kinds.index(k)] for r in b if r["d"] == k] for k in kinds}
        lg = {kind: logistic([r["g1"] for r in train], [int(r["d"] == kind) for r in train])[:2]
              for kind in ("nerf", "buff", "change")}
        return {"beta": bt, "sd": s, "ar": ar, "sd0": s0, "res": res, "lg": lg}

    def simulate(m, g0, steps, rng, first=None, sims=4000):
        """Paths of the gap: each patch Riot draws a decision from the response function at the gap of the
        patch before, then gap = rho*gap + delta + residual drawn from that decision's own residuals."""
        out = [[] for _ in range(steps)]
        for _ in range(sims):
            g = g0
            for h in range(steps):
                if h == 0 and first:
                    d = first
                else:
                    pn = 1 / (1 + math.exp(-(m["lg"]["nerf"][0] + m["lg"]["nerf"][1] * g)))
                    pb = 1 / (1 + math.exp(-(m["lg"]["buff"][0] + m["lg"]["buff"][1] * g)))
                    pc = 1 / (1 + math.exp(-(m["lg"]["change"][0] + m["lg"]["change"][1] * g)))
                    u = rng.random() * max(1, pn + pb + pc)
                    d = "nerf" if u < pn else "buff" if u < pn + pb else "change" if u < pn + pb + pc else "none"
                k = kinds.index(d)
                g = m["beta"][0] * g + m["beta"][1 + k] + rng.choice(m["res"][d])
                out[h].append(g)
        return out

    rng = random.Random(7)
    train = [r for r in rows if r["n"] <= 19]
    m = fit(train)
    start = {c: r["gap"] for c, r in tl[19].items() if r["games"] >= MIN_GAMES}
    ev = collections.defaultdict(lambda: collections.defaultdict(list))
    for c, g0 in start.items():
        paths = simulate(m, g0, 4, rng, sims=800)
        for h, n in enumerate(range(20, 24)):
            if c not in tl[n]:
                continue
            y = tl[n][c]["gap"]
            ps = paths[h]
            med = q(ps, .5)
            ev["thermo"]["abs"].append((h, abs(y - med)))
            ev["thermo"]["in50"].append((h, q(ps, .25) <= y <= q(ps, .75)))
            ev["thermo"]["in80"].append((h, q(ps, .1) <= y <= q(ps, .9)))
            # pull-to-mean only (no Riot term): AR(1) with intercept, normal noise, sd grows with horizon
            rho, c0 = m["ar"]
            mu, var = g0, 0.0
            for _ in range(h + 1):
                mu, var = rho * mu + c0, rho * rho * var + m["sd0"] ** 2
            s = math.sqrt(var)
            ev["ar"]["abs"].append((h, abs(y - mu)))
            ev["ar"]["in50"].append((h, abs(y - mu) <= 0.674 * s))
            ev["ar"]["in80"].append((h, abs(y - mu) <= 1.2816 * s))
            ev["persist"]["abs"].append((h, abs(y - g0)))
    hold = {}
    print("  holdout 16.20-16.23 from 16.19 (fit 16.14-16.19), champions with >= 20k games:")
    for name, e in ev.items():
        for h in range(4):
            mae = st.fmean([a for hh, a in e["abs"] if hh == h])
            line = f"   {name:8s} h{h + 1}: MAE {mae:.2f}"
            hold.setdefault(name, {})[h + 1] = {"mae": round(mae, 2), "n": sum(1 for hh, _ in e["abs"] if hh == h)}
            if "in50" in e:
                c50 = st.fmean([v for hh, v in e["in50"] if hh == h])
                c80 = st.fmean([v for hh, v in e["in80"] if hh == h])
                hold[name][h + 1].update(c50=round(c50, 2), c80=round(c80, 2))
                line += f", in 50% band {c50:.0%}, in 80% band {c80:.0%}"
            print(line)
    # paired comparison of the two models' absolute errors, all horizons pooled
    diff = [a - b for (_, a), (_, b) in zip(ev["thermo"]["abs"], ev["ar"]["abs"])]
    se = st.pstdev(diff) / math.sqrt(len(diff))
    print(f"   thermostat minus pull-to-mean MAE {st.fmean(diff):+.3f} (se {se:.3f}, n {len(diff)}; "
          "pairs are not independent across horizons)")

    # out-of-sample decision check: the 26.24 preview (decided on 16.22/16.23) vs P(nerf)/P(buff) at 16.23 gap
    full = fit(rows)
    prev = {"nerf": ["Briar", "Darius", "Ekko", "Kai'Sa", "Leona", "Shaco"],
            "buff": ["Akshan", "Ivern", "Kennen", "Neeko", "Nocturne", "Rumble", "Ryze", "Vayne", "Ziggs"]}
    for kind, names in prev.items():
        a, b = full["lg"][kind]
        ps = {c: 1 / (1 + math.exp(-(a + b * r["gap"]))) for c, r in tl[23].items()}
        rank = sorted(ps, key=lambda c: -ps[c])
        hits = [NAME2CID[norm(x)] for x in names]
        pos = [rank.index(c) + 1 for c in hits if c in rank]
        exp = sum(ps.values())
        print(f"  26.24 preview {kind}: expected {exp:.1f}, got {len(names)}; their rank by P({kind}) of "
              f"{len(rank)}: {sorted(pos)} (median {st.median(pos)})")

    # Kha'Zix: fan chart from 16.23, step 1 (26.24) known: no change in the preview
    kg = tl[23][KHA]["gap"]
    paths = simulate(full, kg, 5, random.Random(11), first="none", sims=20000)
    fan = []
    for h in range(5):
        ps = paths[h]
        fan.append({"patch": f"16.{24 + h}", "p10": round(q(ps, .1), 2), "p25": round(q(ps, .25), 2),
                    "p50": round(q(ps, .5), 2), "p75": round(q(ps, .75), 2), "p90": round(q(ps, .9), 2),
                    "pAbove0": round(sum(p > 0 for p in ps) / len(ps), 2)})
    print(f"  Kha'Zix gap 16.23 {kg:+.2f} (WR {tl[23][KHA]['wr']}); full-fit rho {full['beta'][0]:.3f}")
    for f in fan:
        print("   ", f)
    pn = [1 / (1 + math.exp(-(full["lg"][k][0] + full["lg"][k][1] * kg))) for k in ("nerf", "buff")]
    print(f"   P(nerf) {pn[0]:.1%}, P(buff) {pn[1]:.1%} per patch at his current gap")
    kha_hist = [(n, round(tl[n][KHA]["gap"], 2), dec.get(n, {}).get(KHA, "none")) for n in PATCHES]
    print("   his history", kha_hist)
    json.dump({"table": table, "fits": {f"{k}_{lag}": v for (k, lag), v in fits.items()}, "beta": beta, "sd": sd,
               "holdout": hold, "fan": fan, "kha": kha_hist},
              open(os.path.join(D, "h12.json"), "w"), indent=1)


# ---------- H14: hype vs reality ----------

def h14():
    tl, dec = tier_lists(), decisions()
    rows = []
    for n in PATCHES[2:]:
        for c, r in tl[n].items():
            p1, p2 = tl[n - 1].get(c), tl[n - 2].get(c)
            if not p1 or not p2 or min(r["games"], p1["games"], p2["games"]) < 5000:
                continue
            nxt = tl.get(n + 1, {}).get(c)
            rows.append({
                "n": n, "cid": c, "d": dec.get(n, {}).get(c, "none"), "d1": dec.get(n - 1, {}).get(c, "none"),
                "dpr": math.log(r["pr"] / p1["pr"]), "dbr": math.log((r["br"] + 0.5) / (p1["br"] + 0.5)),
                "gap": r["gap"], "g1": p1["gap"], "g2": p2["gap"], "dg": r["gap"] - p1["gap"],
                "dg1": p1["gap"] - p2["gap"], "dg_next": (nxt["gap"] - r["gap"]) if nxt else None,
                "dpr1": math.log(p1["pr"] / p2["pr"]), "dbr1": math.log((p1["br"] + 0.5) / (p2["br"] + 0.5))})
    print(f"H14 rows: {len(rows)} champion-patches (16.15-16.23, >= 5k games in t, t-1, t-2)")

    def boot(stat, data, B=1000, seed=3):
        by = collections.defaultdict(list)
        for r in data:
            by[r["cid"]].append(r)
        keys = list(by)
        rng = random.Random(seed)
        vals = []
        for _ in range(B):
            s = [r for k in (rng.choice(keys) for _ in keys) for r in by[k]]
            vals.append(stat(s))
        return round(q(vals, .025), 3), round(q(vals, .975), 3)

    def report(label, ys, xs_name, data):
        def stat(s):
            return corr([r[ys] for r in s], [r[xs_name] for r in s])
        v = stat(data)
        print(f"  corr({label}): {v:+.3f} 95% {boot(stat, data)} n {len(data)}")
        return v

    un = [r for r in rows if r["d"] == "none"]
    print(" pick rate (log change t-1 -> t) vs win-rate gap")
    out = {}
    for y in ("dpr", "dbr"):
        nm = "pick" if y == "dpr" else "ban"
        out[nm] = {}
        for x in ("g1", "dg1", "gap", "dg"):
            out[nm][x] = report(f"{nm} change, {x} [all]", y, x, rows)
        for x in ("g1", "dg1"):
            out[nm][x + "_unchanged"] = report(f"{nm} change, {x} [unchanged at t]", y, x, un)
    for y in ("dpr", "dbr"):
        for x in ("dg1", "dg"):
            b, _ = ols([[1, r[x]] for r in un], [r[y] for r in un])
            print(f"  unchanged at t: {y} per +1 pt {x}: x{math.exp(b[1]):.3f}")
        out["pick" if y == "dpr" else "ban"]["dg_unchanged"] = report(f"{y}, dg [unchanged at t]", y, "dg", un)
    # cross-correlation over lags: corr(dpr_t, dgap_{t+k}) for k = -1, 0, +1
    nx = [r for r in rows if r["dg_next"] is not None]
    for y in ("dpr", "dbr"):
        print(f"  {y} cross-corr with WR change at t-1 / t / t+1:",
              [round(corr([r[y] for r in nx], [r[k] for r in nx]), 3) for k in ("dg1", "dg", "dg_next")])

    # regression: log pick change on lagged gap + this patch's notes (unchanged = reference)
    for y, nm in (("dpr", "pick"), ("dbr", "ban")):
        own = y + "1"
        X = [[1, r["g1"], int(r["d"] == "buff"), int(r["d"] == "nerf"), int(r["d"] == "change"), r[own]]
             for r in rows]
        beta, sd = ols(X, [r[y] for r in rows])

        def stat(s, y=y, own=own):
            return ols([[1, r["g1"], int(r["d"] == "buff"), int(r["d"] == "nerf"), int(r["d"] == "change"),
                         r[own]] for r in s], [r[y] for r in s])[0]
        bs = []
        by = collections.defaultdict(list)
        for r in rows:
            by[r["cid"]].append(r)
        keys = list(by)
        rng = random.Random(5)
        for _ in range(400):
            bs.append(stat([r for k in (rng.choice(keys) for _ in keys) for r in by[k]]))
        ci = [(round(q([b[i] for b in bs], .025), 3), round(q([b[i] for b in bs], .975), 3)) for i in range(6)]
        names = ["const", "gap t-1 (per pt)", "buff at t", "nerf at t", "other change at t", "own change t-1"]
        print(f"  {nm} log-change regression (n {len(rows)}, sd {sd:.3f}):")
        for nme, b, c in zip(names, beta, ci):
            print(f"    {nme:20s} {b:+.3f} 95% {c}  (x{math.exp(b):.2f})")
        out[nm]["reg"] = {nme: [round(b, 3), c] for nme, b, c in zip(names, beta, ci)}
    # Kha'Zix own series
    kh = [(n, tl[n][KHA]["pr"], tl[n][KHA]["br"], round(tl[n][KHA]["gap"], 2), dec.get(n, {}).get(KHA, "-"))
          for n in PATCHES]
    print("  Kha'Zix (patch, pick, ban, gap, notes):", kh)
    out["kha"] = kh
    json.dump(out, open(os.path.join(D, "h14.json"), "w"), indent=1)


# ---------- H13: are players a patch behind the best build? ----------

KEYSTONES = {8112, 8128, 9923, 8351, 8360, 8369, 8005, 8008, 8021, 8010, 8437, 8439, 8465, 8214, 8229, 8230, 8992}
PETS = {1101, 1102, 1103}
REACTIVE = {6695, 3033, 3123, 6609, 3156}  # insights.REACTIVE: bought into specific enemies


def se_pts(wr, games):
    return 100 * math.sqrt(max(wr, 1) / 100 * (1 - min(wr, 99) / 100) / max(games, 1))


def slot_choices(b):
    """{slot: [(id, wr, share %, games, minute or None)]} of one build page."""
    out = {}
    for s in ("item1", "item2", "item3", "boots"):
        out[s] = [(i[0], i[1], i[2], i[3], i[4]) for i in b.get(s) or [] if i[0] not in REACTIVE and i[0] != 9999]
    if "boots" in out:  # "no boots" (1001) and tier-1 boots are not a choice anyone plans
        out["boots"] = [i for i in out["boots"] if i[0] not in (1001, 2422)]
    out["keystone"] = [(int(k), v[0][1], v[0][0], v[0][2], None) for k, v in (b.get("runes") or {}).get("stats", {}).items()
                       if k.isdigit() and int(k) in KEYSTONES and v]
    out["pet"] = [(i[0], i[1], i[2], i[3], None) for i in b.get("startItem") or [] if i[0] in PETS]
    return out


def compare(choices, slope, min_share=2.0, min_games=1000):
    """Most popular choice vs the best one (WR adjusted to the popular one's finish minute by `slope` pts/min).
    clear = the gap beats 2 x the combined sampling error."""
    ok = [c for c in choices if c[2] >= min_share and c[3] >= min_games]
    if len(ok) < 2:
        return None
    pop = max(ok, key=lambda c: c[2])
    def adj(c):
        return c[1] - (slope * (c[4] - pop[4]) if c[4] is not None and pop[4] is not None else 0)
    best = max(ok, key=adj)
    gap = adj(best) - pop[1]
    ci = 2 * math.sqrt(se_pts(best[1], best[3]) ** 2 + se_pts(pop[1], pop[3]) ** 2)
    return {"pop": pop[0], "popShare": pop[2], "popWr": pop[1], "best": best[0], "bestShare": best[2],
            "bestWr": best[1], "bestAdj": round(adj(best), 2), "gap": round(gap, 2), "ci": round(ci, 2),
            "clear": best[0] != pop[0] and gap > ci}


def h13():
    items = {int(k): v["name"] for k, v in load("items.json")["data"].items()}
    runes = {r["id"]: r["name"] for t in load("runes.json") for sl in t["slots"] for r in sl["runes"]}
    names = {**items, **runes}
    builds = {}
    for f in glob.glob(os.path.join(D, "h4", "build_*_16_*.json")):
        c, n = re.search(r"build_(\d+)_16_(\d+)", f).groups()
        b = json.load(open(f))
        if b and "header" in b and b["header"]["patch"] == f"16.{n}":
            builds[(c, int(n))] = b
    print(f"H13 build pages: {len(builds)} ({len({c for c, _ in builds})} junglers x patches)")
    # per champion-patch slope of WR on finish minute (insights.item_timing's line, all finished items)
    res = {}
    for (c, n), b in builds.items():
        pts = [i for i in b.get("popularItem") or [] if i[3] >= 2000 and i[4]]
        try:
            mg = st.fmean(i[3] for i in pts)
            w = [i[3] / mg for i in pts]
            mx = sum(wi * i[4] for wi, i in zip(w, pts)) / sum(w)
            my = sum(wi * i[1] for wi, i in zip(w, pts)) / sum(w)
            slope = sum(wi * (i[4] - mx) * (i[1] - my) for wi, i in zip(w, pts)) / sum(
                wi * (i[4] - mx) ** 2 for wi, i in zip(w, pts))
        except (ZeroDivisionError, st.StatisticsError):
            slope = 0.46
        for slot, ch in slot_choices(b).items():
            r = compare(ch, slope)
            if r:
                res[(c, n, slot)] = r
    slots = ["item1", "item2", "item3", "boots", "keystone", "pet"]
    print(" slot: champion-patches, best != popular, clear (beyond 2 x sampling error), median gap of the clear ones")
    summary = {}
    for s in slots:
        rs = [r for (c, n, sl), r in res.items() if sl == s]
        cl = [r for r in rs if r["clear"]]
        summary[s] = {"n": len(rs), "diff": sum(r["best"] != r["pop"] for r in rs), "clear": len(cl)}
        print(f"  {s:8s} n {len(rs)}, best != popular {sum(r['best'] != r['pop'] for r in rs)}, clear {len(cl)}"
              + (f", median gap {st.median(r['gap'] for r in cl):.2f}" if cl else ""))
    # persistence: a clear "underplayed" (champion, slot, best item) that stays clear the next patch(es)
    collections.Counter()
    streaks = []
    for (c, n, s), r in sorted(res.items()):
        if not r["clear"] or (c, n - 1, s) in res and res[(c, n - 1, s)]["clear"] and res[(c, n - 1, s)]["best"] == r["best"]:
            continue
        k, m = 1, n + 1
        while (c, m, s) in res and res[(c, m, s)]["clear"] and res[(c, m, s)]["best"] == r["best"]:
            k, m = k + 1, m + 1
        streaks.append({"cid": c, "champ": CID2NAME.get(c, c), "slot": s, "from": n, "len": k,
                        "item": names.get(r["best"], r["best"]), "pop": names.get(r["pop"], r["pop"]),
                        "open": m > 23})
    ln = collections.Counter(x["len"] for x in streaks)
    print("  clear-gap streak lengths (patches):", dict(sorted(ln.items())))
    # chance level: with ~k choices per slot the max of noisy WRs beats the popular one by chance; simulate by
    # shuffling nothing, just count how often a 1-patch clear gap fails to repeat
    print("  current (16.23) clear gaps lasting >= 2 patches:")
    now = [x for x in streaks if x["open"] and x["len"] >= 2]
    for x in sorted(now, key=lambda x: -x["len"]):
        r = res[(x["cid"], 23, x["slot"])]
        print(f"   {x['champ']:10s} {x['slot']:8s} {x['item']} {r['bestWr']} ({r['bestShare']}%) vs popular "
              f"{x['pop']} {r['popWr']} ({r['popShare']}%): +{r['gap']} (2se {r['ci']}), clear {x['len']} patches")
    print("  Kha'Zix per patch:")
    for s in slots:
        line = []
        for n in range(13, 24):
            r = res.get((KHA, n, s))
            if r:
                line.append(f"16.{n} {names.get(r['pop'], r['pop'])}{' < ' + str(names.get(r['best'])) + ' +' + str(r['gap']) if r['clear'] else ''}")
        print(f"   {s}: " + "; ".join(line))

    # catch-up after item changes: share of a changed item among a jungler's finished items at t-1, t, t+1, t+2
    by_name = {norm(v): k for k, v in items.items()}
    dec = {}
    for n in range(14, 24):
        notes = load(f"notes_26_{n}.json")
        for e in (notes or {}).get("items", []):
            # riftpatchnotes entries can lack an icon id ("Bastion Breaker" 26.21): resolve by name via ddragon
            iid = int(e["id"]) if e.get("id") else by_name.get(norm(e["name"]))
            if iid:
                dec.setdefault(n, {})[iid] = e["type"]
            else:
                print(f"   item not resolved: {e['name']} 26.{n}")
    ev = []
    for (c, n), b in builds.items():
        for iid, kind in dec.get(n, {}).items():
            def share(m):
                bb = builds.get((c, m))
                if not bb:
                    return None
                return next((i[2] for i in bb.get("popularItem") or [] if i[0] == iid), 0.0)
            def wr(m):
                bb = builds.get((c, m))
                return next((i[1] for i in (bb or {}).get("popularItem") or [] if i[0] == iid and i[3] >= 1000), None)
            s0, s1, s2, s3 = share(n - 1), share(n), share(n + 1), share(n + 2)
            if s0 is None or s1 is None or s0 < 3:
                continue
            if iid in dec.get(n + 1, {}) or iid in dec.get(n + 2, {}):
                continue  # changed again within two patches: the later move is that change, not lag
            ev.append({"cid": c, "item": items.get(iid, iid), "kind": kind, "n": n, "s": [s0, s1, s2, s3],
                       "wr": [wr(n - 1), wr(n)]})
    print(f"  item-change events (jungler builds it in >= 3% of games the patch before): {len(ev)}")
    for kind in ("buff", "nerf", "change"):
        e = [x for x in ev if x["kind"] == kind]
        if not e:
            continue
        d1 = [x["s"][1] - x["s"][0] for x in e]
        d2 = [x["s"][2] - x["s"][1] for x in e if x["s"][2] is not None]
        d3 = [x["s"][3] - x["s"][2] for x in e if x["s"][3] is not None and x["s"][2] is not None]
        full = [x for x in e if None not in x["s"]]
        if full:
            t = [x["s"][1] - x["s"][0] for x in full]
            tot = [x["s"][3] - x["s"][0] for x in full]
            print(f"   {kind} (with t+2 data): {len(full)} events, {len({x['item'] for x in full})} items "
                  f"{sorted({x['item'] for x in full})}; t {st.fmean(t):+.2f}, t+1 "
                  f"{st.fmean(x['s'][2] - x['s'][1] for x in full):+.2f}, t+2 {st.fmean(x['s'][3] - x['s'][2] for x in full):+.2f}; "
                  f"share of the 3-patch move in patch t {100 * sum(t) / sum(tot):.0f}%")
            per_item = collections.defaultdict(list)
            for x in full:
                per_item[x["item"]].append((x["s"][1] - x["s"][0]) / (x["s"][3] - x["s"][0]) if x["s"][3] != x["s"][0] else None)
        print(f"   {kind}: n {len(e)}; share change in pts: patch of change {st.fmean(d1):+.2f} (median "
              f"{st.median(d1):+.2f}), next patch {st.fmean(d2) if d2 else float('nan'):+.2f} (n {len(d2)}), "
              f"patch after {st.fmean(d3) if d3 else float('nan'):+.2f} (n {len(d3)})")
    # does the next patch's share move follow this patch's WR move (players reading stats) beyond the notes?
    pair = [(x["wr"][1] - x["wr"][0], x["s"][2] - x["s"][1]) for x in ev if None not in x["wr"] and x["s"][2] is not None]
    if len(pair) > 5:
        print(f"   corr(WR change at the patch of change, share change one patch later): "
              f"{corr([a for a, _ in pair], [b for _, b in pair]):+.2f} n {len(pair)}")
    json.dump({"summary": summary, "streaks": streaks, "events": ev,
               "kha": {f"{s}_{n}": res.get((KHA, n, s)) for s in slots for n in range(13, 24)}},
              open(os.path.join(D, "h13.json"), "w"), indent=1)


# ---------- H11: do the mains feel it right? ----------

# Rule v2 (v1 = bare keywords had 0/10 precision on "strong": items, evolves, enemies, traits). A state statement
# needs Kha'Zix as the subject, a linking verb, then a state word within three words, in a sentence that is not a
# question, has no negation and names no other champion. Fixed phrases ("gutted him", "nerfed into the ground")
# count too. Event words (nerf/buff/preview) are counted apart, so "follows the patch notes" is not built in.
SUBJ = r"(?:kha'?\s?zix|khazix|kha|k6|he|our (?:boy|bug|champ)|the champ(?:ion)?)"
VERB = r"(?:is|'s|’s|feels?|felt|seems?|was|has been|got|became|looks?)"
WEAK_W = r"(?:weak|weaker|garbage|trash|useless|unplayable|dead|gutted|bad|terrible|awful|underpowered|worthless|shit|dogshit|mid|f tier|d tier)"
STRONG_W = r"(?:strong|stronger|broken|op|overpowered|busted|insane|nuts|disgusting|meta|s\+? tier|a tier|really good|so good|great)"
TRAIT = r"(?:\s+(?:at|against|vs\.?|into|in the|early|late|mid ?game|when|if|with|for))"


def state_rx(words):
    return re.compile(SUBJ + r"\s+(?:\w+\s+){0,2}?" + VERB + r"\s+(?:\w+\s+){0,3}?" + words + r"\b(?!" + TRAIT + ")", re.I)


WEAK_RX = re.compile(state_rx(WEAK_W).pattern + r"|gutted (?:him|kha\w*)|nerfed (?:him |kha\w* )?(?:in)?to the ground"
                     r"|kha\w* (?:is )?(?:so |really )?(?:weak|useless|dead|trash) (?:rn|right now|now|this patch|atm)", re.I)
STRONG_RX = re.compile(state_rx(STRONG_W).pattern + r"|kha\w* (?:is )?(?:so |really )?(?:op|broken|busted|strong) "
                       r"(?:rn|right now|now|this patch|atm)", re.I)
NEG = re.compile(r"\b(?:not|n't|never|no longer|isnt|wasnt|aint)\b|n't", re.I)
EVENT_RX = re.compile(r"\b(nerf\w*|buff\w*|preview|patch notes?)\b", re.I)
URL_RX = re.compile(r"https?://\S+|\S+\.(?:com|it|gg|net|org)/\S*", re.I)
CAMP_RX = re.compile(r"\b(?:red|blue|first|second|1st|2nd|enemy|my|your|his|her|their|both|raptor|own|other|"
                     r"the|a|off|full|third|3rd)\s+buffs?\b|\bbuffs?\s+(?:camp|timer|spawn|side|clear|start|"
                     r"invade|to|and)\b", re.I)


def event(text):
    """The matched nerf/buff/preview word, URLs and jungle-camp "buff" phrases removed first."""
    t = CAMP_RX.sub(" ", URL_RX.sub(" ", text))
    m = EVENT_RX.search(t)
    if not m:
        return None
    a = max(0, m.start() - 80)
    return t[a:m.end() + 80]
MIN_POLAR = 8
KHA_CHANGES = {"14.19": "change", "14.23": "nerf", "15.6": "buff", "15.24": "nerf", "16.5": "nerf", "16.19": "buff"}


def polar(text, others):
    """(weak?, strong?, event?) for one post or comment; sentence-level."""
    w = s = False
    hit = None
    for sent in re.split(r"(?<=[.!?\n])\s+", text):
        low = sent.lower().strip()
        if not low or low.endswith("?") or NEG.search(low) or any(o.search(low) for o in others):
            continue
        mw, ms = WEAK_RX.search(low), STRONG_RX.search(low)
        if (mw or ms) and hit is None:
            hit = sent.strip()[:200]
        w |= bool(mw)
        s |= bool(ms)
    return w, s, event(text), hit


def h11():
    h4 = os.path.join(D, "h4")
    # riftpatchnotes names 2025's first patches 25.S1.N (game version 15.S1.N); Lolalytics calls them 15.N
    dates = {re.sub(r"^15\.S1\.", "15.", k): dt.date.fromisoformat(str(v)[:10])
             for k, v in load("h4/patch_dates.json").items()}
    order = sorted(dates, key=lambda k: dates[k])
    def window(ts):
        day = dt.datetime.fromtimestamp(ts, dt.timezone.utc).date()
        cur = None
        for p in order:
            if dates[p] <= day:
                cur = p
        if cur is None:
            return None, None, None
        i = order.index(cur)
        nxt = dates[order[i + 1]] if i + 1 < len(order) else dates[cur] + dt.timedelta(days=14)
        return cur, (day - dates[cur]).days, (nxt - day).days
    docs = {}
    for f in glob.glob(os.path.join(h4, "posts_*.json")):
        for r in json.load(open(f)) or []:
            docs["p" + r["id"]] = {"t": r["created_utc"], "text": (r.get("title") or "") + "\n" + (r.get("selftext") or ""),
                                   "kind": "post"}
    for f in glob.glob(os.path.join(h4, "comments_*.json")):
        for r in json.load(open(f)) or []:
            if r.get("body") in ("[deleted]", "[removed]"):
                continue
            docs["c" + r["id"]] = {"t": r["created_utc"], "text": r.get("body") or "", "kind": "comment"}
    others = [re.compile(r"\b" + re.escape(v["name"].lower()) + r"\b") for v in CHAMPS.values() if v["key"] != KHA]
    others += [re.compile(r"\b(?:rengar|naafiri|lee|j4|jarvan|yi|eve|noc|shaco|kayn|viego|graves|nidalee|elise|"
                          r"bel'?veth|briar|hecarim|kindred|talon|qiyana|ww|xin|voli|udyr|zac|sej|amumu|rammus)\b")]
    per = collections.defaultdict(lambda: {"docs": 0, "w": 0, "s": 0, "e": 0, "pre": [0, 0, 0], "post": [0, 0, 0]})
    hits = {"w": [], "s": []}
    ev_hits = []
    for k, d in docs.items():
        p, day, left = window(d["t"])
        if not p:
            continue
        w, s, ev_hit, hit = polar(d["text"], others)
        e = bool(ev_hit)
        if ev_hit:
            ev_hits.append((k, p, ev_hit.replace("\n", " ")))
        a = per[p]
        a["docs"] += 1
        a["w"] += w
        a["s"] += s
        a["e"] += e
        half = "post" if left <= 7 else "pre"  # the next patch's preview lands ~7 days before it goes live
        a[half][0] += 1
        a[half][1] += w
        a[half][2] += s
        if w != s:
            hits["w" if w else "s"].append((k, p, hit.replace("\n", " ")))
    print(f"H11 documents: {len(docs)} ({sum(d['kind'] == 'post' for d in docs.values())} posts), "
          f"weak-only {len(hits['w'])}, strong-only {len(hits['s'])}")
    rng = random.Random(42)
    sample = rng.sample(hits["w"], 10) + rng.sample(hits["s"], 10)
    print(" 20 random hits for hand-checking (10 weak, 10 strong):")
    for i, (k, p, t) in enumerate(sample):
        print(f"  [{i + 1}] {'WEAK' if i < 10 else 'STRONG'} {p} {k}: {t}")
    print(" 10 random event-word hits (URLs and jungle-camp buffs removed):")
    for i, (k, p, t) in enumerate(rng.sample(ev_hits, 10)):
        print(f"  [E{i + 1}] {p} {k}: {t}")

    # WR reference: Lolalytics tier lists 16.13+ and archived Lolalytics pages (patch from the page's own sentence)
    gap, src = {}, {}
    for n in PATCHES:
        t = load(f"tl_all_16_{n}.json")
        r = t["rows"][KHA]
        gap[f"16.{n}"] = r["wr"] - t["avg"]
        src[f"16.{n}"] = ("lolalytics", r["games"])
    for f in glob.glob(os.path.join(h4, "wb_*.json")):
        w = json.load(open(f))
        cands = []
        if w.get("wr") and w.get("avg") and w.get("patch") and "Emerald" in (w.get("elo") or ""):
            cands.append((w["patch"], w["wr"] - w["avg"], w.get("games") or 0))
        tl = w.get("tl") or {}
        if tl.get("row") and tl.get("avg") and tl.get("patch"):
            cands.append((tl["patch"], tl["row"]["wr"] - tl["avg"], tl["row"].get("games") or 0))
        for p, g, n in cands:
            if p not in src or (src[p][0] == "wayback" and n > src[p][1]):
                gap[p], src[p] = g, ("wayback", n)
    print(" his WR minus the average champion per patch (source, games):")
    for p in sorted(gap, key=lambda p: tuple(int(x) for x in p.split("."))):
        print(f"  {p}: {gap[p]:+.2f} {src[p]}")

    rows = []
    for p in sorted(per, key=lambda p: dates[p]):
        a = per[p]
        pol = a["w"] + a["s"]
        mood = (a["s"] - a["w"]) / pol if pol else None
        rows.append({"patch": p, "docs": a["docs"], "weak": a["w"], "strong": a["s"], "event": a["e"],
                     "mood": mood, "ci": wilson(a["s"], pol), "gap": gap.get(p), "change": KHA_CHANGES.get(p),
                     "pre": a["pre"], "post": a["post"]})
    print(" patch: docs, weak, strong, mood (strong-weak)/(polar), strong share 95% CI, event-word share, gap, Kha change")
    for r in rows:
        print(f"  {r['patch']:6s} docs {r['docs']:4d} weak {r['weak']:3d} strong {r['strong']:3d} "
              f"mood {r['mood'] if r['mood'] is None else round(r['mood'], 2)} {r['ci']} "
              f"events {r['event'] / max(r['docs'], 1):.0%} gap {r['gap'] if r['gap'] is None else round(r['gap'], 2)} "
              f"{r['change'] or ''}")
    ok = [r for r in rows if r["weak"] + r["strong"] >= MIN_POLAR]
    both = [r for r in ok if r["gap"] is not None]
    print(f" patches with >= {MIN_POLAR} polar docs: {len(ok)}; with a WR reading too: {len(both)}")
    if len(both) >= 4:
        print(f"  corr(mood, gap same patch) {corr([r['mood'] for r in both], [r['gap'] for r in both]):+.2f} n {len(both)}")
    idx = {r["patch"]: r for r in rows}
    def prevp(p):
        i = order.index(p)
        return order[i - 1] if i else None
    def nextp(p):
        i = order.index(p)
        return order[i + 1] if i + 1 < len(order) else None
    for lbl, f in (("gap of the patch before", prevp), ("gap of the next patch", nextp)):
        pr = [(r["mood"], gap[f(r["patch"])]) for r in ok if f(r["patch"]) in gap]
        if len(pr) >= 4:
            print(f"  corr(mood, {lbl}) {corr([a for a, _ in pr], [b for _, b in pr]):+.2f} n {len(pr)}")
    # mood change vs WR change, consecutive patches
    pr = [(r["mood"] - idx[prevp(r["patch"])]["mood"], r["gap"] - gap[prevp(r["patch"])]) for r in ok
          if prevp(r["patch"]) in idx and idx[prevp(r["patch"])]["mood"] is not None and r["gap"] is not None
          and prevp(r["patch"]) in gap and idx[prevp(r["patch"])]["weak"] + idx[prevp(r["patch"])]["strong"] >= MIN_POLAR]
    if len(pr) >= 4:
        print(f"  corr(mood change, WR change) {corr([a for a, _ in pr], [b for _, b in pr]):+.2f} n {len(pr)}")
    # around his own changes: the half-window after the preview (announced) vs before it, and the patch itself
    print(" around his own changes: mood before the preview / after the preview (announced, not live) / once live")
    for p, kind in KHA_CHANGES.items():
        b = idx.get(prevp(p))
        a = idx.get(p)
        def m(x):
            return round((x[2] - x[1]) / (x[1] + x[2]), 2) if x and x[1] + x[2] else None
        print(f"  {p} {kind}: pre-preview {m(b['pre']) if b else None} ({b['pre'] if b else ''}), "
              f"announced {m(b['post']) if b else None} ({b['post'] if b else ''}), live {m(a['pre']) if a else None} "
              f"({a['pre'] if a else ''}); gap before {gap.get(prevp(p))}, after {gap.get(p)}")
    allw = sum(r["weak"] for r in rows)
    alls = sum(r["strong"] for r in rows)
    print(f" overall mood {(alls - allw) / (alls + allw):+.2f} (weak {allw}, strong {alls}); "
          f"mean gap over read patches {st.fmean(gap.values()):+.2f}")
    json.dump({"rows": rows, "gap": gap, "sample": sample}, open(os.path.join(D, "h11.json"), "w"), indent=1)


if __name__ == "__main__":
    {"h11": h11, "h12": h12, "h13": h13, "h14": h14}[sys.argv[2]]()
