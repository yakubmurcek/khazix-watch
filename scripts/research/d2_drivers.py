"""Deep-dive H5/H6: hidden drivers of Kha'Zix's unexplained patch-to-patch moves (WR minus Emerald+ average).

    python3 d2_drivers.py <h2 cache dir> <h4 cache dir> <deep2 cache dir> <h2 results.json>

Each driver gives a predicted move per patch from a mix shift: sum over options of (share now - share before) x
(the option's pooled WR minus his pooled WR). Reported against the same yardstick: sd of the predicted moves, corr
with his moves and with round 1's residual, share of the non-noise variance (cov / (var - noise)), leave-one-out.
Standard library only.
"""
import json
import math
import os
import statistics as st
import sys

H2, H4, D2, RES = sys.argv[1:5]
P = list(range(13, 24))
T = P[1:]
KHA = "121"
KEYSTONES = {"8369": "First Strike", "8128": "Dark Harvest", "8230": "Phase Rush", "8112": "Electrocute",
             "8010": "Conqueror", "9923": "Hail of Blades", "8021": "Fleet Footwork", "8005": "Press the Attack"}


def load(p):
    if not os.path.exists(p):
        return None
    with open(p) as f:
        v = json.load(f)
    return None if not v or "error" in v or v.get("status") == 404 else v


res = load(RES)
MOVE = {int(k.split(".")[1]): v[0] for k, v in res["moves"]["d"].items()}
VAR, NOISE = res["moves"]["var"], res["moves"]["noise"]
TRUE = VAR - NOISE
B = {n: load(os.path.join(H2, f"build_16_{n}.json")) for n in P}
B4 = {n: load(os.path.join(H4, f"build_121_16_{n}.json")) for n in P}
BD = {n: load(os.path.join(D2, f"build_121_16_{n}.json")) for n in P}
W = {n: B[n]["header"]["wr"] for n in P}


def corr(x, y):
    mx, my = st.mean(x), st.mean(y)
    d = math.sqrt(sum((a - mx) ** 2 for a in x) * sum((b - my) ** 2 for b in y))
    return sum((a - mx) * (b - my) for a, b in zip(x, y)) / d if d else float("nan")


def cov(x, y):
    mx, my = st.mean(x), st.mean(y)
    return sum((a - mx) * (b - my) for a, b in zip(x, y)) / len(x)


SUMMARY = []
PREDS = {}


def report(name, pred, note=""):
    xs = [pred[n] for n in T]
    ys = [MOVE[n] for n in T]
    share = cov(xs, ys) / TRUE
    loo = [cov([pred[n] for n in T if n != k], [MOVE[n] for n in T if n != k]) / TRUE for k in T]
    print(f"  {name}: per patch " + " ".join(f"{pred[n]:+.2f}" for n in T))
    print(f"    sd {st.pstdev(xs):.3f}; corr with move {corr(xs, ys):+.2f}; share of non-noise variance {share:+.0%} "
          f"(leave-one-out {min(loo):+.0%} .. {max(loo):+.0%}) {note}")
    SUMMARY.append((name, st.pstdev(xs), corr(xs, ys), share, min(loo), max(loo)))
    PREDS[name] = pred
    return pred


def mix_effect(opts):
    """opts: n -> {option: (share 0..1, wr)}. Predicted move from share shifts, option WR pooled over patches."""
    pooled = {}
    for n in P:
        for k, (s, w) in opts[n].items():
            if s <= 0:
                continue
            a = pooled.setdefault(k, [0.0, 0.0])
            a[0] += s * w
            a[1] += s
    pw = {k: a[0] / a[1] for k, a in pooled.items() if a[1] > 0}
    overall = st.mean(sum(s * pw.get(k, 0) for k, (s, _) in opts[n].items() if k in pw) / max(sum(s for k, (s, _) in opts[n].items() if k in pw), 1e-9)
                      for n in P)
    pred = {}
    for b in T:
        a = b - 1
        ks = (set(opts[a]) | set(opts[b])) & set(pw)
        pred[b] = sum((opts[b].get(k, (0, 0))[0] - opts[a].get(k, (0, 0))[0]) * (pw[k] - overall) for k in ks)
    return pred, pw


print(f"his moves: sd {math.sqrt(VAR):.3f}, noise sd {math.sqrt(NOISE):.3f}, non-noise sd {math.sqrt(TRUE):.3f}")
print("yardstick: a driver can explain at most (its sd / non-noise sd) of the non-noise sd; share = cov / non-noise var\n")

# 0. lane (flex picks)
print("== flex picks: jungle share of his games " + ", ".join(
    f"{load(os.path.join(H2, f'tl_jungle_16_{n}.json'))['rows'][KHA]['pctLane']:.1f}" for n in P))

