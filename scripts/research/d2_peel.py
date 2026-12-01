"""Deep-dive H-isolation: do peel supports hurt Kha'Zix more than other junglers? Why is ally Braum bad for him?

    python3 d2_peel.py <h2 cache dir> <shared pages dir> <deep2 cache dir>

Matchup / synergy = Lolalytics d2 (both champions' strength removed), Emerald+, 16.21-16.23 pooled for every
jungler (Kha'Zix too, same patches). Index of a support set for jungler J = games-weighted d2 vs the set minus
games-weighted d2 vs every other support. Sets fixed from kits before looking at numbers. Standard library only.
"""
import json
import math
import os
import random
import statistics as st
import sys

H2, PAGES, D2 = sys.argv[1:4]
PATCHES = (21, 22, 23)
KHA = 121
PEEL = {201, 44, 117, 40, 902, 888}        # Braum, Taric, Lulu, Janna, Milio, Renata Glasc
ENGAGE = {12, 89, 111, 526, 497}           # Alistar, Leona, Nautilus, Rell, Rakan
ASSASSINS = {107, 91, 950, 28, 56, 246, 141, 35}   # Rengar, Talon, Naafiri, Evelynn, Nocturne, Qiyana, Kayn, Shaco
AD_BRUISER_TANK = {64, 234, 59, 104, 254, 120, 11, 31, 876, 233, 102, 5, 200, 19, 203, 154}
random.seed(7)


def load(p):
    if not os.path.exists(p):
        return None
    with open(p) as f:
        v = json.load(f)
    return None if not v or "error" in v or v.get("status") == 404 else v


champs = load(os.path.join(PAGES, "champions.json"))
NAME = {int(c["key"]): c["name"] for c in champs.values()}
INFO = {int(c["key"]): c for c in champs.values()}


def pool(rowsets):
    acc = {}
    for rows in rowsets:
        for r in rows:
            if r[5] > 0:
                a = acc.setdefault(r[0], [0.0, 0])
                a[0] += r[3] * r[5]
                a[1] += r[5]
    return {c: (s / g, g) for c, (s, g) in acc.items()}


def enemy(cid, lane):
    bs = [load(os.path.join(D2, f"build_{cid}_16_{n}.json")) for n in PATCHES]  # Kha'Zix too: same fetch
    if not all(bs):
        return None
    return pool(b["enemy"].get(lane, []) for b in bs)


def ally(cid, lane, tier=None):
    if cid == KHA and tier:
        ts = [load(os.path.join(D2, f"team_121_{tier}_16_{n}.json")) for n in PATCHES]
    elif cid == KHA:
        ts = [load(os.path.join(H2, f"team_16_{n}.json")) for n in PATCHES]
    else:
        ts = [load(os.path.join(D2, f"team_{cid}_16_{n}.json")) for n in PATCHES]
    if not all(ts):
        return None
    return pool(t["team"].get(lane, []) for t in ts)


def index(D, group, min_games=300):
    a = [(v, g) for c, (v, g) in D.items() if c in group and g >= min_games]
    b = [(v, g) for c, (v, g) in D.items() if c not in group and g >= min_games]
    ga, gb = sum(g for _, g in a), sum(g for _, g in b)
    if not ga or not gb:
        return None
    ma, mb = sum(v * g for v, g in a) / ga, sum(v * g for v, g in b) / gb
    return ma - mb, math.sqrt(2500 / ga + 2500 / gb), ga


def corr(x, y):
    mx, my = st.mean(x), st.mean(y)
    return sum((a - mx) * (b - my) for a, b in zip(x, y)) / math.sqrt(
        sum((a - mx) ** 2 for a in x) * sum((b - my) ** 2 for b in y))


JUNGLERS = sorted({int(f.split("_")[1]) for f in os.listdir(D2) if f.startswith("build_") and f.endswith("_16_23.json")}
                  - {KHA})
EN = {j: enemy(j, "support") for j in JUNGLERS + [KHA]}
AL = {j: ally(j, "support") for j in JUNGLERS + [KHA]}
EN = {j: v for j, v in EN.items() if v}
AL = {j: v for j, v in AL.items() if v}
print(f"junglers with enemy data {len(EN) - 1} (+ Kha), with ally data {len(AL) - 1} (+ Kha); patches 16.21-16.23")


