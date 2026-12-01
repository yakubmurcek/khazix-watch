"""Deep pass on H11-H14 (findings: docs/methods.md). Standard library only.

    python3 h4d_analyze.py DATA_DIR DEEP_DIR h11|h12|h13|h14

DATA_DIR = the h4 data folder (tier lists, notes, champions.json, items.json, h4/ cache); DEEP_DIR = h4/deep
(llm/ labels from h4d_classify.py, h4d/ pages from h4d_fetch.py). Reuses the helpers of h4_analyze.py.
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

sys.argv, ARGS = sys.argv[:2], sys.argv  # h4_analyze reads DATA_DIR from argv[1]
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import h4_analyze as A  # noqa: E402

D, DEEP, CMD = ARGS[1], ARGS[2], ARGS[3]
KHA = A.KHA


def boot_ci(stat, groups, B=1000, seed=3):
    """95% bootstrap CI of stat(list of rows), resampling whole groups ({key: [rows]})."""
    keys = list(groups)
    rng = random.Random(seed)
    vals = []
    for _ in range(B):
        s = [r for k in (rng.choice(keys) for _ in keys) for r in groups[k]]
        try:
            vals.append(stat(s))
        except (ZeroDivisionError, ValueError, IndexError):
            pass
    return round(A.q(vals, .025), 3), round(A.q(vals, .975), 3)


def wls(X, y, w):
    """Weighted least squares; returns coefficients."""
    k = len(X[0])
    xtx = [[sum(wi * r[i] * r[j] for r, wi in zip(X, w)) for j in range(k)] for i in range(k)]
    xty = [sum(wi * r[i] * v for r, v, wi in zip(X, y, w)) for i in range(k)]
    m = [row[:] + [xty[i]] for i, row in enumerate(xtx)]
    for i in range(k):
        piv = max(range(i, k), key=lambda r: abs(m[r][i]))
        m[i], m[piv] = m[piv], m[i]
        for r in range(k):
            if r != i:
                f = m[r][i] / m[i][i]
                m[r] = [a - f * b for a, b in zip(m[r], m[i])]
    return [m[i][k] / m[i][i] for i in range(k)]


# ---------- H14: does the size of the real change drive the size of the pick jump? ----------

def h14():
    tl, dec = A.tier_lists(), A.decisions()
    rows = []
    for n in A.PATCHES[1:]:
        for c, r in tl[n].items():
            p1 = tl[n - 1].get(c)
            if not p1 or min(r["games"], p1["games"]) < 5000:
                continue
            nx = tl.get(n + 1, {}).get(c)
            rows.append({"n": n, "cid": c, "d": dec.get(n, {}).get(c, "none"),
                         "dpr": math.log(r["pr"] / p1["pr"]), "dg": r["gap"] - p1["gap"], "g1": p1["gap"],
                         "dpr_next": math.log(nx["pr"] / r["pr"]) if nx else None,
                         "dg_next": nx["gap"] - r["gap"] if nx else None})
    out = {}
    for kind in ("buff", "nerf"):
        e = [r for r in rows if r["d"] == kind]
        g = collections.defaultdict(list)
        for r in e:
            g[r["cid"]].append(r)
        c = A.corr([r["dpr"] for r in e], [r["dg"] for r in e])
        ci = boot_ci(lambda s: A.corr([r["dpr"] for r in s], [r["dg"] for r in s]), g)
        b = A.ols([[1, r["dg"]] for r in e], [r["dpr"] for r in e])[0]
        # overreaction: pick jump this patch vs pick change next patch (reversal) among changed champions
        nx = [r for r in e if r["dpr_next"] is not None]
        rev = A.corr([r["dpr"] for r in nx], [r["dpr_next"] for r in nx])
        rci = boot_ci(lambda s: A.corr([r["dpr"] for r in s], [r["dpr_next"] for r in s]),
                      {k: [r for r in v if r["dpr_next"] is not None] for k, v in g.items()})
        # is the pick jump bigger than the real change "deserves"? residual of the jump on the WR change
        print(f"H14 {kind}: n {len(e)}; corr(pick jump, real WR change same patch) {c:+.2f} {ci}; "
              f"pick x{math.exp(b[1]):.2f} per +1 pt real change, x{math.exp(b[0]):.2f} at zero real change; "
              f"corr(pick jump, next patch pick change) {rev:+.2f} {rci} n {len(nx)}")
        out[kind] = {"n": len(e), "corr": round(c, 3), "ci": ci, "perPt": round(math.exp(b[1]), 3),
                     "atZero": round(math.exp(b[0]), 3), "reversal": round(rev, 3), "revCi": rci}
        # share of changed champions whose real WR change went the "wrong" way
        wrong = sum((r["dg"] < 0) if kind == "buff" else (r["dg"] > 0) for r in e)
        out[kind]["wrongWay"] = (wrong, len(e))
        print(f"   real WR change against the label: {wrong}/{len(e)}; among those, mean pick change "
              f"x{math.exp(st.fmean(r['dpr'] for r in e if ((r['dg'] < 0) if kind == 'buff' else (r['dg'] > 0)))):.2f}")
    k = [r for r in rows if r["cid"] == KHA and r["d"] != "none"]
    print("   Kha'Zix changes:", [(r["n"], r["d"], round(math.exp(r["dpr"]), 2), round(r["dg"], 2)) for r in k])
    json.dump(out, open(os.path.join(DEEP, "h14d.json"), "w"), indent=1)


# ---------- H13: does an item's WR edge shrink as its share grows (dilution)? ----------

def page_line(items):
    """WR ~ minute line of one page's finished items (games-weighted), as in insights.item_timing."""
    pts = [i for i in items if i[3] >= 2000 and i[4]]
    w = [i[3] for i in pts]
    sw = sum(w)
    mx = sum(wi * i[4] for wi, i in zip(w, pts)) / sw
    my = sum(wi * i[1] for wi, i in zip(w, pts)) / sw
    sxx = sum(wi * (i[4] - mx) ** 2 for wi, i in zip(w, pts))
    slope = sum(wi * (i[4] - mx) * (i[1] - my) for wi, i in zip(w, pts)) / sxx
    return lambda m: my + slope * (m - mx)


