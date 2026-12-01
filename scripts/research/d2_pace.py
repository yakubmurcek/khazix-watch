"""Deep-dive H5/H6 lead: does a patch's game pace (share of games >= 30 min) move late-scaling junglers?

    python3 d2_pace.py <h4 cache dir> <deep2 cache dir> <h2 results.json>

Pace = share of games >= 30 min in 5 big junglers' Emerald+ pages (Lee Sin, Viego, Graves, Kayn, Jarvan IV).
For each of the 15 junglers with 11 patches (h4 cache) + Kha'Zix: slope of (WR - page avg) moves on pace changes,
vs the jungler's late-scaling profile (WR in 30+ min games minus WR in 20-30 min games, 16.21-16.23 pages).
"""
import json
import math
import os
import statistics as st
import sys

H4, D2, RES = sys.argv[1:4]
P = list(range(13, 24))
BIG5 = [64, 234, 104, 141, 59]


def load(p):
    if not os.path.exists(p):
        return None
    with open(p) as f:
        v = json.load(f)
    return None if not v or "error" in v or v.get("status") == 404 else v


def ols(x, y):
    mx, my = st.mean(x), st.mean(y)
    sxx = sum((a - mx) ** 2 for a in x)
    b = sum((a - mx) * (c - my) for a, c in zip(x, y)) / sxx
    r = [c - my - b * (a - mx) for a, c in zip(x, y)]
    return b, math.sqrt(sum(e * e for e in r) / (len(x) - 2) / sxx)


def corr(x, y):
    mx, my = st.mean(x), st.mean(y)
    return sum((a - mx) * (b - my) for a, b in zip(x, y)) / math.sqrt(
        sum((a - mx) ** 2 for a in x) * sum((b - my) ** 2 for b in y))


pace = {}
for n in P:
    t = {str(b): 0 for b in range(1, 8)}
    for c in BIG5:
        for b, v in load(os.path.join(D2, f"build_{c}_16_{n}.json"))["time"].items():
            t[b] += v
    pace[n] = (t["5"] + t["6"] + t["7"]) / sum(t.values()) * 100
dp = [pace[n] - pace[n - 1] for n in P[1:]]
print("pace (% games >= 30 min): " + ", ".join(f"16.{n} {pace[n]:.1f}" for n in P))


def late(cid):
    t, w = {}, {}
    for n in (21, 22, 23):
        d = load(os.path.join(D2, f"build_{cid}_16_{n}.json"))
        if not d or "time" not in d:
            return None
        for b in d["time"]:
            t[b] = t.get(b, 0) + d["time"][b]
            w[b] = w.get(b, 0) + d["timeWin"][b]
    wr = lambda bs: sum(w[b] for b in bs) / sum(t[b] for b in bs) * 100  # noqa: E731
    return wr("567") - wr("34")


rows = []
for f in sorted(os.listdir(H4)):
    if not (f.startswith("build_") and f.endswith("_16_13.json")):
        continue
    cid = int(f.split("_")[1])
    src = [load(os.path.join(H4, f"build_{cid}_16_{n}.json")) for n in P]
    if cid == 121:
        res = json.load(open(RES))
        mv = [res["moves"]["d"][f"16.{n}"][0] for n in P[1:]]
    elif all(src):
        rel = [s["header"]["wr"] - s["avg"] for s in src]
        mv = [rel[i] - rel[i - 1] for i in range(1, len(rel))]
    else:
        continue
    lt = late(cid)
    if lt is None:
        continue
    b, sb = ols(dp, mv)
    rows.append((cid, lt, b, sb, corr(dp, mv)))
names = {int(c["key"]): c["name"] for c in json.load(open(os.path.join(D2, "champions.json"))).values()}
for cid, lt, b, sb, r in sorted(rows, key=lambda x: x[1]):
    print(f"  {names[cid]:10s} late-minus-mid {lt:+.2f}; move per +1 pt pace {b:+.3f} +- {sb:.3f}; r {r:+.2f}")
x, y = [r[1] for r in rows], [r[2] for r in rows]
print(f"across {len(rows)} junglers: corr(late scaling, pace slope) {corr(x, y):+.2f}")
k = next(r for r in rows if r[0] == 121)
others = [r[2] for r in rows if r[0] != 121]
print(f"Kha pace slope {k[2]:+.3f} vs others mean {st.mean(others):+.3f} sd {st.stdev(others):.3f}")
