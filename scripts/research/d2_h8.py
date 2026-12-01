"""Deep-dive H8: do nerfs hit high ranks harder because of the champion (skill curve) or because of the nerf
(what Riot targeted, what was cut)? Plus a per-rank forecast of a future Kha'Zix nerf. Cache only, no requests.

    python3 d2_h8.py <h2 cache dir> <shared pages dir>

Effect of a change at patch n = (WR - rank average) at n minus at n-2, minus the same for champions unchanged at
n-1 and n. Champion traits (skill gap, which audience was over Riot's line) are read at n-1, so their sampling
noise is independent of the effect (disjoint games). Standard library only.
"""
import json
import math
import os
import re
import statistics as st
import sys

H2, PAGES = sys.argv[1:3]
P = list(range(13, 24))
TIERS = ["iron", "bronze", "silver", "gold", "platinum", "emerald", "diamond", "master_plus"]
GR = {"low": TIERS[:4], "high": TIERS[4:7], "elite": TIERS[7:]}   # Iron-Gold / Plat-Diamond / Master+
KHA = "121"


def load(d, name):
    p = os.path.join(d, name)
    if not os.path.exists(p):
        return None
    with open(p) as f:
        v = json.load(f)
    return None if not v or "error" in v else v


RT = {(t, n): load(H2, f"tl_{t}_16_{n}.json") for t in TIERS for n in P}
NOTES = {n: load(PAGES, f"notes_26_{n}.json") for n in P}
champs = load(PAGES, "champions.json")
NAME = {c["key"]: c["name"] for c in champs.values()}
CID = {c["name"]: c["key"] for c in champs.values()}
CID.update({"Nunu & Willump": "20", "Wukong": "62"})


def se(p, n):
    return math.sqrt(max(p, 1) * max(100 - p, 1) / n) if n else 99.0


def rel(n, c, tiers):
    """Games-weighted WR vs each tier's average over tiers, its SE, games, lane. None if lanes differ / few games."""
    num = den = var = 0.0
    lane = None
    for t in tiers:
        tl = RT.get((t, n))
        r = tl and tl["rows"].get(c)
        if not r or not r.get("games"):
            continue
        if lane and r.get("lane") != lane:
            return None
        lane = r.get("lane")
        num += r["games"] * (r["wr"] - tl["avg"])
        den += r["games"]
        var += r["games"] ** 2 * se(r["wr"], r["games"]) ** 2
    if den < 300:
        return None
    return num / den, math.sqrt(var) / den, den, lane


def pick(n, c, tiers):
    v = [RT[(t, n)]["rows"][c]["pr"] for t in tiers if RT.get((t, n)) and c in RT[(t, n)]["rows"]]
    return st.mean(v) if v else None


def changed(n):
    out = {}
    for e in (NOTES.get(n) or {}).get("champions", []):
        c = CID.get(e["name"])
        if c:
            out[c] = e
    return out


def kind(e):
    """What a change cut: 'stats' (base stats only), 'damage' (damage / ratios only), 'utility' (cooldown, cost,
    CC, range, speed, durations only) or 'mixed'."""
    k = set()
    for ch in e.get("changes", []):
        if (ch.get("ability") or "").lower().startswith(("stats", "base stat")):
            k.add("stats")
            continue
        for d in ch.get("details", []):
            dl = d.lower()
            if re.search(r"damage|ratio|\bad\b|\bap\b|bonus attack damage|ability power|heal|shield", dl):
                k.add("damage")
            elif re.search(r"cooldown|cost|mana|energy|duration|range|speed|stun|slow|root|knock|width|radius", dl):
                k.add("utility")
            else:
                k.add("other")
    k.discard("other") if len(k) > 1 else None
    return k.pop() if len(k) == 1 else "mixed"


def ols(xs, ys):
    mx, my = st.mean(xs), st.mean(ys)
    sxx = sum((x - mx) ** 2 for x in xs)
    b = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sxx
    a = my - b * mx
    res = [y - a - b * x for x, y in zip(xs, ys)]
    s2 = sum(r * r for r in res) / (len(xs) - 2)
    return a, b, math.sqrt(s2 / sxx), math.sqrt(s2), mx, sxx


def corr(x, y):
    mx, my = st.mean(x), st.mean(y)
    return sum((a - mx) * (b - my) for a, b in zip(x, y)) / math.sqrt(
        sum((a - mx) ** 2 for a in x) * sum((b - my) ** 2 for b in y))


def r_ci(r, n):
    z, s = math.atanh(r), 1 / math.sqrt(n - 3)
    return math.tanh(z - 1.96 * s), math.tanh(z + 1.96 * s)


