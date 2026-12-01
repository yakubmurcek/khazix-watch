"""H9 control: is the AP-teammate effect Kha'Zix's own, or true of every AD jungler?
Same method as h2_analyze.py (d2 pooled over the given patches, EB-shrunk per lane, corr with ddragon magic - attack).

    python3 h2_synergy_compare.py <dir with team_<champ>_16_<n>.json> <champions.json> <kha team dir>
"""
import json
import math
import os
import statistics as st
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import insights  # noqa: E402

OTHER, CHAMPS, KHA_DIR = sys.argv[1:4]
info = {c["key"]: c["info"] for c in json.load(open(CHAMPS)).values()}
PATCHES = (22, 23)


def fit(files):
    xs, ys, ws = [], [], []
    for lane in ("top", "middle", "bottom", "support"):
        acc = {}
        for f in files:
            for r in json.load(open(f))["team"].get(lane, []):
                if r[5] > 0:
                    a = acc.setdefault(str(r[0]), [0.0, 0])
                    a[0] += r[3] * r[5]
                    a[1] += r[5]
        items = [(c, v / g, g) for c, (v, g) in acc.items()]
        _, _, _, sh = insights.shrink([(v, g) for _, v, g in items])
        for (c, _, g), s in zip(items, sh):
            if c in info and g >= 500:
                xs.append(info[c]["magic"] - info[c]["attack"])
                ys.append(s)
                ws.append(g)
    mx, my = st.mean(xs), st.mean(ys)
    r = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / math.sqrt(
        sum((x - mx) ** 2 for x in xs) * sum((y - my) ** 2 for y in ys))
    slope = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sum((x - mx) ** 2 for x in xs)
    z, s = math.atanh(r), 1 / math.sqrt(len(xs) - 3)
    return r, (math.tanh(z - 1.96 * s), math.tanh(z + 1.96 * s)), slope, len(xs)


champs = {"khazix": [os.path.join(KHA_DIR, f"team_16_{n}.json") for n in PATCHES]}
for c in ("rengar", "graves", "diana", "lillia"):
    champs[c] = [os.path.join(OTHER, f"team_{c}_16_{n}.json") for n in PATCHES]
for c, files in champs.items():
    r, ci, slope, n = fit(files)
    print(f"{c:7} r {r:+.2f} CI ({ci[0]:+.2f}, {ci[1]:+.2f})  slope {slope:+.3f} pts per magic-attack point  n {n}")
