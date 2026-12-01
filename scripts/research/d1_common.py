"""Shared loaders for the deep-dive round 1 (d1_*) scripts. Stdlib only, no network.

Reads the round-1 page cache (h_fetch.py: tier lists, patch notes, build-page daily graphs), the per-rank tier
lists (h2_fetch.py) and the riftpatchnotes champion histories (d1_fetch.py). Paths come from the environment:
D1_H1 (round-1 cache), D1_H2 (h2 cache), D1_DEEP (deep1 cache).
"""
import datetime as dt
import glob
import json
import math
import os
import re
import statistics as st

H1 = os.environ.get("D1_H1", "")
H2 = os.environ.get("D1_H2", "")
DEEP = os.environ.get("D1_DEEP", "")
FIRST, LAST = 13, 23
KHA = "121"
PATCH_DAY = {"16.21": "2026-10-21", "16.22": "2026-11-04", "16.23": "2026-11-18", "16.24": "2026-12-09"}
RANKS = ["iron", "bronze", "silver", "gold", "platinum", "emerald", "diamond", "master_plus"]
GRAPH_RANKS = ["iron", "bronze", "silver", "gold", "platinum", "emerald", "diamond_plus"]


def load(path):
    if not os.path.exists(path):
        return None
    with open(path) as f:
        return json.load(f)


def mean(x):
    x = list(x)
    return sum(x) / len(x) if x else float("nan")


def sd(x):
    x = list(x)
    return st.stdev(x) if len(x) > 1 else float("nan")


def se_mean(x):
    x = list(x)
    return st.stdev(x) / math.sqrt(len(x)) if len(x) > 1 else float("nan")


def pearson(x, y):
    mx, my = mean(x), mean(y)
    sx = math.sqrt(sum((a - mx) ** 2 for a in x))
    sy = math.sqrt(sum((b - my) ** 2 for b in y))
    return sum((a - mx) * (b - my) for a, b in zip(x, y)) / (sx * sy) if sx and sy else float("nan")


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


def ols(X, y, names=None, ridge=0.0):
    """Least squares with HC1 robust standard errors; returns {name: (beta, se)} and the coefficient list."""
    k = len(X[0])
    XtX = [[sum(X[i][a] * X[i][b] for i in range(len(y))) + (ridge if a == b and a > 0 else 0) for b in range(k)] for a in range(k)]
    Xty = [sum(X[i][a] * y[i] for i in range(len(y))) for a in range(k)]
    beta = solve(XtX, Xty)
    Ainv = inv(XtX)
    e = [y[i] - sum(X[i][a] * beta[a] for a in range(k)) for i in range(len(y))]
    meat = [[sum(e[i] ** 2 * X[i][a] * X[i][b] for i in range(len(y))) for b in range(k)] for a in range(k)]
    V = [[sum(Ainv[a][c] * meat[c][d] * Ainv[d][b] for c in range(k) for d in range(k)) for b in range(k)] for a in range(k)]
    adj = len(y) / max(1, len(y) - k)
    out = {(names[a] if names else a): (round(beta[a], 3), round(math.sqrt(max(V[a][a], 0) * adj), 3)) for a in range(k)}
    return out, beta


def logistic(X, y, iters=50, ridge=1e-6):
    """Newton-Raphson logistic regression; returns betas and standard errors."""
    k = len(X[0])
    b = [0.0] * k
    for _ in range(iters):
        p = [1 / (1 + math.exp(-max(-30, min(30, sum(x[j] * b[j] for j in range(k)))))) for x in X]
        g = [sum((y[i] - p[i]) * X[i][j] for i in range(len(y))) - ridge * b[j] for j in range(k)]
        H = [[sum(p[i] * (1 - p[i]) * X[i][a] * X[i][c] for i in range(len(y))) + (ridge if a == c else 0) for c in range(k)] for a in range(k)]
        step = solve(H, g)
        b = [b[j] + step[j] for j in range(k)]
        if max(abs(s) for s in step) < 1e-8:
            break
    Hinv = inv(H)
    return [(round(b[j], 3), round(math.sqrt(max(Hinv[j][j], 0)), 3)) for j in range(k)]


def day(start, k):
    return (dt.date.fromisoformat(start) + dt.timedelta(days=k)).isoformat()


def champions():
    ch = load(os.path.join(H1, "champions.json"))
    name = {c["key"]: c["name"] for c in ch.values()}
    by = {re.sub(r"[^a-z]", "", c["name"].lower()): c["key"] for c in ch.values()}
    by.update({re.sub(r"[^a-z]", "", c["id"].lower()): c["key"] for c in ch.values()})
    return name, by


NAME, BY_NAME = champions() if H1 else ({}, {})


def cid_of(name):
    return BY_NAME.get(re.sub(r"[^a-z]", "", name.lower().replace("&willump", "")))


def tierlists():
    return {n: load(os.path.join(H1, f"tl_all_16_{n}.json")) for n in range(FIRST, LAST + 1)}


def rank_tierlists():
    return {(r, n): load(os.path.join(H2, f"tl_{r}_16_{n}.json")) for r in RANKS for n in range(FIRST, LAST + 1)}


def notes():
    return {n: load(os.path.join(H1, f"notes_26_{n}.json")) for n in range(FIRST, LAST + 1)}


def changed_types():
    out = {}
    for n, nt in notes().items():
        for e in (nt or {}).get("champions", []):
            cid = cid_of(e["name"])
            if cid:
                out[(n, cid)] = e["type"]
    return out


def daily(b, ranks=("emerald", "diamond_plus")):
    """Daily series (date, games, wr, pick%) summed over the given graph ranks, games-weighted."""
    g = b["graph"]
    out = []
    for i, d in enumerate(g["dates"]):
        ns = [g["n"][r][i] for r in ranks]
        tot_g = sum(ns)
        if not tot_g:
            out.append((d, 0, None, None))
            continue
        wr = sum(g["wr"][r][i] * g["n"][r][i] for r in ranks) / tot_g
        tot = sum(g["n"][r][i] / g["pr"][r][i] * 100 for r in ranks if g["pr"][r][i])
        out.append((d, tot_g, wr, tot_g / tot * 100 if tot else None))
    return out


def builds():
    out = {}
    for p in glob.glob(os.path.join(H1, "build_*_*.json")):
        cid, lane = re.match(r"build_(\d+)_(\w+)\.json", os.path.basename(p)).groups()
        b = load(p)
        if b and "graph" in b:
            out[(cid, lane)] = b
    return out


def histories():
    out = {}
    for p in glob.glob(os.path.join(DEEP, "rpn", "*.json")):
        h = load(p)
        cid = cid_of(h["name"])
        if cid:
            out[cid] = h
    return out