def h13():
    items = {int(k): v["name"] for k, v in A.load("items.json")["data"].items()}
    by_name = {A.norm(v): k for k, v in items.items()}
    changed = collections.defaultdict(set)
    for n in range(13, 24):
        for e in (A.load(f"notes_26_{n}.json") or {}).get("items", []):
            iid = int(e["id"]) if e.get("id") else by_name.get(A.norm(e["name"]))
            if iid:
                changed[n].add(iid)
    pages = {}
    for f in glob.glob(os.path.join(D, "h4", "build_*_16_*.json")):
        c, n = re.search(r"build_(\d+)_16_(\d+)", f).groups()
        b = json.load(open(f))
        if b and b.get("header", {}).get("patch") == f"16.{n}":
            pages[(c, int(n))] = b
    edge = {}  # (cid, item, n) -> (adjusted edge, share, games)
    for (c, n), b in pages.items():
        line = page_line(b["popularItem"])
        for i in b["popularItem"]:
            if i[3] >= 1000 and i[4] and i[2] >= 1 and i[0] not in A.REACTIVE:
                edge[(c, i[0], n)] = (i[1] - line(i[4]), i[2], i[3])
    rows = []
    for (c, i, n), (e1, s1, g1) in edge.items():
        prev = edge.get((c, i, n - 1))
        if not prev:
            continue
        e0, s0, g0 = prev
        se2 = (A.se_pts(50, g1) ** 2 + A.se_pts(50, g0) ** 2)
        rows.append({"cid": c, "item": i, "n": n, "de": e1 - e0, "e0": e0, "dls": math.log(s1 / s0),
                     "w": 1 / se2, "chg": i in changed[n], "s0": s0, "s1": s1})
    out = {}
    for label, sub in (("unchanged items", [r for r in rows if not r["chg"]]),
                       ("changed items", [r for r in rows if r["chg"]])):
        X = [[1, r["dls"], r["e0"]] for r in sub]
        y = [r["de"] for r in sub]
        w = [r["w"] for r in sub]
        b = wls(X, y, w)
        g = collections.defaultdict(list)
        for r in sub:
            g[(r["cid"], r["item"])].append(r)
        ci = boot_ci(lambda s: wls([[1, r["dls"], r["e0"]] for r in s], [r["de"] for r in s], [r["w"] for r in s])[1], g)
        b0 = wls([[1, r["dls"]] for r in sub], y, w)
        print(f"H13 {label}: n {len(sub)} item-patches ({len(g)} champion-items); edge change per +100% share "
              f"(log x ln2): {b[1] * math.log(2):+.2f} pts, 95% {tuple(round(v * math.log(2), 2) for v in ci)}; "
              f"regression to the mean (edge_t-1 coef) {b[2]:+.2f}; without the e_t-1 control {b0[1] * math.log(2):+.2f}")
        out[label] = {"n": len(sub), "perDoubling": round(b[1] * math.log(2), 3),
                      "ci": [round(v * math.log(2), 3) for v in ci], "rtm": round(b[2], 3)}
    # big adoption moves only: share up >= 50% between patches
    big = [r for r in rows if not r["chg"] and r["dls"] >= math.log(1.5)]
    small = [r for r in rows if not r["chg"] and abs(r["dls"]) < math.log(1.1)]
    for lbl, s in (("share up >= 50%", big), ("share within +-10%", small)):
        m = sum(r["w"] * r["de"] for r in s) / sum(r["w"] for r in s)
        m0 = sum(r["w"] * r["e0"] for r in s) / sum(r["w"] for r in s)
        print(f"   {lbl}: n {len(s)}, mean edge before {m0:+.2f}, mean edge change {m:+.2f}")
    # Kha'Zix Bastionbreaker path
    print("   Kha'Zix Bastionbreaker (patch, edge vs the minute line, share among his finished items):",
          [(n, round(edge[(KHA, 2520, n)][0], 2), edge[(KHA, 2520, n)][1]) for n in range(13, 24) if (KHA, 2520, n) in edge])

    # pets: Mosstomper edge vs its share across junglers x patches, and Kha'Zix matchups / ranks
    pet = []
    for (c, n), b in pages.items():
        st_ = {i[0]: i for i in b.get("startItem") or []}
        if 1103 in st_ and st_[1103][3] >= 500:
            others = [st_[p] for p in (1101, 1102) if p in st_]
            ow = sum(o[1] * o[3] for o in others) / sum(o[3] for o in others)
            pet.append({"cid": c, "n": n, "edge": st_[1103][1] - ow, "share": st_[1103][2], "games": st_[1103][3]})
    g = collections.defaultdict(list)
    for r in pet:
        g[r["cid"]].append(r)
    cs = A.corr([math.log(r["share"]) for r in pet], [r["edge"] for r in pet])
    ci = boot_ci(lambda s: A.corr([math.log(r["share"]) for r in s], [r["edge"] for r in s]), g)
    print(f"H13 Mosstomper across junglers: n {len(pet)} champion-patches, mean edge vs other pets "
          f"{st.fmean(r['edge'] for r in pet):+.2f}; corr(log share, edge) {cs:+.2f} {ci}")
    per = sorted(((A.CID2NAME[c], round(st.fmean(r["edge"] for r in v), 2), round(st.fmean(r["share"] for r in v), 1))
                  for c, v in g.items()), key=lambda x: -x[1])
    print("   per jungler (mean edge, mean share %):", per)
    out["pet"] = {"n": len(pet), "corr": round(cs, 3), "ci": ci, "per": per}

    h4d = os.path.join(DEEP, "h4d")

    def pets(b):
        s = {i[0]: i for i in b.get("startItem") or []}
        if 1103 not in s:
            return None
        o = [s[p] for p in (1101, 1102) if p in s]
        return {"moss": s[1103], "ow": sum(x[1] * x[3] for x in o) / sum(x[3] for x in o), "og": sum(x[3] for x in o)}
    print("   Kha'Zix by rank (Mosstomper WR / share / games, other pets WR, edge):")
    rk = []
    for n in (23, 22):
        for t in ("iron", "bronze", "silver", "gold", "platinum", "emerald", "diamond", "master_plus", "1trick"):
            p = os.path.join(h4d, f"rank_{t}_16_{n}.json")
            if not os.path.exists(p):
                continue
            b = json.load(open(p))
            x = pets(b) if b and "startItem" in b else None
            if x:
                se = math.sqrt(A.se_pts(x["moss"][1], x["moss"][3]) ** 2 + A.se_pts(x["ow"], x["og"]) ** 2)
                rk.append((n, t, x["moss"][1], x["moss"][2], x["moss"][3], round(x["ow"], 2),
                           round(x["moss"][1] - x["ow"], 2), round(2 * se, 2)))
                print("    ", rk[-1])
    out["rank"] = rk
    # within-matchup: does the edge survive when the enemy jungler is fixed?
    mm = []
    for n in (23, 22):
        for p in glob.glob(os.path.join(h4d, f"vs_*_16_{n}.json")):
            c = re.search(r"vs_(\d+)_", p).group(1)
            b = json.load(open(p))
            x = pets(b) if b and "startItem" in b else None
            if x and x["moss"][3] >= 30:
                mm.append({"n": n, "enemy": A.CID2NAME.get(c, c), "wr": x["moss"][1], "share": x["moss"][2],
                           "games": x["moss"][3], "ow": x["ow"], "og": x["og"], "edge": x["moss"][1] - x["ow"]})
    if mm:
        wsum = sum(1 / (A.se_pts(r["wr"], r["games"]) ** 2 + A.se_pts(r["ow"], r["og"]) ** 2) for r in mm)
        pooled = sum(r["edge"] / (A.se_pts(r["wr"], r["games"]) ** 2 + A.se_pts(r["ow"], r["og"]) ** 2) for r in mm) / wsum
        print(f"   within-matchup pooled Mosstomper edge: {pooled:+.2f} (+-{2 / math.sqrt(wsum):.2f}), "
              f"{len(mm)} matchup-patches; share range {min(r['share'] for r in mm):.1f}-{max(r['share'] for r in mm):.1f}%")
        sh = sorted(mm, key=lambda r: -r["share"])
        print("   highest Mosstomper share by enemy:", [(r["enemy"], r["n"], r["share"], round(r["edge"], 1)) for r in sh[:6]])
        print("   lowest:", [(r["enemy"], r["n"], r["share"], round(r["edge"], 1)) for r in sh[-5:]])
        cs2 = A.corr([r["share"] for r in mm], [r["edge"] for r in mm])
        print(f"   corr(Mosstomper share vs that enemy, its edge) {cs2:+.2f} n {len(mm)}")
        out["matchups"] = {"pooled": round(pooled, 2), "pm": round(2 / math.sqrt(wsum), 2), "n": len(mm), "rows": mm}
    json.dump(out, open(os.path.join(DEEP, "h13d.json"), "w"), indent=1)


