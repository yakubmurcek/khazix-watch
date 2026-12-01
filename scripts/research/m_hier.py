"""Hierarchical (random-effects) model of patch effects across all champions (research, stdlib, no network).

    python3 scripts/research/m_hier.py <h1_dir> <out_dir>

Data: h1_rows.json (1,713 champion-patches 16.14-16.23, delta = WR-vs-average this patch minus last, its sampling
SE, Riot's label buff/nerf/change/none, parsed change size). Model per label t:

    d_i = mu_t + x_i' beta + u_i + e_i,   u_i ~ N(0, V_t)  (true effect spread incl. drift), e_i ~ N(0, se_i^2)
    => marginal d_i ~ N(mu_t + x_i' beta, V_t + se_i^2); V_t by profile maximum likelihood (golden section),
    mu_t / beta by weighted least squares given V_t.  V_none = drift^2; effect spread tau_t^2 = V_t - V_none.

 A  fits per label, and leave-one-patch-out predictive checks (log score, 80/95% coverage) of:
    M0 naive (label mean +- label sd), M1 hierarchical, M2 + start strength (regression to the mean),
    M3 + change size and number of lines
 B  posterior of a change's own effect u given the measured delta (conjugate normal), for his patches
 C  early-read shrinkage: k0 = 2500 / (V_t + se_prev^2) per label (derived) vs H3's single k0 (grid), on the daily
    graphs of 16.22 and 16.23
"""
import datetime as dt
import glob
import json
import math
import os
import re
import sys

H1, OUT = sys.argv[1], sys.argv[2]
CACHE = os.path.join(H1, "cache")
rows = json.load(open(os.path.join(H1, "h1_rows.json")))
TYPES = ("none", "buff", "nerf", "change")
SQ2PI = math.log(2 * math.pi)


def solve(A, b):
    n = len(A)
    M = [r[:] + [b[i]] for i, r in enumerate(A)]
    for i in range(n):
        p = max(range(i, n), key=lambda r: abs(M[r][i]))
        M[i], M[p] = M[p], M[i]
        for r in range(n):
            if r != i and M[i][i]:
                f = M[r][i] / M[i][i]
                M[r] = [a - f * c for a, c in zip(M[r], M[i])]
    return [M[i][n] / M[i][i] for i in range(n)]


def wls(X, y, w):
    k = len(X[0])
    A = [[sum(w[i] * X[i][a] * X[i][b] for i in range(len(y))) for b in range(k)] for a in range(k)]
    c = [sum(w[i] * X[i][a] * y[i] for i in range(len(y))) for a in range(k)]
    return solve(A, c)


def fit(rs, feats):
    """Profile ML for V (between-row variance) with mean x'beta. Returns (beta, V, loglik)."""
    feats = [f for f in feats if len({f(r) for r in rs}) > 1]  # a constant feature (size for unchanged rows) drops out
    X = [[1.0] + [f(r) for f in feats] for r in rs]
    y = [r["d"] for r in rs]
    s2 = [r["se"] ** 2 for r in rs]

    def ll(V):
        w = [1 / (V + s) for s in s2]
        b = wls(X, y, w)
        return sum(-0.5 * (SQ2PI + math.log(V + s) + (yi - sum(bj * xj for bj, xj in zip(b, xi))) ** 2 / (V + s))
                   for xi, yi, s in zip(X, y, s2)), b
    lo, hi = 1e-5, 6.0
    g = (math.sqrt(5) - 1) / 2
    a, b_ = hi - g * (hi - lo), lo + g * (hi - lo)
    fa, fb = ll(a)[0], ll(b_)[0]
    for _ in range(60):
        if fa < fb:
            lo, a, fa = a, b_, fb
            b_ = lo + g * (hi - lo)
            fb = ll(b_)[0]
        else:
            hi, b_, fb = b_, a, fa
            a = hi - g * (hi - lo)
            fa = ll(a)[0]
    V = (lo + hi) / 2
    L, beta = ll(V)
    return beta, V, L


def npdf_log(x, m, v):
    return -0.5 * (SQ2PI + math.log(v) + (x - m) ** 2 / v)


def ncdf(x):
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def crps(x, m, v):
    s = math.sqrt(v)
    z = (x - m) / s
    return s * (z * (2 * ncdf(z) - 1) + 2 * math.exp(-z * z / 2) / math.sqrt(2 * math.pi) - 1 / math.sqrt(math.pi))


size = lambda r: (r["ch"] or {}).get("size", 0.0) if (r["ch"] or {}).get("parsed") else 0.0
lines = lambda r: (r["ch"] or {}).get("lines", 0)
start = lambda r: r["relA"]
MODELS = {"M1 hierarchical": [], "M2 + start strength": [start], "M3 + start + size + lines": [start, size, lines]}

