"""Deep-dive H9: is Kha'Zix's teammate synergy real? Split-half stability, BH-FDR, archetypes, Kha minus other junglers.

    python3 d2_h9.py <h2 cache dir> <shared pages dir> <deep2 cache dir>

Synergy = Lolalytics build-team d2 (normalised delta: both champions' strength removed), games-weighted per cell
(teammate x lane). SE of a cell ~ 50 / sqrt(games) points. Standard library only.
"""
import json
import math
import os
import statistics as st
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

H2, PAGES, D2 = sys.argv[1:4]
P = list(range(13, 24))
LANES = ["top", "middle", "bottom", "support"]
KHA = 121
# Pre-registered groups (kits, before looking at the numbers)
ARTILLERY = {"Xerath", "Vel'Koz", "Ziggs", "Lux", "Hwei", "Zoe", "Mel"}
HYPER_ADC = {"Vayne", "Twitch", "Kog'Maw", "Jinx", "Aphelios", "Zeri", "Kai'Sa"}
ASSASSINS = [107, 91, 950, 28, 56, 246, 141, 35]   # Rengar, Talon, Naafiri, Evelynn, Nocturne, Qiyana, Kayn, Shaco


def load(p):
    if not os.path.exists(p):
        return None
    with open(p) as f:
        v = json.load(f)
    return None if not v or "error" in v or v.get("status") == 404 else v


champs = load(os.path.join(PAGES, "champions.json"))
NAME = {int(c["key"]): c["name"] for c in champs.values()}
INFO = {int(c["key"]): c for c in champs.values()}


def cells(team, lanes=LANES):
    out = {}
    for lane in lanes:
        for r in (team or {}).get("team", {}).get(lane, []):
            if r[5] > 0:
                out[(lane, r[0])] = (r[3], r[5])
    return out


def pool(dicts):
    acc = {}
    for d in dicts:
        for k, (v, g) in d.items():
            a = acc.setdefault(k, [0.0, 0])
            a[0] += v * g
            a[1] += g
    return {k: (s / g, g) for k, (s, g) in acc.items()}


def corr(x, y, w=None):
    w = w or [1] * len(x)
    sw = sum(w)
    mx = sum(a * c for a, c in zip(x, w)) / sw
    my = sum(b * c for b, c in zip(y, w)) / sw
    sxy = sum(c * (a - mx) * (b - my) for a, b, c in zip(x, y, w))
    return sxy / math.sqrt(sum(c * (a - mx) ** 2 for a, c in zip(x, w)) * sum(c * (b - my) ** 2 for b, c in zip(y, w)))


def se(g):
    return 50 / math.sqrt(g)


KT = {n: cells(load(os.path.join(H2, f"team_16_{n}.json"))) for n in P}
ALL = pool(KT.values())

# 1. split-half stability (odd vs even patches)
print("== 1. split-half: odd patches (16.13, .15 ... .23) vs even (16.14 ... .22)")
odd, even = pool(KT[n] for n in P if n % 2), pool(KT[n] for n in P if not n % 2)
res = {}
for lane in LANES + ["all"]:
    ks = [k for k in odd if k in even and (lane == "all" or k[0] == lane) and min(odd[k][1], even[k][1]) >= 1000]
    x, y = [odd[k][0] for k in ks], [even[k][0] for k in ks]
    # expected r if every cell had zero true synergy: 0; reliability from noise: var_true / (var_true + noise)
    noise = st.mean(se(odd[k][1]) ** 2 + se(even[k][1]) ** 2 for k in ks) / 2
    vt = max(st.pvariance(x + y) - noise, 0)
    r = corr(x, y)
    print(f"  {lane:8s} cells {len(ks):3d}: r {r:+.2f} (unweighted; expected if real spread sd {math.sqrt(vt):.2f}: "
          f"{vt / (vt + noise):+.2f})")
    res[lane] = r