# ---------- H12: Riot's decision with the 2020 framework lines, pick and ban ----------

def logit_fit(X, y, ridge=1.0, iters=30):
    """Multivariate logistic regression (Newton, L2 ridge on all but the intercept). X rows start with 1."""
    k = len(X[0])
    b = [0.0] * k
    for _ in range(iters):
        g = [0.0] * k
        H = [[0.0] * k for _ in range(k)]
        for x, t in zip(X, y):
            z = sum(bi * xi for bi, xi in zip(b, x))
            p = 1 / (1 + math.exp(-max(min(z, 30), -30)))
            for i in range(k):
                g[i] += (t - p) * x[i]
                for j in range(k):
                    H[i][j] += p * (1 - p) * x[i] * x[j]
        for i in range(1, k):
            g[i] -= ridge * b[i]
            H[i][i] += ridge
        m = [H[i][:] + [g[i]] for i in range(k)]
        for i in range(k):
            piv = max(range(i, k), key=lambda r: abs(m[r][i]))
            m[i], m[piv] = m[piv], m[i]
            for r in range(k):
                if r != i:
                    f = m[r][i] / m[i][i]
                    m[r] = [a - f * c for a, c in zip(m[r], m[i])]
        b = [bi + m[i][k] / m[i][i] for i, bi in enumerate(b)]
    return b