# 1. keystone mix (pre-game choice: no survivorship)
print("\n== keystone mix")
opts = {}
for n in P:
    s = B[n]["runes"]["stats"]
    o = {}
    for k in KEYSTONES:
        if k in s and s[k][0][2] > 0:
            o[k] = (s[k][0][0] / 100, s[k][0][1])
    opts[n] = o
print("  shares %: " + "; ".join(f"16.{n} " + " ".join(f"{KEYSTONES[k][:5]} {opts[n][k][0] * 100:.0f}"
                                                       for k in ("8369", "8128", "8230") if k in opts[n]) for n in P))
pred_k, pw = mix_effect(opts)
print("  pooled WR: " + ", ".join(f"{KEYSTONES[k]} {v:.2f}" for k, v in sorted(pw.items(), key=lambda kv: -opts[23].get(kv[0], (0, 0))[0])[:4]))
report("keystone mix", pred_k)

# 2. summoner spells and starting item (pre-game)
print("\n== summoner spells (Flash+Smite vs Ghost+Smite ...)")
opts = {n: {r[0]: (r[2] / 100, r[1]) for r in B[n]["spells"] if r[3] >= 100} for n in P}
report("spell mix", mix_effect(opts)[0])
print("\n== starting item (pet)")
PETS = {1101, 1102, 1103}
opts = {n: {r[0]: (r[2] / 100, r[1]) for r in B[n]["startItem"] if r[0] in PETS} for n in P}
print("  pet shares %: " + "; ".join(f"16.{n} " + "/".join(f"{opts[n].get(k, (0, 0))[0] * 100:.0f}" for k in (1101, 1102, 1103)) for n in P))
report("pet mix", mix_effect(opts)[0], "(1101 red / 1102 blue / 1103 green)")

# 3. first item (item1: completed first, less survivorship than 'popular items')
print("\n== first completed item")
if all(B4.values()):
    opts = {n: {r[0]: (r[2] / 100, r[1]) for r in B4[n]["item1"] if r[3] >= 300} for n in P}
    print("  top-3 shares %: " + "; ".join(f"16.{n} " + " ".join(f"{k}:{v[0] * 100:.0f}" for k, v in sorted(
        opts[n].items(), key=lambda kv: -kv[1][0])[:3]) for n in P))
    report("first-item mix", mix_effect(opts)[0], "(selection caveat: richer games finish items differently)")
    # skill max order
    opts = {n: {r[0]: (r[2] / 100, r[1]) for r in B4[n]["skillOrder"] if r[3] >= 300} for n in P}
    report("skill-max mix", mix_effect(opts)[0])

# 4. rank mix inside Emerald+ (emerald / diamond / master+ tier lists)
print("\n== rank mix inside Emerald+")
opts = {}
for n in P:
    o = {}
    tot = 0
    for t in ("emerald", "diamond", "master_plus"):
        tl = load(os.path.join(H2, f"tl_{t}_16_{n}.json"))
        r = tl["rows"].get(KHA)
        o[t] = [r["games"], r["wr"] - tl["avg"] + 50]
        tot += r["games"]
    opts[n] = {t: (g / tot, w) for t, (g, w) in o.items()}
print("  diamond+ share %: " + ", ".join(f"{(1 - opts[n]['emerald'][0]) * 100:.1f}" for n in P))
report("rank mix", mix_effect(opts)[0])

# 5. game-length mix: patch-wide bucket shares (5 big junglers summed) x his pooled bucket profile
print("\n== game-length mix (buckets 0-15, 15-20, 20-25, 25-30, 30-35, 35-40, 40+ min)")
BIG5 = [64, 234, 104, 141, 59]
pw_ok = all(BD[n] and BD[n].get("time") for n in P) and all(
    load(os.path.join(D2, f"build_{c}_16_{n}.json")) for c in BIG5 for n in P)
