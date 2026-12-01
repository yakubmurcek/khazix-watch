"""Sequential testing of the live verdict (research, stdlib only, no network).

    python3 scripts/research/m_seq.py <out_dir>

The page re-reads the live patch every 6 h and shows "stronger"/"weaker" as soon as
|delta_t| >= 2 sqrt(se_t^2 + drift^2) once he has 20k games. That is optional stopping. Model under the null
("nothing beyond normal drift"):

    delta_t = D + e_prev + e_t,   D ~ N(0, q) (drift, fixed for the patch), e_prev ~ N(0, v_prev) (last patch's
    sampling error, fixed), e_t = mean sampling error of the live patch after n_t games (a Brownian motion in
    n: Cov(e_s, e_t) = sigma^2 / max(n_s, n_t)).

Parts:
 A  false-alarm rate of the current rule on Kha's real game schedule (daily looks, 6-hourly looks, continuous)
 B  calibrated constant c (P(ever claim) = nominal 4.55%) for each look schedule = bounded-horizon boundary
 C  always-valid alternative: union of a fixed-part z-interval and a Robbins normal-mixture confidence sequence
 D  power of the three rules for typical buff/nerf effects (0.5, 0.8, 1.0 pts) and day of first claim
Writes seq_model.json.
"""
import json
import math
import os
import random
import sys

OUT = sys.argv[1] if len(sys.argv) > 1 else "."
ROOT = os.path.join(os.path.dirname(__file__), "..", "..")
data = json.load(open(os.path.join(ROOT, "data", "khazix.json")))

P = 0.511
SIG2 = 1e4 * P * (1 - P)          # per-game variance, points^2
DRIFT = data["drift"]             # 0.21 (his own full patches)
Q = DRIFT ** 2
N_PREV = next(p["games"] for p in data["patches"] if p["patch"] == "16.22")
V_PREV = SIG2 / N_PREV
GATE = 20000
NOMINAL = 2 * (1 - 0.5 * (1 + math.erf(2 / math.sqrt(2))))  # P(|Z| > 2) = 4.55%

snaps = [s["games"] for s in data["snapshots"] if s["patch"] == "16.23"]  # day 1..14, cumulative
rate = (snaps[-1] - snaps[-8]) / 7


def cum_games(days):
    """Cumulative games at the end of day 1..days (real for days <= 14, then the last week's rate)."""
    g = list(snaps[:days])
    while len(g) < days:
        g.append(g[-1] + rate)
    return g


def schedule(days, per_day):
    """Look times as cumulative games: per_day looks a day (linear inside a day), from the gate on."""
    g = [0] + cum_games(days)
    looks = []
    for d in range(days):
        for k in range(1, per_day + 1):
            n = g[d] + (g[d + 1] - g[d]) * k / per_day
            if n >= GATE:
                looks.append((d + k / per_day, n))
    return looks


def norm_cdf(x):
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def zq(a):
    """Upper a-quantile of N(0,1) by bisection."""
    lo, hi = 0.0, 10.0
    for _ in range(80):
        m = (lo + hi) / 2
        if 1 - norm_cdf(m) > a:
            lo = m
        else:
            hi = m
    return (lo + hi) / 2


def cs_width(n, alpha, rho):
    """Two-sided normal-mixture (Robbins) confidence sequence half-width for the mean of n games, in points.
    Bernoulli games are 1/2-sub-Gaussian: intrinsic time t = n/4 (fraction units).
    P(exists n: |S_n| >= sqrt((t+rho) log((t+rho)/(rho (alpha/2)^2)))) <= alpha  (Howard et al. 2021, eq. 14)."""
    t = n / 4
    return 100 * math.sqrt((t + rho) * math.log((t + rho) / (rho * (alpha / 2) ** 2))) / n


def best_rho(n_star, alpha):
    best = None
    for k in range(-30, 31):
        rho = n_star / 4 * 10 ** (k / 10)
        w = cs_width(n_star, alpha, rho)
        if best is None or w < best[1]:
            best = (rho, w)
    return best[0]


def paths(looks, sims, seed, theta=0.0, drift_null=True):
    """Simulate delta at each look. Returns list of (F, [delta_t])."""
    rnd = random.Random(seed)
    out = []
    for _ in range(sims):
        F = (rnd.gauss(0, DRIFT) if drift_null else 0.0) + rnd.gauss(0, math.sqrt(V_PREV))
        S, n0, ds = 0.0, 0.0, []
        for _, n in looks:
            S += rnd.gauss(0, math.sqrt(SIG2 * (n - n0)))
            n0 = n
            ds.append(theta + F + S / n)
        out.append(ds)
    return out