# Braum, Ziggs etc. per half
for nm in ("Braum", "Ziggs", "Xerath", "Vel'Koz", "Soraka", "Vayne", "Twitch"):
    cid = next(c for c, n in NAME.items() if n == nm)
    for lane in ("support", "bottom"):
        k = (lane, cid)
        if k in odd and k in even and min(odd[k][1], even[k][1]) > 1500:
            per = [KT[n][k][0] for n in P if k in KT[n]]
            print(f"  {nm:8s} {lane:7s}: odd {odd[k][0]:+.2f} +- {se(odd[k][1]):.2f}, even {even[k][0]:+.2f} +- "
                  f"{se(even[k][1]):.2f}; negative in {sum(v < 0 for v in per)}/{len(per)} patches")

# 2. BH-FDR over every cell with >= 200 games (pooled 11 patches)
print("\n== 2. Benjamini-Hochberg over all teammate x lane cells (pooled 16.13-16.23, >= 200 games)")
ks = [k for k, (_, g) in ALL.items() if g >= 200]


def pval(z):
    return math.erfc(abs(z) / math.sqrt(2))


ps = sorted(((pval(ALL[k][0] / se(ALL[k][1])), k) for k in ks))
m = len(ps)
for q in (0.05, 0.10):
    kmax = max([i + 1 for i, (p, _) in enumerate(ps) if p <= q * (i + 1) / m] or [0])
    hits = [k for _, k in ps[:kmax]]
    print(f"  q {q:.2f}: {kmax} of {m} cells survive: " + ", ".join(
        f"{NAME[k[1]]} {k[0][:3]} {ALL[k][0]:+.2f} ({ALL[k][1]})" for k in hits))
print(f"  expected false hits at p < 0.05 by chance: {0.05 * m:.0f}; observed p < 0.05: {sum(p < 0.05 for p, _ in ps)}")

# 3. archetypes: pre-registered groups + ddragon features, fitted on odd patches, tested on even
print("\n== 3. archetypes (games-weighted mean d2, odd / even halves)")


def grp_mean(D, lane, pred):
    v = [(D[k][0], D[k][1]) for k in D if k[0] == lane and pred(k[1])]
    g = sum(w for _, w in v)
    return (sum(a * w for a, w in v) / g, 50 / math.sqrt(g), g) if g else (float("nan"), 0, 0)


for lane, nm, pred in (("bottom", "artillery mages", lambda c: NAME.get(c) in ARTILLERY),
                       ("support", "artillery mages", lambda c: NAME.get(c) in ARTILLERY),
                       ("middle", "artillery mages", lambda c: NAME.get(c) in ARTILLERY),
                       ("bottom", "hypercarry ADCs", lambda c: NAME.get(c) in HYPER_ADC),
                       ("bottom", "any Mage-tagged", lambda c: "Mage" in INFO.get(c, {}).get("tags", [])),
                       ("support", "Tank-tagged", lambda c: "Tank" in INFO.get(c, {}).get("tags", [])),
                       ("support", "Mage-tagged", lambda c: "Mage" in INFO.get(c, {}).get("tags", []))):
    o, e, a = grp_mean(odd, lane, pred), grp_mean(even, lane, pred), grp_mean(ALL, lane, pred)
    print(f"  {lane:8s} {nm:16s}: all {a[0]:+.2f} +- {a[1]:.2f} ({a[2]} games); odd {o[0]:+.2f}, even {e[0]:+.2f}")

# 4. Kha minus other junglers (16.21-16.23, same endpoint)
print("\n== 4. Kha'Zix minus other junglers, 16.21-16.23")
ctrl = {}
for f in os.listdir(D2):
    if f.startswith("team_") and f.count("_") == 3:
        cid, n = int(f.split("_")[1]), int(f.split("_")[3].split(".")[0])
        if cid != KHA:
            ctrl.setdefault(cid, []).append(cells(load(os.path.join(D2, f))))
C = {cid: pool(v) for cid, v in ctrl.items() if len(v) == 3}
K3 = pool(KT[n] for n in (21, 22, 23))
print(f"  control junglers: {len(C)}")
rows = []
for k, (v, g) in K3.items():
    others = [(C[c][k][0], C[c][k][1]) for c in C if k in C[c] and C[c][k][1] >= 200]
    if g < 1000 or len(others) < 10:
        continue
    cm = st.mean(o for o, _ in others)
    csd = st.stdev(o for o, _ in others)
    rows.append((k, v, g, cm, csd, (v - cm) / math.sqrt(se(g) ** 2 + csd ** 2 / len(others)), len(others)))