def compare(D, group, label):
    idx = {j: index(D[j], group) for j in D}
    idx = {j: v for j, v in idx.items() if v}
    others = [v[0] for j, v in idx.items() if j != KHA]
    k = idx[KHA]
    ass = [idx[j][0] for j in idx if j in ASSASSINS]
    rest = [idx[j][0] for j in idx if j in AD_BRUISER_TANK]
    order = sorted(idx, key=lambda j: idx[j][0])
    z = (k[0] - st.mean(others)) / st.stdev(others)
    print(f"  {label}: Kha {k[0]:+.2f} +- {k[1]:.2f}; other junglers mean {st.mean(others):+.2f} sd {st.stdev(others):.2f} "
          f"(n {len(others)}); Kha rank {order.index(KHA) + 1} of {len(order)} (1 = hurt most), z {z:+.2f}")
    print(f"     assassins {st.mean(ass):+.2f} (n {len(ass)}: " + ", ".join(f"{NAME[j]} {idx[j][0]:+.2f}" for j in idx if j in ASSASSINS)
          + f"); fighters/tanks/skirmishers {st.mean(rest):+.2f} (n {len(rest)})")
    print("     most hurt: " + ", ".join(f"{NAME[j]} {idx[j][0]:+.2f}" for j in order[:5]) +
          "; least: " + ", ".join(f"{NAME[j]} {idx[j][0]:+.2f}" for j in order[-3:]))
    return idx


def placebo(D, group, label, reps=2000):
    """Kha minus other junglers' mean for random support sets of the same size, drawn from common supports."""
    common = [c for c in D[KHA] if D[KHA][c][1] >= 2000 and sum(c in D[j] for j in D) >= len(D) - 2]
    real = None
    out = []
    for i in range(reps + 1):
        s = group if i == 0 else set(random.sample(common, len(group)))
        idx = [index(D[j], s) for j in D]
        if any(v is None for v in idx):
            continue
        k = index(D[KHA], s)[0]
        o = st.mean(index(D[j], s)[0] for j in D if j != KHA)
        if i == 0:
            real = k - o
        else:
            out.append(k - o)
    pct = sum(x <= real for x in out) / len(out)
    print(f"  placebo {label}: Kha minus others {real:+.2f}; random {len(group)}-support sets: sd {st.stdev(out):.2f}, "
          f"share at least as negative {pct:.1%} (n {len(out)})")


print("\n== 1. enemy support sets (does a peel support on the other team hurt him more?)")
ie = compare(EN, PEEL, "enemy PEEL (Braum Taric Lulu Janna Milio Renata)")
compare(EN, ENGAGE, "enemy ENGAGE (Alistar Leona Nautilus Rell Rakan)")
placebo(EN, PEEL, "enemy peel")
placebo(EN, ENGAGE, "enemy engage")
print("  per peel support, enemy side: " + "; ".join(
    f"{NAME[s]} Kha {EN[KHA][s][0]:+.2f} ({EN[KHA][s][1]}) others {st.mean(EN[j][s][0] for j in EN if j != KHA and s in EN[j]):+.2f}"
    for s in sorted(PEEL) if s in EN[KHA]))

print("\n== 2. ally support sets")
compare(AL, PEEL, "ally PEEL")
compare(AL, ENGAGE, "ally ENGAGE")
placebo(AL, PEEL, "ally peel")
placebo(AL, ENGAGE, "ally engage")
print("  per peel support, ally side: " + "; ".join(
    f"{NAME[s]} Kha {AL[KHA][s][0]:+.2f} ({AL[KHA][s][1]}) others {st.mean(AL[j][s][0] for j in AL if j != KHA and s in AL[j]):+.2f}"
    for s in sorted(PEEL) if s in AL[KHA]))

print("\n== 3. out-of-sample 'anti-assassin' index per enemy support / bot laner (built WITHOUT Kha)")
for lane in ("support", "bottom"):
    ED = {j: enemy(j, lane) for j in list(EN)}
    ass = [j for j in ED if j in ASSASSINS]
    oth = [j for j in ED if j in AD_BRUISER_TANK]
    xs, ys, names = [], [], []
    for s, (v, g) in ED[KHA].items():
        if g < 1500:
            continue
        a = [ED[j][s][0] for j in ass if s in ED[j] and ED[j][s][1] >= 300]
        o = [ED[j][s][0] for j in oth if s in ED[j] and ED[j][s][1] >= 300]
        allj = [ED[j][s][0] for j in ED if j != KHA and s in ED[j] and ED[j][s][1] >= 300]
        if len(a) >= 5 and len(o) >= 8:
            xs.append(st.mean(a) - st.mean(o))
            ys.append(v - st.mean(allj))
            names.append(NAME[s])
    r = corr(xs, ys)
    z = math.atanh(r) * math.sqrt(len(xs) - 3)
    print(f"  enemy {lane}: corr(other assassins' edge vs this champion, Kha's edge vs it) {r:+.2f} (n {len(xs)}, z {z:+.1f}); "
          f"sd of assassin index {st.stdev(xs):.2f}")
    pairs = sorted(zip(xs, ys, names))
    print("    worst for assassins: " + ", ".join(f"{n} {x:+.2f} (Kha {y:+.2f})" for x, y, n in pairs[:5]))
    print("    best for assassins: " + ", ".join(f"{n} {x:+.2f} (Kha {y:+.2f})" for x, y, n in pairs[-4:]))