# ------------------------------------------------------------------ events
EV = []
for b in P:
    a, m = b - 2, b - 1
    if a < P[0]:
        continue
    ch_b, ch_m = changed(b), changed(m)
    allc = set().union(*[(RT.get((t, b)) or {}).get("rows", {}).keys() for t in TIERS])
    base = {g: [] for g in list(GR) + TIERS}
    cur = []
    for c in allc:
        if c in ch_m:
            continue
        rr = {}
        for g in list(GR) + [[t] for t in TIERS]:
            key = g if isinstance(g, str) else g[0]
            tiers = GR[g] if isinstance(g, str) else g
            x, y = rel(a, c, tiers), rel(b, c, tiers)
            rr[key] = (y[0] - x[0], math.hypot(x[1], y[1])) if x and y and x[3] == y[3] else None
        if any(rr[g] is None for g in GR):
            continue
        if c in ch_b:
            cur.append((c, rr))
        else:
            for k, v in rr.items():
                if v:
                    base[k].append(v[0])
    bm = {k: st.mean(v) for k, v in base.items()}
    for c, rr in cur:
        e = ch_b[c]
        if e["type"] not in ("buff", "nerf"):
            continue
        tr = {g: rel(m, c, GR[g]) for g in GR}
        if any(v is None for v in tr.values()):
            continue
        pa = {g: pick(a, c, GR[g]) for g in GR}
        pb = {g: pick(b, c, GR[g]) for g in GR}
        EV.append({"patch": b, "cid": c, "name": NAME.get(c, c), "type": e["type"], "kind": kind(e),
                   "eff": {k: (v[0] - bm[k], v[1]) for k, v in rr.items() if v},
                   "slope": tr["high"][0] - tr["low"][0],            # skill gap at n-1 (Plat-Dia minus Iron-Gold)
                   "slopeE": tr["elite"][0] - tr["low"][0],
                   "trig": {g: tr[g][0] for g in GR},
                   "dpick": {g: math.log(pb[g] / pa[g]) if pa[g] and pb[g] else None for g in GR}})

out = {}
for t in ("nerf", "buff"):
    ev = [e for e in EV if e["type"] == t]
    hl = [e["eff"]["elite"][0] - e["eff"]["low"][0] for e in ev]
    hh = [e["eff"]["high"][0] - e["eff"]["low"][0] for e in ev]
    print(f"\n== {t}s (baseline n-2, champions changed at n-1 left out): n {len(ev)}, champions {len({e['cid'] for e in ev})}")
    for g in GR:
        xs = [e["eff"][g][0] for e in ev]
        print(f"  {g:5s} {st.mean(xs):+.2f} +- {st.stdev(xs) / math.sqrt(len(xs)):.2f}")
    print(f"  Master+ minus Iron-Gold {st.mean(hl):+.2f} +- {st.stdev(hl) / math.sqrt(len(hl)):.2f}; "
          f"Plat-Dia minus Iron-Gold {st.mean(hh):+.2f} +- {st.stdev(hh) / math.sqrt(len(hh)):.2f}")
    # A. champion property: skill gap at n-1 vs (Plat-Dia - Iron-Gold) effect
    sl = [e["slope"] for e in ev]
    r = corr(sl, hh)
    a_, b_, sb, _, _, _ = ols(sl, hh)
    print(f"  A champion skill gap at n-1 (sd {st.stdev(sl):.2f}) vs high-low effect: r {r:+.2f} CI "
          f"({r_ci(r, len(ev))[0]:+.2f}, {r_ci(r, len(ev))[1]:+.2f}); slope {b_:+.3f} +- {sb:.3f} per pt of gap")
    # B. which audience was most over Riot's line at n-1 (largest WR vs rank average)
    for g in GR:
        sub = [e for e in ev if max(e["trig"], key=e["trig"].get) == g]
        if len(sub) >= 3:
            v = [e["eff"]["elite"][0] - e["eff"]["low"][0] for e in sub]
            v2 = [e["eff"]["high"][0] - e["eff"]["low"][0] for e in sub]
            print(f"  B strongest at n-1 in {g:5s}: n {len(sub):2d}, Master+ minus Iron-Gold {st.mean(v):+.2f} "
                  f"+- {st.stdev(v) / math.sqrt(len(v)):.2f}, Plat-Dia minus Iron-Gold {st.mean(v2):+.2f} "
                  f"+- {st.stdev(v2) / math.sqrt(len(v2)):.2f}")
    # C. what was cut
    for k in ("stats", "damage", "utility", "mixed"):
        sub = [e["eff"]["high"][0] - e["eff"]["low"][0] for e in ev if e["kind"] == k]
        if len(sub) >= 3:
            print(f"  C {k:8s} n {len(sub):2d}: Plat-Dia minus Iron-Gold {st.mean(sub):+.2f} +- {st.stdev(sub) / math.sqrt(len(sub)):.2f}")
    # D. who stops playing it: pick change by group
    line = []
    for g in GR:
        v = [e["dpick"][g] for e in ev if e["dpick"][g] is not None]
        line.append(f"{g} x{math.exp(st.mean(v)):.2f}")
    dd = [e["dpick"]["elite"] - e["dpick"]["low"] for e in ev if e["dpick"]["elite"] is not None and e["dpick"]["low"] is not None]
    print(f"  D pick change n-2 -> n: {', '.join(line)}; Master+ vs Iron-Gold log diff {st.mean(dd):+.3f} +- "
          f"{st.stdev(dd) / math.sqrt(len(dd)):.3f}")
    # E. same champion twice: is the high-low effect a champion trait? (repeat events)
    per = {}
    for e, v in zip(ev, hh):
        per.setdefault(e["cid"], []).append(v)
    rep = [v for v in per.values() if len(v) >= 2]
    if len(rep) >= 4:
        between = st.pvariance([st.mean(v) for v in rep])
        within = st.mean(st.pvariance(v) for v in rep)
        pairs = [(v[0], v[1]) for v in rep]
        rr = corr([x for x, _ in pairs], [y for _, y in pairs])
        print(f"  E champions with 2+ {t}s: {len(rep)}; corr(1st, 2nd high-low effect) {rr:+.2f}; "
              f"within-champion var {within:.2f} vs between {between:.2f}")
    out[t] = ev