ps = sorted((pval(r[5]), r) for r in rows)
m = len(ps)
kmax = max([i + 1 for i, (p, _) in enumerate(ps) if p <= 0.10 * (i + 1) / m] or [0])
print(f"  cells {m}; BH q 0.10 survivors of 'Kha minus control mean': {kmax}")
for p, r in ps[:8]:
    k, v, g, cm, csd, z, nn = r
    print(f"    {NAME[k[1]]:10s} {k[0]:7s} Kha {v:+.2f} ({g}) vs others {cm:+.2f} (sd {csd:.2f}, n {nn}); z {z:+.2f}, p {p:.4f}")
# Braum winner's-curse check: each jungler's most negative support (>= 3000 games)
worst = []
for cid, D in list(C.items()) + [(KHA, K3)]:
    v = [(D[k][0], k[1]) for k in D if k[0] == "support" and D[k][1] >= 3000]
    if v:
        w = min(v)
        br = D.get(("support", 201))
        worst.append((w[0], NAME.get(cid, cid), NAME[w[1]], br[0] if br else None, br[1] if br else 0))
worst.sort()
kb = K3[("support", 201)]
others_b = [(D[("support", 201)][0], D[("support", 201)][1]) for cid, D in C.items() if ("support", 201) in D]
print(f"  ally Braum 16.21-23: Kha {kb[0]:+.2f} +- {se(kb[1]):.2f} ({kb[1]} games); other junglers mean "
      f"{st.mean(v for v, _ in others_b):+.2f}, sd {st.stdev(v for v, _ in others_b):.2f}, n {len(others_b)}; "
      f"rank of Kha {sorted(v for v, _ in others_b + [kb]).index(kb[0]) + 1} of {len(others_b) + 1}")
print("  each jungler's worst support (>= 3000 games): median "
      f"{st.median(w[0] for w in worst):+.2f}; Kha's worst {next(w for w in worst if w[1] == NAME[KHA])[0]:+.2f}")
for w in worst[:6]:
    print(f"    {w[1]:10s} worst {w[2]:10s} {w[0]:+.2f}; with Braum {w[3]:+.2f}" if w[3] is not None else f"    {w}")
json.dump({"splitR": res}, open(os.environ.get("D2_OUT", "/dev/null"), "w"))

# 5. replication: the survivors, Kha'Zix's own earlier patches 16.13-16.20 (games disjoint from the test)
EARLY = pool(KT[n] for n in range(13, 21))
print("\n== 5. BH q 0.10 survivors, replicated on Kha's 16.13-16.20 games (controls 16.21-16.23)")
same = 0
for p, r in ps[:kmax]:
    k, v, g, cm, csd, z, nn = r
    e = EARLY.get(k)
    if e:
        ze = (e[0] - cm) / math.sqrt(se(e[1]) ** 2 + csd ** 2 / nn)
        same += (e[0] - cm) * (v - cm) > 0
        print(f"  {NAME[k[1]]:12s} {k[0]:7s} 16.21-23 Kha {v:+.2f} vs others {cm:+.2f} | 16.13-20 Kha {e[0]:+.2f} ({e[1]}), "
              f"z {ze:+.2f}")
print(f"  same sign in the earlier patches: {same} of {kmax}")

# 6. archetypes: Kha minus the other junglers (16.21-16.23), z against the between-jungler spread
print("\n== 6. archetype synergy, Kha'Zix vs 32 other junglers (16.21-16.23)")
ARCH = [("bottom", "artillery mages", lambda c: NAME.get(c) in ARTILLERY),
        ("bottom", "hypercarry ADCs", lambda c: NAME.get(c) in HYPER_ADC),
        ("middle", "Assassin-tagged mids", lambda c: "Assassin" in INFO.get(c, {}).get("tags", [])),
        ("middle", "Mage-tagged mids", lambda c: "Mage" in INFO.get(c, {}).get("tags", [])),
        ("support", "Tank-tagged supports", lambda c: "Tank" in INFO.get(c, {}).get("tags", [])),
        ("support", "Mage-tagged supports", lambda c: "Mage" in INFO.get(c, {}).get("tags", []))]