print("\n== 4. ally Braum: explanations")
br = AL[KHA][201]
others = sorted((AL[j][201][0], NAME[j]) for j in AL if j != KHA and 201 in AL[j])
print(f"  Kha with ally Braum 16.21-23 {br[0]:+.2f} +- {50 / math.sqrt(br[1]):.2f} ({br[1]}); others: "
      + ", ".join(f"{n} {v:+.2f}" for v, n in others[:6]) + f" ... median {st.median(v for v, _ in others):+.2f}")
# a. rank mix
line = []
for tier in ("silver", "gold", "platinum", "emerald", "diamond_plus", "master_plus", "1trick"):
    d = ally(KHA, "support", tier)
    if d and 201 in d:
        line.append(f"{tier} {d[201][0]:+.2f} +- {50 / math.sqrt(d[201][1]):.2f} ({d[201][1]})")
print("  a. by rank (Kha's own build-team at that tier): " + "; ".join(line))
# b. bot-lane pairing: Braum's ADCs x Kha's ADC synergy (11 patches pooled)
KB = pool((load(os.path.join(H2, f"team_16_{n}.json")) or {"team": {}})["team"].get("bottom", []) for n in range(13, 24))
KS = pool((load(os.path.join(H2, f"team_16_{n}.json")) or {"team": {}})["team"].get("support", []) for n in range(13, 24))
tot = sum(g for _, g in KB.values())
base = sum(v * g for v, g in KB.values()) / tot
pred = {}
for f in os.listdir(D2):
    if f.startswith("steam_") and f.endswith("_16_23.json"):
        sid = int(f.split("_")[1])
        t = load(os.path.join(D2, f))
        if not t:
            continue
        rows = [r for r in t["team"].get("bottom", []) if r[0] in KB and r[5] > 0]
        g = sum(r[5] for r in rows)
        pred[sid] = sum(r[5] * KB[r[0]][0] for r in rows) / g - base
        if sid == 201:
            top = sorted(rows, key=lambda r: -r[5])[:6]
            print("  b. Braum's ADCs (share of his games, Kha's synergy with that ADC): " + ", ".join(
                f"{NAME[r[0]]} {r[4]:.0f}% {KB[r[0]][0]:+.2f}" for r in top))
xs = [pred[s] for s in pred if s in KS and KS[s][1] >= 5000]
ys = [KS[s][0] for s in pred if s in KS and KS[s][1] >= 5000]
print(f"     predicted from pairing: Braum {pred[201]:+.2f} (supports range {min(pred.values()):+.2f} .. {max(pred.values()):+.2f}); "
      f"across {len(xs)} supports corr(pairing-predicted, actual Kha synergy) {corr(xs, ys):+.2f}")
srt = sorted(pred.items(), key=lambda kv: kv[1])
print("     most hypercarry-paired: " + ", ".join(f"{NAME[s]} {v:+.2f}" for s, v in srt[:5]))
# c. damage-type residual among supports
sup = [(s, KS[s][0], INFO[s]["info"]["magic"] - INFO[s]["info"]["attack"]) for s in KS if KS[s][1] >= 5000 and s in INFO]
mx = st.mean(x for _, _, x in sup)
my = st.mean(y for _, y, _ in sup)
b = sum((x - mx) * (y - my) for _, y, x in sup) / sum((x - mx) ** 2 for _, _, x in sup)
resid = {s: y - (my + b * (x - mx)) for s, y, x in sup}
rs = sorted(resid.values())
print(f"  c. support synergy ~ magic - attack: slope {b:+.3f}; Braum residual {resid[201]:+.2f} (rank "
      f"{rs.index(resid[201]) + 1} of {len(rs)}; sd of residuals {st.stdev(rs):.2f})")
# d. Braum's own view: his synergy with every jungler (Braum's build-team, lane=support)
bj = pool(load(os.path.join(D2, f"steam_201_16_{n}.json"))["team"].get("jungle", []) for n in PATCHES
          if load(os.path.join(D2, f"steam_201_16_{n}.json")))
big = sorted(((v, NAME[c], g) for c, (v, g) in bj.items() if g >= 1500))
print("  d. Braum's own build-team, junglers 16.21-23 (worst): " + ", ".join(f"{n} {v:+.2f} ({g})" for v, n, g in big[:6]))
ass_b = [bj[c][0] for c in ASSASSINS if c in bj and bj[c][1] >= 1000]
oth_b = [bj[c][0] for c in AD_BRUISER_TANK if c in bj and bj[c][1] >= 1000]
print(f"     assassin junglers with Braum mean {st.mean(ass_b):+.2f} (n {len(ass_b)}), fighters/tanks {st.mean(oth_b):+.2f} (n {len(oth_b)})")