# buff vs nerf of the same champion
nb = {}
for e in EV:
    nb.setdefault(e["cid"], {}).setdefault(e["type"], []).append(e["eff"]["high"][0] - e["eff"]["low"][0])
both = [(st.mean(v["buff"]), st.mean(v["nerf"])) for v in nb.values() if "buff" in v and "nerf" in v]
if len(both) >= 4:
    r = corr([x for x, _ in both], [y for _, y in both])
    print(f"\n  champions with both a buff and a nerf: {len(both)}; corr(buff high-low, nerf high-low) {r:+.2f} "
          "(elasticity -> negative: a champion whose high ranks gain more from buffs also lose more from nerfs)")

# placebo: unchanged champions, same design: does skill gap at n-1 predict their high-low drift n-2 -> n?
ux, uy = [], []
for b in P:
    a, m = b - 2, b - 1
    if a < P[0]:
        continue
    chg = set(changed(b)) | set(changed(m))
    for c in set().union(*[(RT.get((t, b)) or {}).get("rows", {}).keys() for t in TIERS]) - chg:
        x = [rel(k, c, GR[g]) for k in (a, m, b) for g in ("low", "high")]
        if all(x) and len({v[3] for v in x}) == 1:
            ux.append(x[3][0] - x[2][0])
            uy.append((x[5][0] - x[4][0]) - (x[1][0] - x[0][0]))
r = corr(ux, uy)
print(f"  placebo, unchanged champion-patches n {len(ux)}: corr(skill gap at n-1, high-low drift n-2 -> n) {r:+.3f}")

# ------------------------------------------------------------------ Kha forecast
print("\n== Kha'Zix nerf forecast per tier (WR vs that tier's average, pts)")
nerfs = out["nerf"]
ks = []
for n in P:
    lo, hi = rel(n, KHA, GR["low"]), rel(n, KHA, GR["high"])
    if lo and hi:
        ks.append(hi[0] - lo[0])
kslope = st.mean(ks[-3:])
print(f"  his skill gap (Plat-Dia minus Iron-Gold) last 3 patches {kslope:+.2f} (all 11: {st.mean(ks):+.2f}); "
      f"nerfed champions' gap at n-1: mean {st.mean(e['slope'] for e in nerfs):+.2f}, "
      f"pct below his {sum(e['slope'] < kslope for e in nerfs) / len(nerfs):.0%}")
fc = {}
for t in TIERS + list(GR):
    pts = [(e["slope"], e["eff"][t][0]) for e in nerfs if t in e["eff"]]
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    a_, b_, sb, s, mx, sxx = ols(xs, ys)
    pred = a_ + b_ * kslope
    se_mean = s * math.sqrt(1 / len(xs) + (kslope - mx) ** 2 / sxx)
    fc[t] = (st.mean(ys), pred, se_mean, s, b_, sb)
    print(f"  {t:12s} avg nerf {st.mean(ys):+.2f}; for his skill gap {pred:+.2f} +- {1.96 * se_mean:.2f} (95% of the mean),"
          f" one nerf varies +- {1.96 * s:.2f}; slope {b_:+.3f} +- {sb:.3f}")
json.dump({"events": EV, "forecast": fc, "khaSlope": kslope}, open(os.environ.get("D2_OUT", "/dev/null"), "w"), default=str)