if pw_ok:
    share = {}
    for n in P:
        tot = {str(b): 0 for b in range(1, 8)}
        for c in BIG5:
            d = load(os.path.join(D2, f"build_{c}_16_{n}.json"))
            for b, v in d["time"].items():
                tot[b] += v
        s = sum(tot.values())
        share[n] = {b: v / s for b, v in tot.items()}
    kt = {b: sum(BD[n]["time"][b] for n in P) for b in share[P[0]]}
    kw = {b: sum(BD[n]["timeWin"][b] for n in P) for b in share[P[0]]}
    prof = {b: kw[b] / kt[b] * 100 for b in kt}
    over = sum(kw.values()) / sum(kt.values()) * 100
    print("  his pooled WR by bucket: " + ", ".join(f"{prof[b]:.1f}" for b in sorted(prof)) + f" (overall {over:.2f})")
    print("  patch-wide share of games >= 30 min %: " + ", ".join(
        f"{(share[n]['5'] + share[n]['6'] + share[n]['7']) * 100:.1f}" for n in P))
    pred = {b: sum((share[b][k] - share[b - 1][k]) * (prof[k] - over) for k in prof) for b in T}
    report("game-length mix (patch-wide)", pred)
    # his own mix (endogenous, for comparison)
    own = {n: {b: BD[n]["time"][b] / sum(BD[n]["time"].values()) for b in prof} for n in P}
    pred2 = {b: sum((own[b][k] - own[b - 1][k]) * (prof[k] - over) for k in prof) for b in T}
    print("  (his own game-length mix instead, endogenous: sd "
          f"{st.pstdev([pred2[n] for n in T]):.3f}, corr with move {corr([pred2[n] for n in T], [MOVE[n] for n in T]):+.2f})")
    print("  corr(patch-wide 30+ min share, his own 30+ min share) "
          f"{corr([sum(share[n][k] for k in '567') for n in P], [sum(own[n][k] for k in '567') for n in P]):+.2f}")
else:
    print("  (game-length pages not cached yet)")

# 6. region mix: jungle tier lists per region; baseline = games-weighted WR of all junglers in that region
print("\n== region mix (kr, euw, na, eune, br, vn, rest = all minus these)")
REG = ["kr", "euw", "na", "eune", "br", "vn"]
if all(load(os.path.join(D2, f"tl_{r}_16_{n}.json")) for r in REG for n in P):
    opts, rel_by = {}, {}
    for n in P:
        tla = load(os.path.join(H2, f"tl_jungle_16_{n}.json"))
        acc = {}
        rest_g = {c: r["games"] for c, r in tla["rows"].items()}
        rest_w = {c: r["games"] * r["wr"] / 100 for c, r in tla["rows"].items()}
        for reg in REG:
            tl = load(os.path.join(D2, f"tl_{reg}_16_{n}.json"))
            g = sum(r["games"] for r in tl["rows"].values())
            w = sum(r["games"] * r["wr"] / 100 for r in tl["rows"].values())
            k = tl["rows"][KHA]
            acc[reg] = (k["games"], k["wr"] - w / g * 100)
            for c, r in tl["rows"].items():
                if c in rest_g:
                    rest_g[c] -= r["games"]
                    rest_w[c] -= r["games"] * r["wr"] / 100
        g, w = sum(v for v in rest_g.values() if v > 0), sum(rest_w[c] for c, v in rest_g.items() if v > 0)
        acc["rest"] = (rest_g[KHA], rest_w[KHA] / rest_g[KHA] * 100 - w / g * 100)
        tot = sum(v[0] for v in acc.values())
        opts[n] = {r: (v[0] / tot, v[1] + 50) for r, v in acc.items()}
    print("  his share %: " + "; ".join(f"16.{n} " + " ".join(f"{r} {opts[n][r][0] * 100:.0f}" for r in REG + ['rest'])
                                        for n in (13, 18, 23)))
    print("  his WR vs region's jungle average, pooled: " + ", ".join(
        f"{r} {st.mean(opts[n][r][1] for n in P) - 50:+.2f}" for r in REG + ["rest"]))
    report("region mix", mix_effect(opts)[0])
    # within-region: does one region carry his moves?
    for r in REG + ["rest"]:
        d = [opts[b][r][1] - opts[b - 1][r][1] for b in T]
        print(f"    within {r:5s}: moves sd {st.pstdev(d):.2f}, corr with his move {corr(d, [MOVE[n] for n in T]):+.2f}")
else:
    print("  (region pages not cached yet)")

print("\n== summary (sd, corr with move, share of non-noise variance, leave-one-out range)")
for s in SUMMARY:
    print(f"  {s[0]:30s} sd {s[1]:.3f}  r {s[2]:+.2f}  share {s[3]:+.0%}  LOO {s[4]:+.0%}..{s[5]:+.0%}")
# all reported mix drivers together (his own game-length mix is not one: endogenous)
tot = {n: sum(p[n] for p in PREDS.values()) for n in T}
xs, ys = [tot[n] for n in T], [MOVE[n] for n in T]
print(f"  ALL drivers summed: sd {st.pstdev(xs):.3f}, r {corr(xs, ys):+.2f}, share {cov(xs, ys) / TRUE:+.0%}; "
      f"cumulative 16.13 -> 16.23 {sum(xs):+.2f} pts (his actual {sum(ys):+.2f})")
for name, p in PREDS.items():
    print(f"    cumulative {name}: {sum(p[n] for n in T):+.2f}")