res = {}
# ---------- A ----------
A = {}
for t in TYPES:
    rs = [r for r in rows if r["type"] == t]
    A[t] = {"n": len(rs)}
    for name, feats in MODELS.items():
        beta, V, L = fit(rs, feats)
        A[t][name] = {"beta": [round(b, 3) for b in beta], "V": round(V, 3), "sdTotal": round(math.sqrt(V), 3), "loglik": round(L, 1)}
Vn = A["none"]["M1 hierarchical"]["V"]
for t in TYPES:
    A[t]["tauEffect"] = round(math.sqrt(max(A[t]["M1 hierarchical"]["V"] - Vn, 0)), 3)
res["A_fit"] = A
print(json.dumps(A, indent=0)[:3000])

# Leave-one-patch-out predictive check
patches = sorted({r["n"] for r in rows})
score = {}
for t in TYPES:
    for name in ["M0 naive"] + list(MODELS):
        lp, c80, c95, cr, k, ae = 0.0, 0, 0, 0.0, 0, 0.0
        for n in patches:
            train = [r for r in rows if r["type"] == t and r["n"] != n]
            test = [r for r in rows if r["type"] == t and r["n"] == n]
            if not test or len(train) < 8:
                continue
            if name == "M0 naive":
                m = sum(r["d"] for r in train) / len(train)
                v = sum((r["d"] - m) ** 2 for r in train) / (len(train) - 1)
                preds = [(m, v) for _ in test]
            else:
                feats = MODELS[name]
                feats = [f for f in feats if len({f(r) for r in train}) > 1]
                beta, V, _ = fit(train, feats)
                preds = [(sum(b * x for b, x in zip(beta, [1.0] + [f(r) for f in feats])), V + r["se"] ** 2) for r in test]
            for r, (m, v) in zip(test, preds):
                lp += npdf_log(r["d"], m, v)
                z = abs(r["d"] - m) / math.sqrt(v)
                c80 += z <= 1.2816
                c95 += z <= 1.96
                cr += crps(r["d"], m, v)
                ae += abs(r["d"] - m)
                k += 1
        score[f"{t}/{name}"] = {"n": k, "meanLogScore": round(lp / k, 3), "cov80": round(c80 / k * 100, 1),
                                "cov95": round(c95 / k * 100, 1), "CRPS": round(cr / k, 3), "MAE": round(ae / k, 3)}
        print(t, name, score[f"{t}/{name}"], flush=True)
res["A_lopo"] = score

# Predictive for a NEW change to him (M1, all patches), in points, with 80% interval
pred = {}
for t in ("buff", "nerf", "change", "none"):
    b, V = A[t]["M1 hierarchical"]["beta"][0], A[t]["M1 hierarchical"]["V"]
    s = math.sqrt(V + 0.17 ** 2)
    pred[t] = {"mean": round(b, 2), "sd": round(s, 2), "int80": [round(b - 1.2816 * s, 2), round(b + 1.2816 * s, 2)],
               "P(right way)": round((1 - ncdf(-b / s)) * 100 if t == "buff" else ncdf(-b / s) * 100 if t == "nerf" else float("nan"), 1)}
res["A_predictNewChange"] = pred
print("predict", pred)

# ---------- B: posterior of the change's own effect for his patches ----------
# d = mu_t + eff + drift + e; prior eff ~ N(mu_t, tau_t^2) (tau_t^2 = V_t - V_none), drift+e ~ N(0, V_none + se^2).
data = json.load(open(os.path.join(os.path.dirname(__file__), "..", "..", "data", "khazix.json")))
B = []
for v in data["verdicts"]:
    m = v.get("measured")
    if not m:
        continue
    kinds = {h["type"] for h in v["hits"] if h["kind"] == "champion"}
    t = next(iter(kinds)) if kinds else "none"
    d, se = m["delta"], m["se"]
    noise = Vn + se ** 2
    # "did his strength move at all": true move (eff + drift) with prior N(mu_t, V_t), noise se^2
    Vt, mut = A[t]["M1 hierarchical"]["V"], A[t]["M1 hierarchical"]["beta"][0]
    pm = (mut / Vt + d / se ** 2) / (1 / Vt + 1 / se ** 2)
    pv = 1 / (1 / Vt + 1 / se ** 2)
    row = {"label": v["label"], "type": t, "delta": d, "se": se, "band": m["band"], "verdict": m["verdict"],
           "moveMean": round(pm, 2), "moveSd": round(math.sqrt(pv), 2), "P(weaker)": round(ncdf(-pm / math.sqrt(pv)) * 100),
           "P(weaker) flat prior": round(ncdf(-d / se) * 100)}
    if t in ("buff", "nerf", "change"):
        tau2 = max(Vt - Vn, 1e-6)
        em = (mut / tau2 + d / noise) / (1 / tau2 + 1 / noise)
        ev = 1 / (1 / tau2 + 1 / noise)
        row.update({"effectMean": round(em, 2), "effectSd": round(math.sqrt(ev), 2),
                    "P(change helped)": round((1 - ncdf(-em / math.sqrt(ev))) * 100)})
    B.append(row)
    print(row)