def prob(b, x):
    z = sum(bi * xi for bi, xi in zip(b, x))
    return 1 / (1 + math.exp(-max(min(z, 30), -30)))


def auc(scores, labels):
    pos = [s for s, l in zip(scores, labels) if l]
    neg = [s for s, l in zip(scores, labels) if not l]
    if not pos or not neg:
        return None
    return sum((p > n) + 0.5 * (p == n) for p in pos for n in neg) / (len(pos) * len(neg))


def h12():
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
    import insights  # noqa: E402
    tl, dec = A.tier_lists(), A.decisions()
    h4d = os.path.join(DEEP, "h4d")
    feats, prev_el = {}, {}
    for n in A.PATCHES:
        lists = {t: json.load(open(os.path.join(h4d, f"tl_{t}_16_{n}.json"))) for t in insights.GROUP_TIERS}
        assert all(v["patch"] == f"16.{n}" for v in lists.values()), n
        gr = insights.groups(lists)
        for c, r in tl[n].items():
            fw = insights.framework(gr, c, prev_el.get(c))
            if not fw:
                continue
            el = gr["elite"]["rows"].get(c)
            lo = gr["irond3"]["rows"].get(c)
            p1 = tl.get(n - 1, {}).get(c)
            feats[(c, n)] = {"gap": r["gap"], "fw": fw["near"]["gap"], "buffAll": int(fw["buffAll"]),
                             "buffLine": (lo[0] - insights.BUFF_WR) if lo else 0.0,
                             "pres": math.log((el[2] if el else 0) + 1), "lpr": math.log(r["pr"] + 0.1),
                             "lbr": math.log(r["br"] + 0.5), "dlpr": math.log(r["pr"] / p1["pr"]) if p1 else 0.0,
                             "recent": int(dec.get(n, {}).get(c, "none") != "none")}
        prev_el = {c: v[1] for c, v in gr["elite"]["rows"].items()}
    sets = {"WR only": ["gap"],
            "framework": ["gap", "fw", "buffAll", "buffLine", "pres"],
            "framework + pick/ban": ["gap", "fw", "buffAll", "buffLine", "pres", "lpr", "lbr", "dlpr", "recent"]}
    rows = []  # decision in notes 26.n, features of patch n-1
    for (c, n), f in feats.items():
        if n + 1 in dec:
            rows.append({"cid": c, "n": n + 1, "f": f, "d": dec[n + 1].get(c, "none")})
    mu = {k: st.fmean(r["f"][k] for r in rows) for k in rows[0]["f"]}
    sd = {k: st.pstdev([r["f"][k] for r in rows]) or 1 for k in rows[0]["f"]}
    def x(f, keys):
        return [1.0] + [(f[k] - mu[k]) / sd[k] for k in keys]
    train = [r for r in rows if r["n"] <= 19]
    test = [r for r in rows if r["n"] >= 20]
    print(f"H12d decision rows: train {len(train)} (notes 26.14-26.19), test {len(test)} (26.20-26.23)")
    prev24 = {"nerf": ["Briar", "Darius", "Ekko", "Kai'Sa", "Leona", "Shaco"],
              "buff": ["Akshan", "Ivern", "Kennen", "Neeko", "Nocturne", "Rumble", "Ryze", "Vayne", "Ziggs"]}
    models = {}
    res = {}
    for name, keys in sets.items():
        for kind in ("nerf", "buff"):
            b = logit_fit([x(r["f"], keys) for r in train], [int(r["d"] == kind) for r in train])
            ps = [prob(b, x(r["f"], keys)) for r in test]
            ys = [int(r["d"] == kind) for r in test]
            a = auc(ps, ys)
            ll = -st.fmean(math.log(p if y else 1 - p) for p, y in zip(ps, ys))
            # 26.24 preview: features of 16.23
            full = logit_fit([x(r["f"], keys) for r in rows], [int(r["d"] == kind) for r in rows])
            p24 = {c: prob(full, x(f, keys)) for (c, n), f in feats.items() if n == 23}
            rank = sorted(p24, key=lambda c: -p24[c])
            pos = sorted(rank.index(A.NAME2CID[A.norm(nm)]) + 1 for nm in prev24[kind] if A.NAME2CID[A.norm(nm)] in rank)
            top10 = sum(1 for p in pos if p <= 10)
            # top-k hit rate on the holdout: of the k highest-P champion-patches, how many were changed that way
            k = sum(ys)
            order = sorted(range(len(ps)), key=lambda i: -ps[i])
            hit = sum(ys[i] for i in order[:k])
            res[(name, kind)] = {"auc": round(a, 3), "logloss": round(ll, 4), "hitsTopK": [hit, k],
                                 "ranks24": pos, "top10_24": top10, "of24": len(rank), "coef": [round(v, 2) for v in full]}
            models[(name, kind)] = (full, keys)
            print(f"  {name:22s} {kind}: holdout AUC {a:.3f}, log-loss {ll:.4f}, top-{k} hits {hit}/{k}; "
                  f"26.24 preview ranks {pos} of {len(rank)} (top 10: {top10})")
    # bootstrap the AUC difference (framework+pick/ban vs WR only) on the holdout, by champion
    g = collections.defaultdict(list)
    for r in test:
        g[r["cid"]].append(r)
    for kind in ("nerf", "buff"):
        bw = logit_fit([x(r["f"], sets["WR only"]) for r in train], [int(r["d"] == kind) for r in train])
        bf = logit_fit([x(r["f"], sets["framework + pick/ban"]) for r in train], [int(r["d"] == kind) for r in train])
        def stat(s, kind=kind, bw=bw, bf=bf):
            ys = [int(r["d"] == kind) for r in s]
            return auc([prob(bf, x(r["f"], sets["framework + pick/ban"])) for r in s], ys) - \
                auc([prob(bw, x(r["f"], sets["WR only"])) for r in s], ys)
        print(f"  AUC gain framework+pick/ban over WR only, {kind}: {stat(test):+.3f} 95% {boot_ci(stat, g, B=300)}")
    print("  coefficients (full fit, standardised) framework + pick/ban [const, " + ", ".join(sets["framework + pick/ban"]) + "]:")
    for kind in ("nerf", "buff"):
        print(f"   {kind}: {res[('framework + pick/ban', kind)]['coef']}")

    # gap forecasts: thermostat with the richer decision model vs persistence, holdout from 16.19
    big = []
    for n in A.PATCHES[1:]:
        for c, r in tl[n].items():
            p1 = tl[n - 1].get(c)
            if p1 and r["games"] >= A.MIN_GAMES and p1["games"] >= A.MIN_GAMES:
                big.append({"n": n, "g1": p1["gap"], "gap": r["gap"], "d": dec.get(n, {}).get(c, "none")})
    kinds = ["none", "buff", "nerf", "change"]
    tr = [r for r in big if r["n"] <= 19]
    beta, _ = A.ols([[r["g1"]] + [int(r["d"] == k) for k in kinds] for r in tr], [r["gap"] for r in tr])
    resid = {k: [r["gap"] - beta[0] * r["g1"] - beta[1 + kinds.index(k)] for r in tr if r["d"] == k] for k in kinds}
    keys = sets["framework + pick/ban"]
    bn = logit_fit([x(r["f"], keys) for r in train], [int(r["d"] == "nerf") for r in train])
    bb = logit_fit([x(r["f"], keys) for r in train], [int(r["d"] == "buff") for r in train])
    bc = logit_fit([x(r["f"], keys) for r in train], [int(r["d"] == "change") for r in train])
    def sim(f0, steps, rng, sims, first=None, models=(bn, bb, bc)):
        out = [[] for _ in range(steps)]
        for _ in range(sims):
            f = dict(f0)
            g = f0["gap"]
            for h in range(steps):
                if h == 0 and first:
                    d = first
                else:
                    pn, pb, pc = (prob(m, x(f, keys)) for m in models)
                    u = rng.random() * max(1, pn + pb + pc)
                    d = "nerf" if u < pn else "buff" if u < pn + pb else "change" if u < pn + pb + pc else "none"
                ng = beta[0] * g + beta[1 + kinds.index(d)] + rng.choice(resid[d])
                f["fw"] += ng - g  # framework distance moves with the Emerald+ gap; presence, pick, ban held
                f["recent"] = int(d != "none")
                f["gap"] = g = ng
                out[h].append(g)
        return out
    rng = random.Random(9)
    err = collections.defaultdict(list)
    cover = collections.defaultdict(list)
    for (c, n), f0 in feats.items():
        if n != 19 or tl[19][c]["games"] < A.MIN_GAMES:
            continue
        paths = sim(f0, 4, rng, 400)
        for h, m in enumerate(range(20, 24)):
            if c not in tl[m]:
                continue
            y = tl[m][c]["gap"]
            ps = paths[h]
            err[("thermo+fw", h)].append(abs(y - A.q(ps, .5)))
            err[("persist", h)].append(abs(y - f0["gap"]))
            cover[h].append((A.q(ps, .25) <= y <= A.q(ps, .75), A.q(ps, .1) <= y <= A.q(ps, .9)))
            # oracle: persistence + the real decision's mean effect (how much knowing Riot's move could ever help)
            dd = dec.get(m, {}).get(c, "none") if h == 0 else None
            if dd is not None:
                err[("oracle h1", h)].append(abs(y - (beta[0] * f0["gap"] + beta[1 + kinds.index(dd)])))
    print("  gap forecast MAE from 16.19 (h1..h4):")
    for name in ("thermo+fw", "persist", "oracle h1"):
        print(f"   {name:10s} " + " ".join(f"{st.fmean(err[(name, h)]):.3f}" for h in range(4) if err[(name, h)]))
    for h in range(4):
        print(f"   thermo+fw h{h + 1} coverage 50% {st.fmean(a for a, _ in cover[h]):.0%}, 80% {st.fmean(b for _, b in cover[h]):.0%}")
    # Kha'Zix fan chart from 16.23, full-data fit, 26.24 known (no change)
    bn = logit_fit([x(r["f"], keys) for r in rows], [int(r["d"] == "nerf") for r in rows])
    bb = logit_fit([x(r["f"], keys) for r in rows], [int(r["d"] == "buff") for r in rows])
    bc = logit_fit([x(r["f"], keys) for r in rows], [int(r["d"] == "change") for r in rows])
    allb = [r for r in big]
    beta, _ = A.ols([[r["g1"]] + [int(r["d"] == k) for k in kinds] for r in allb], [r["gap"] for r in allb])
    resid = {k: [r["gap"] - beta[0] * r["g1"] - beta[1 + kinds.index(k)] for r in allb if r["d"] == k] for k in kinds}
    fk = feats[(KHA, 23)]
    print(f"  Kha'Zix 16.23 features: {dict((k, round(v, 2)) for k, v in fk.items())}")
    print(f"   P(nerf) {prob(bn, x(fk, keys)):.1%}, P(buff) {prob(bb, x(fk, keys)):.1%}, P(other change) "
          f"{prob(bc, x(fk, keys)):.1%} (26.24 actually: not in the preview)")
    paths = sim(fk, 5, random.Random(11), 20000, first="none", models=(bn, bb, bc))
    fan = []
    for h in range(5):
        ps = paths[h]
        fan.append({"step": h + 1, "p10": round(A.q(ps, .1), 2), "p25": round(A.q(ps, .25), 2), "p50": round(A.q(ps, .5), 2),
                    "p75": round(A.q(ps, .75), 2), "p90": round(A.q(ps, .9), 2), "pAbove0": round(sum(p > 0 for p in ps) / len(ps), 2)})
        print("   ", fan[-1])
    json.dump({"res": {f"{a}|{b}": v for (a, b), v in res.items()}, "fan": fan}, open(os.path.join(DEEP, "h12d.json"), "w"), indent=1)