for lane, nm, pred in ARCH:
    def contrast(D):
        a = [(v, g) for (l, c), (v, g) in D.items() if l == lane and pred(c)]
        b = [(v, g) for (l, c), (v, g) in D.items() if l == lane and not pred(c)]
        return sum(v * g for v, g in a) / sum(g for _, g in a) - sum(v * g for v, g in b) / sum(g for _, g in b)
    k = contrast(K3)
    o = [contrast(D) for D in C.values() if D]
    ass = [contrast(C[c]) for c in ASSASSINS if c in C and C[c]]
    print(f"  {nm:22s} ({lane}) vs rest of lane: Kha {k:+.2f}, others {st.mean(o):+.2f} sd {st.stdev(o):.2f} "
          f"(z {(k - st.mean(o)) / st.stdev(o):+.2f}, rank {sorted(o + [k]).index(k) + 1} of {len(o) + 1}); assassins {st.mean(ass):+.2f}")

# 7. is Kha the outlier? population denominator sqrt(se^2 + true between-jungler var), and the same BH run with
# every control jungler as the focal one (how many survivors does an ordinary jungler get?)
print("\n== 7. outlier test (population sd, not SE of the control mean)")


def survivors(focal, pool_):
    out = []
    for k, (v, g) in focal.items():
        oth = [(D[k][0], D[k][1]) for D in pool_ if k in D and D[k][1] >= 200]
        if g < 1000 or len(oth) < 10:
            continue
        cm = st.mean(o for o, _ in oth)
        tv = max(st.pvariance([o for o, _ in oth]) - st.mean(se(gg) ** 2 for _, gg in oth), 0)
        z = (v - cm) / math.sqrt(se(g) ** 2 + tv)
        out.append((pval(z), k, v, cm, z))
    out.sort()
    mm = len(out)
    kk = max([i + 1 for i, (p, *_) in enumerate(out) if p <= 0.10 * (i + 1) / mm] or [0])
    return kk, mm, out


Cl = [D for D in C.values() if D]
kk, mm, outk = survivors(K3, Cl)
print(f"  Kha: {kk} of {mm} cells survive BH q 0.10; top: " + ", ".join(
    f"{NAME[k[1]]} {k[0][:3]} {v:+.2f} vs {cm:+.2f} z {z:+.2f}" for p, k, v, cm, z in outk[:6]))
old_counts = []
for cid, D in C.items():
    if not D:
        continue
    rest = [E for c2, E in C.items() if E and c2 != cid] + [K3]
    old_counts.append((survivors(D, rest)[0], NAME.get(cid, cid)))
old_counts.sort()
print(f"  same test with each other jungler as focal: median {st.median(c for c, _ in old_counts)} survivors, "
      f"max {old_counts[-1]}; Kha {kk}")

# 8. draft advice: absolute synergy cells surviving BH q 0.05 (11 patches), same sign in odd and even halves,
# >= 10k games; top lane left out (split-half r ~0)
print("\n== 8. draft advice cells (BH q 0.05, same sign in both halves, >= 10k games, not top)")
ps_abs = sorted(((pval(ALL[k][0] / se(ALL[k][1])), k) for k in ks))
kq = max([i + 1 for i, (p, _) in enumerate(ps_abs) if p <= 0.05 * (i + 1) / len(ps_abs)] or [0])
adv = [k for _, k in ps_abs[:kq] if k[0] != "top" and ALL[k][1] >= 10000 and k in odd and k in even
       and odd[k][0] * even[k][0] > 0]
for lane in ("middle", "bottom", "support"):
    cs = sorted((k for k in adv if k[0] == lane), key=lambda k: ALL[k][0])
    print(f"  {lane}: " + ", ".join(f"{NAME[k[1]]} {ALL[k][0]:+.1f}+-{1.96 * se(ALL[k][1]):.1f}" for k in cs))