def band(n, c):
    return c * math.sqrt(V_PREV + SIG2 / n + Q)


def evaluate(sim, looks, rule):
    """rule(n) -> threshold (evaluated once per look). ever = claimed at any look, final = at the last look, retract = ever and not final,
    flips = sign of the shown verdict changed (incl. back to unclear)."""
    ever = final = retract = 0
    first = []
    th = [rule(n) for _, n in looks]
    for ds in sim:
        claims = [abs(d) >= t for d, t in zip(ds, th)]
        if any(claims):
            ever += 1
            first.append(looks[claims.index(True)][0])
        if claims[-1]:
            final += 1
        if any(claims) and not claims[-1]:
            retract += 1
    k = len(sim)
    first.sort()
    return {"ever": round(ever / k * 100, 2), "final": round(final / k * 100, 2), "retract": round(retract / k * 100, 2),
            "medianFirstDay": round(first[len(first) // 2], 2) if first else None}


def calibrate(sim, looks, target):
    """The rule claims at some look iff max_t |delta_t| / sd_t >= c, so c* is that max's (1 - target) quantile."""
    sd = [band(n, 1.0) for _, n in looks]
    m = sorted(max(abs(d) / s for d, s in zip(ds, sd)) for ds in sim)
    return round(m[int(len(m) * (1 - target))], 3)


def main():
    res = {"model": {"p": P, "sigma2": round(SIG2, 1), "drift": DRIFT, "nPrev": N_PREV, "vPrev": round(V_PREV, 5),
                     "gate": GATE, "nominal": round(NOMINAL * 100, 2), "games16_23": snaps, "ratePerDay": round(rate)}}
    SIMS = 20000
    scheds = {}
    for days in (14, 21):
        for per_day, name in ((1, "daily"), (4, "6h"), (12, "2h")):
            scheds[f"{days}d/{name}"] = schedule(days, per_day)
    A, B = {}, {}
    sims0 = {}
    for key, looks in scheds.items():
        sim = paths(looks, SIMS, 1)
        sims0[key] = sim
        A[key] = {"looks": len(looks), "firstLookDay": looks[0][0], "nLast": round(looks[-1][1]),
                  "current": evaluate(sim, looks, lambda n: band(n, 2.0))}
        simz = paths(looks, SIMS, 2, drift_null=False)
        A[key]["currentIfNoDrift"] = evaluate(simz, looks, lambda n: band(n, 2.0))
        B[key] = calibrate(sim, looks, NOMINAL)
        print(key, A[key], "c*", B[key], flush=True)
    res["A_currentRule"] = A
    res["B_calibratedC"] = B
    # Correlation between the first and the last look (explains why inflation is modest)
    looks = scheds["21d/6h"]
    n1, n2 = looks[0][1], looks[-1][1]
    vF = Q + V_PREV
    cov = vF + SIG2 / n2
    res["corrFirstLast"] = round(cov / math.sqrt((vF + SIG2 / n1) * (vF + SIG2 / n2)), 3)

    # C: always-valid split rule. alpha1 on the fixed part, alpha2 on the live mean (Robbins mixture CS).
    a1 = a2 = NOMINAL / 2
    z1 = zq(a1 / 2)
    rho = best_rho(80000, a2)
    fixed = z1 * math.sqrt(Q + V_PREV)
    cs_rule = lambda n: fixed + cs_width(n, a2, rho)
    res["C_csRule"] = {"alpha1": round(a1, 4), "alpha2": round(a2, 4), "z1": round(z1, 3), "fixedPart": round(fixed, 3),
                       "rhoGames": round(rho * 4), "widthAt": {str(n): round(cs_width(n, a2, rho), 3) for n in (20000, 40000, 80000, 160000, 240000)},
                       "thresholdAt": {str(n): round(cs_rule(n), 3) for n in (20000, 40000, 80000, 160000, 240000)},
                       "currentAt": {str(n): round(band(n, 2.0), 3) for n in (20000, 40000, 80000, 160000, 240000)}}
    for key in ("21d/6h", "14d/6h"):
        res["C_csRule"][key] = evaluate(sims0[key], scheds[key], cs_rule)
    print("C", res["C_csRule"], flush=True)

    # D: power. Effects in points (H1: buffs +0.80, nerfs -0.90 on average; |effect| sd ~0.5-0.8).
    D = {}
    for key in ("21d/6h", "14d/6h"):
        looks = scheds[key]
        c = B[key]
        for th in (0.3, 0.5, 0.8, 1.0, 1.5):
            sim = paths(looks, 20000, 7, theta=th)
            D[f"{key}/theta{th}"] = {"current": evaluate(sim, looks, lambda n: band(n, 2.0)),
                                     "calibrated": evaluate(sim, looks, lambda n, c=c: band(n, c)),
                                     "csRule": evaluate(sim, looks, cs_rule),
                                     "finalOnly(n_last)": round(100 * sum(abs(ds[-1]) >= band(looks[-1][1], 2.0) for ds in sim) / len(sim), 2)}
            print(key, th, D[f"{key}/theta{th}"], flush=True)
    res["D_power"] = D
    os.makedirs(OUT, exist_ok=True)
    json.dump(res, open(os.path.join(OUT, "seq_model.json"), "w"), indent=1)


if __name__ == "__main__" and not os.environ.get("DESIGNS"):
    main()


def designs(out_dir):
    """E: practical rules compared on the 21-day 6-hourly schedule (the 26.23 case) and the 14-day one.
    union = P(any false claim: live or the finished-patch verdict), the number a reader cares about."""
    res = {}
    for key, days in (("21d/6h", 21), ("14d/6h", 14)):
        looks = schedule(days, 4)
        sd = [band(n, 1.0) for _, n in looks]
        vfin = sd[-1] ** 2
        info = [vfin / s ** 2 for s in sd]  # information fraction (variance ratio incl. the fixed part)
        null = paths(looks, 20000, 11)

        def zmat(sim):
            return [[abs(d) / s for d, s in zip(ds, sd)] for ds in sim]
        Z0 = zmat(null)

        def rate(Z, bnd):
            ever = sum(any(z >= b for z, b in zip(zs, bnd)) for zs in Z) / len(Z) * 100
            live = sum(any(z >= b for z, b in zip(zs[:-1], bnd[:-1])) for zs in Z) / len(Z) * 100
            final = sum(zs[-1] >= bnd[-1] for zs in Z) / len(Z) * 100
            retract = sum(any(z >= b for z, b in zip(zs, bnd)) and zs[-1] < bnd[-1] for zs in Z) / len(Z) * 100
            return {"anyFalseClaim": round(ever, 2), "liveFalseClaim": round(live, 2), "final": round(final, 2), "retract": round(retract, 2)}

        def solve_c(shape, target=NOMINAL * 100):
            lo, hi = 1.0, 5.0
            for _ in range(30):
                c = (lo + hi) / 2
                if rate(Z0, [c * s for s in shape])["anyFalseClaim"] > target:
                    lo = c
                else:
                    hi = c
            return round((lo + hi) / 2, 3)
        rules = {"current (2 at every look)": [2.0] * len(looks)}
        c_live = calibrate(null, looks[:-1], NOMINAL)
        rules[f"live c={c_live}, done patch 2"] = [c_live] * (len(looks) - 1) + [2.0]
        c_all = calibrate(null, looks, NOMINAL)
        rules[f"Pocock c={c_all} at every look"] = [c_all] * len(looks)
        obf = [1 / math.sqrt(f) for f in info]
        c_obf = solve_c(obf)
        rules[f"O'Brien-Fleming c={c_obf}/sqrt(info)"] = [c_obf * s for s in obf]
        first7 = [2.0 if t >= 7 else 99 for t, _ in looks]
        rules["2, but live claims only from day 7"] = first7
        for name, bnd in rules.items():
            r = rate(Z0, bnd)
            for th in (0.5, 0.8, 1.0):
                Z = zmat(paths(looks, 10000, 13, theta=th))
                first = sorted(next((looks[i][0] for i, (z, b) in enumerate(zip(zs, bnd)) if z >= b), 99) for zs in Z)
                r[f"power{th}"] = {"final": round(sum(zs[-1] >= bnd[-1] for zs in Z) / len(Z) * 100, 1),
                                   "medianFirstDay": first[len(first) // 2]}
            r["thresholdPtsAtDay"] = {str(d): round(next(b * s for (t, _), b, s in zip(looks, bnd, sd) if t >= d), 2)
                                      for d in (3, 5, 7, 10, days) if any(t >= d for t, _ in looks)}
            res[f"{key}/{name}"] = r
            print(key, name, r, flush=True)
    json.dump(res, open(os.path.join(out_dir, "seq_designs.json"), "w"), indent=1)


if __name__ == "__main__" and os.environ.get("DESIGNS"):
    designs(OUT)