res["B_khaPosterior"] = B

# Kalman filter, random-walk strength x_k = x_{k-1} + w (q = V_none), y_k = x_k + v (r = se of a patch's own WR)
q = Vn
xs = [p["wr"] - p["avgWr"] for p in data["patches"]]
r_ = [1e4 * 0.26 / p["games"] for p in data["patches"]]
m_, P_ = xs[0], r_[0]
gains = []
for y, r in zip(xs[1:], r_[1:]):
    Pp = P_ + q
    K = Pp / (Pp + r)
    m_, P_ = m_ + K * (y - m_), (1 - K) * Pp
    gains.append(round(K, 3))
res["B_kalmanGains"] = {"q": round(q, 4), "rTypical": round(sum(r_) / len(r_), 4), "gains": gains,
                        "steadyStateGain": round(((-q + math.sqrt(q * q + 4 * q * r_[-1])) / 2 + q) / ((-q + math.sqrt(q * q + 4 * q * r_[-1])) / 2 + q + r_[-1]), 3)}
print(res["B_kalmanGains"])

# ---------- C: early-read shrinkage, derived k0 per label vs a single k0 ----------
PATCH_DAY = {"16.21": "2026-10-21", "16.22": "2026-11-04", "16.23": "2026-11-18", "16.24": "2026-12-09"}


def load(name):
    with open(os.path.join(CACHE, name)) as f:
        return json.load(f)


TL23 = load("tl_all_16_23.json")
main_lane = {cid: r["lane"] for cid, r in TL23["rows"].items()}
series = {}
for p in glob.glob(os.path.join(CACHE, "build_*_*.json")):
    cid, lane = re.match(r"build_(\d+)_(\w+)\.json", os.path.basename(p)).groups()
    if main_lane.get(cid) == lane:
        g = load(os.path.basename(p))["graph"]
        s = {}
        for i, day in enumerate(g["dates"]):
            ne, nd = g["n"]["emerald"][i], g["n"]["diamond_plus"][i]
            if ne + nd:
                s[day] = (ne + nd, (g["wr"]["emerald"][i] * ne + g["wr"]["diamond_plus"][i] * nd) / (ne + nd))
        series[cid] = s
dates = sorted({d for s in series.values() for d in s})
avg_day = {d: sum(s[d][0] * s[d][1] for s in series.values() if d in s) / sum(s[d][0] for s in series.values() if d in s) for d in dates}
typ = {(r["n"], r["cid"]): r["type"] for r in rows}
# Label fits WITHOUT the two forecast patches (no leakage)
early_fit = {t: fit([r for r in rows if r["type"] == t and r["n"] <= 21], []) for t in TYPES}
TYP = {t: early_fit[t][0][0] for t in TYPES}
VT = {t: early_fit[t][1] for t in TYPES}
res["C_priors(n<=21)"] = {t: {"mu": round(TYP[t], 3), "V": round(VT[t], 3), "k0(se_prev=0.15)": round(2500 / (VT[t] + 0.0225))} for t in TYPES}
print(res["C_priors(n<=21)"])


def span(d0, d1):
    a, b = dt.date.fromisoformat(d0), dt.date.fromisoformat(d1)
    return [(a + dt.timedelta(days=k)).isoformat() for k in range((b - a).days)]