# ---------- H11: LLM-labelled mood vs his real win rate ----------

def gaps():
    """His gap per patch: Lolalytics tier lists 16.13+, archived Lolalytics pages before (as in h4_analyze.h11)."""
    gap, src = {}, {}
    for n in A.PATCHES:
        t = A.load(f"tl_all_16_{n}.json")
        gap[f"16.{n}"], src[f"16.{n}"] = t["rows"][KHA]["wr"] - t["avg"], ("lolalytics", t["rows"][KHA]["games"])
    for f in glob.glob(os.path.join(D, "h4", "wb_*.json")):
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
    return gap, src


def h11():
    llm = os.path.join(DEEP, "llm")
    texts = json.load(open(os.path.join(llm, "texts.json")))
    lab = {}
    for f in glob.glob(os.path.join(llm, "batch_*.json")):
        lab.update({k: v for k, v in json.load(open(f)).items() if v})
    dates = {re.sub(r"^15\.S1\.", "15.", k): dt.date.fromisoformat(str(v)[:10])
             for k, v in A.load("h4/patch_dates.json").items()}
    order = sorted(dates, key=lambda k: dates[k])
    starts = [dates[p] for p in order]
    import bisect

    def window(ts):
        day = dt.datetime.fromtimestamp(ts, dt.timezone.utc).date()
        i = bisect.bisect_right(starts, day) - 1
        nxt = starts[i + 1] if i + 1 < len(starts) else starts[i] + dt.timedelta(days=14)
        return order[i], (nxt - day).days
    cnt = collections.Counter((v.get("s"), v.get("a"), v.get("t")) for v in lab.values())
    print(f"H11d labelled {len(lab)} of {len(texts)} unique texts")
    for k, v in cnt.most_common(14):
        print("  ", k, v)
    # hand-check sample: 40, stratified (20 claims about Kha now, 8 other claims, 12 none)
    rng = random.Random(5)
    kn = [k for k, v in lab.items() if v["s"] in ("weak", "strong") and v["a"] == "kha" and v["t"] == "now"]
    oc = [k for k, v in lab.items() if v["s"] in ("weak", "strong") and not (v["a"] == "kha" and v["t"] == "now")]
    no = [k for k, v in lab.items() if v["s"] == "none"]
    sample = rng.sample(kn, 20) + rng.sample(oc, 8) + rng.sample(no, 12)
    print(" 40 labels to hand-check:")
    for i, k in enumerate(sample):
        v = lab[k]
        print(f"  [{i + 1}] {v['s']}/{v['a']}/{v['t']} {k}: {texts[k][0][:320]!r}")
    per = collections.defaultdict(lambda: {"docs": 0, "w": 0, "s": 0, "pre": [0, 0, 0], "post": [0, 0, 0], "fw": 0, "fs": 0})
    for k, (t, ts) in texts.items():
        v = lab.get(k)
        if not v:
            continue
        p, left = window(ts)
        a = per[p]
        a["docs"] += 1
        half = a["post"] if left <= 7 else a["pre"]
        half[0] += 1
        if v["a"] == "kha" and v["t"] == "now" and v["s"] in ("weak", "strong"):
            a["w" if v["s"] == "weak" else "s"] += 1
            half[1 if v["s"] == "weak" else 2] += 1
        if v["a"] == "kha" and v["t"] == "future" and v["s"] in ("weak", "strong"):
            a["fw" if v["s"] == "weak" else "fs"] += 1
    gap, src = gaps()
    rows = []
    print(" patch: docs, weak, strong (Kha now), strong share 95% CI, future weak/strong, gap")
    for p in sorted(per, key=lambda p: dates[p]):
        a = per[p]
        n = a["w"] + a["s"]
        rows.append({"patch": p, "docs": a["docs"], "weak": a["w"], "strong": a["s"], "share": a["s"] / n if n else None,
                     "ci": A.wilson(a["s"], n), "gap": gap.get(p), "pre": a["pre"], "post": a["post"],
                     "fw": a["fw"], "fs": a["fs"]})
        print(f"  {p:6s} docs {a['docs']:4d} weak {a['w']:3d} strong {a['s']:3d} "
              f"{'' if not n else f'{a[chr(115)] / n:.0%}'} {A.wilson(a['s'], n)} future {a['fw']}/{a['fs']} "
              f"gap {'' if p not in gap else round(gap[p], 2)}")
    tot_w, tot_s = sum(r["weak"] for r in rows), sum(r["strong"] for r in rows)
    print(f" total Kha-now claims: weak {tot_w}, strong {tot_s}, strong share {tot_s / (tot_w + tot_s):.0%}")
    for MIN in (8, 12):
        ok = [r for r in rows if r["weak"] + r["strong"] >= MIN and r["gap"] is not None]
        if len(ok) >= 4:
            c = A.corr([r["share"] for r in ok], [r["gap"] for r in ok])
            print(f"  patches with >= {MIN} claims and a WR reading: {len(ok)}; corr(strong share, gap) {c:+.2f} "
                  f"[{', '.join(r['patch'] for r in ok)}]")
        else:
            print(f"  patches with >= {MIN} claims and a WR reading: {len(ok)}")
    idx = {r["patch"]: r for r in rows}
    def nb(p, d):
        i = order.index(p) + d
        return order[i] if 0 <= i < len(order) else None
    ok = [r for r in rows if r["weak"] + r["strong"] >= 8]
    for lbl, d in (("patch before", -1), ("same patch", 0), ("next patch", 1)):
        pr = [(r["share"], gap[nb(r["patch"], d)]) for r in ok if nb(r["patch"], d) in gap]
        if len(pr) >= 4:
            print(f"  corr(strong share, gap of the {lbl}) {A.corr([a for a, _ in pr], [b for _, b in pr]):+.2f} n {len(pr)}")
    # eras, weighting every claim equally
    def era(f):
        w = sum(r["weak"] for r in rows if f(r["patch"]))
        s_ = sum(r["strong"] for r in rows if f(r["patch"]))
        return w, s_
    key = lambda p: tuple(int(x) for x in p.split("."))
    eA, eB = era(lambda p: key(p) <= (15, 14)), era(lambda p: key(p) >= (16, 13))
    for lbl, (w, s_) in (("2024-07..15.14 (gap +0.72 avg, 8 reads)", eA), ("16.13-16.23 (gap -0.42 avg)", eB)):
        print(f"  era {lbl}: weak {w}, strong {s_}, strong share {s_ / max(w + s_, 1):.0%} {A.wilson(s_, w + s_)}")
    # patches with a WR read in era A only (same patches as the reads)
    rd = [r for r in rows if r["gap"] is not None]
    print("  patches with a WR read:", [(r["patch"], round(r["gap"], 2), r["weak"], r["strong"]) for r in rd])
    # announced vs live around his changes
    print(" his changes: Kha-now weak/strong in the half-window before the preview, after it (announced), "
          "and the first week live; future-tense claims in the announced week")
    for p, kind in A.KHA_CHANGES.items():
        b, a = idx.get(nb(p, -1)), idx.get(p)
        print(f"  {p} {kind}: before preview {b['pre'][1:] if b else '-'} of {b['pre'][0] if b else 0} docs, "
              f"announced {b['post'][1:] if b else '-'} of {b['post'][0] if b else 0}, live {a['pre'][1:] if a else '-'} "
              f"of {a['pre'][0] if a else 0}; future w/s in patch before {(b['fw'], b['fs']) if b else '-'}; "
              f"gap before {round(gap[nb(p, -1)], 2) if nb(p, -1) in gap else '-'} after {round(gap[p], 2) if p in gap else '-'}")
    json.dump({"rows": rows, "sample": [(k, lab[k], texts[k][0][:320]) for k in sample], "counts": {str(k): v for k, v in cnt.items()}},
              open(os.path.join(DEEP, "h11d.json"), "w"), indent=1)


if __name__ == "__main__":
    globals()[CMD]()