C = {}
for label, n, nxt in (("16.22", 22, "16.23"), ("16.23", 23, "16.24")):
    start = PATCH_DAY[label]
    pdays = [d for d in span(PATCH_DAY[f"16.{n - 1}"], start) if d in avg_day]
    ldays = [d for d in span(start, PATCH_DAY[nxt]) if d in avg_day]
    errs = {}
    for cid, s in series.items():
        pg = sum(s[d][0] for d in pdays if d in s)
        Fg = sum(s[d][0] for d in ldays if d in s)
        if pg < 5000 or Fg < 20000:
            continue
        prev = sum(s[d][0] * (s[d][1] - avg_day[d]) for d in pdays if d in s) / pg
        final = sum(s[d][0] * (s[d][1] - avg_day[d]) for d in ldays if d in s) / Fg
        t = typ.get((n, cid), "none")
        prior = prev + (TYP[t] if t in ("buff", "nerf") else 0.0)
        vprior = (VT[t] if t in ("buff", "nerf", "change") else VT["none"]) + 2500 / pg
        g = w = 0.0
        for k, d in enumerate(ldays[:7]):
            if d in s:
                g += s[d][0]
                w += s[d][0] * (s[d][1] - avg_day[d])
            if not g:
                continue
            raw = w / g
            for name, k0 in (("raw", 0), ("k0=10k", 10000), ("k0=20k", 20000), ("k0 derived", 2500 / vprior)):
                e = (g * raw + k0 * prior) / (g + k0) - final
                grp = "buff/nerf" if t in ("buff", "nerf") else "other"
                errs.setdefault((k + 1, name, grp), []).append(abs(e))
                errs.setdefault((k + 1, name, "all"), []).append(abs(e))
    C[label] = {f"day{k}/{grp}/{name}": {"n": len(v), "MAE": round(sum(v) / len(v), 3)} for (k, name, grp), v in sorted(errs.items())}
res["C_earlyShrink"] = C
for label in C:
    for k in (1, 2, 3):
        print(label, k, {key.split("/", 1)[1]: v["MAE"] for key, v in C[label].items() if key.startswith(f"day{k}/")})
json.dump(res, open(os.path.join(OUT, "hier.json"), "w"), indent=1)

# ---------- D: is drift the same for every champion? (decides pooled vs his own 9-patch estimate) ----------
# Under a common drift q, z = d / sqrt(q + se^2) is N(0,1) for unchanged rows, so per champion S = sum z^2 ~ chi2(k).
q0 = A["none"]["M1 hierarchical"]["V"]
per = {}
for r in rows:
    if r["type"] == "none" and not r["chPrev"]:
        per.setdefault(r["cid"], []).append(r["d"] ** 2 / (q0 + r["se"] ** 2))
stats = [(sum(v) - len(v)) / math.sqrt(2 * len(v)) for v in per.values() if len(v) >= 5]
m = sum(stats) / len(stats)
sd = math.sqrt(sum((x - m) ** 2 for x in stats) / (len(stats) - 1))
kha = per.get("121", [])
# Kha's own drift estimate and its sampling spread (method of moments over his 9 full patches, as fetch.py does)
dl = [v["measured"] for v in data["verdicts"] if v.get("measured")][:-1]
q_k = sum(x["delta"] ** 2 for x in dl) / len(dl) - sum(x["se"] ** 2 for x in dl) / len(dl)
sd_qk = math.sqrt(2 / len(dl)) * sum(x["delta"] ** 2 for x in dl) / len(dl)
res["D_driftHeterogeneity"] = {"q_pooled": round(q0, 4), "drift_pooled": round(math.sqrt(q0), 3), "champions": len(stats),
                               "meanStd": round(m, 2), "sdStd(1 if common drift)": round(sd, 2),
                               "khaRows": len(kha), "khaStd": round((sum(kha) - len(kha)) / math.sqrt(2 * len(kha)), 2) if kha else None,
                               "khaOwnDrift": round(math.sqrt(max(q_k, 0)), 3), "khaOwnQ": round(q_k, 4), "khaOwnQsd": round(sd_qk, 4),
                               "khaOwnDrift95": [round(math.sqrt(max(q_k - 1.96 * sd_qk, 0)), 2), round(math.sqrt(q_k + 1.96 * sd_qk), 2)]}
print(res["D_driftHeterogeneity"])

# ---------- E: is the live verdict settled? P(final verdict is "clear" | data so far) ----------
# Flat prior on the live patch's true value: final delta | now ~ N(delta_now, sigma^2 (1/n_now - 1/N)) (+ in-patch drift).
m26 = data["verdicts"][-1]["measured"]
n_now, N = m26["games"], 237470
p_prev = next(p for p in data["patches"] if p["patch"] == "16.22")
v_prev = 2499 / p_prev["games"]
bandF = 2 * math.sqrt(v_prev + 2499 / N + data["drift"] ** 2)
E = {}
for name, extra in (("sampling only", 0.0), ("+ in-patch drift 0.10", 0.01)):
    s = math.sqrt(2499 * (1 / n_now - 1 / N) + extra)
    pc = ncdf((-bandF - m26["delta"]) / s) + 1 - ncdf((bandF - m26["delta"]) / s)
    E[name] = {"P(clear at end) %": round(pc * 100, 2), "sd": round(s, 3)}
res["E_settled26_23"] = {"delta": m26["delta"], "nNow": n_now, "Nend": N, "bandEnd": round(bandF, 3), **E}
print(res["E_settled26_23"])
json.dump(res, open(os.path.join(OUT, "hier.json"), "w"), indent=1)
