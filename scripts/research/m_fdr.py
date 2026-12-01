"""Multiple testing over the page's "clear" claims (research, stdlib, reads data/khazix.json only).

    python3 scripts/research/m_fdr.py <out_dir>

 - items: Benjamini-Hochberg at q = 0.05 over all item rows (z = vs / (ci / 2), the page's own error)
 - counters: posterior (empirical Bayes) sd of each shrunk effect, and how sure the hardest-3 ranking is (simulation)
 - ranks: z of each rank vs that rank's average champion
Writes fdr.json.
"""
import json
import math
import os
import random
import sys

OUT = sys.argv[1]
D = json.load(open(os.path.join(os.path.dirname(__file__), "..", "..", "data", "khazix.json")))
ins = D["insights"]


def p2(z):
    return math.erfc(abs(z) / math.sqrt(2))


def bh(ps, q=0.05):
    """Indices kept by Benjamini-Hochberg."""
    order = sorted(range(len(ps)), key=lambda i: ps[i])
    k = max([r + 1 for r, i in enumerate(order) if ps[i] <= q * (r + 1) / len(ps)], default=0)
    return set(order[:k])


res = {}
items = ins["items"]["items"]
zs = [it["vs"] / (it["ci"] / 2) for it in items]
ps = [p2(z) for z in zs]
keep = bh(ps)
bonf = {i for i, p in enumerate(ps) if p <= 0.05 / len(ps)}
res["items"] = [{"name": it["name"], "vs": it["vs"], "z": round(z, 2), "p": round(p, 4), "pageClear": it["clear"],
                 "BH05": i in keep, "Bonferroni": i in bonf, "reactive": it["reactive"]}
                for i, (it, z, p) in enumerate(zip(items, zs, ps))]
for r in res["items"]:
    print(r)

c = ins["counters"]
tau2, noise = c["spread"] ** 2, None
rows = c["hardest"] + c["easiest"]
# Rebuild posterior sd from the shrinkage: eff = tau2/(tau2 + 2500/n) * raw  ->  post var = tau2 * (2500/n) / (tau2 + 2500/n)
post = []
for o in c["hardest"] + c["easiest"]:
    v = 2500 / o["games"]
    post.append({"name": o["name"], "effect": o["effect"], "sd": round(math.sqrt(tau2 * v / (tau2 + v)), 2),
                 "z": round(o["effect"] / math.sqrt(tau2 * v / (tau2 + v)), 1)})
res["countersPosterior"] = post
print(post)
# How sure is "Rengar is the hardest"? Only the shown rows are available here; the 3 shown hardest vs each other.
rnd = random.Random(3)
hard = c["hardest"]
cnt = [0] * len(hard)
for _ in range(20000):
    draws = [rnd.gauss(o["effect"], math.sqrt(tau2 * (2500 / o["games"]) / (tau2 + 2500 / o["games"]))) for o in hard]
    cnt[draws.index(min(draws))] += 1
res["hardestFirstProb"] = {o["name"]: round(k / 20000 * 100) for o, k in zip(hard, cnt)}
print(res["hardestFirstProb"])

res["ranks"] = [{"rank": r["rank"], "vs": r["vs"], "z": round(r["vs"] / r["se"], 1)} for r in ins["ranks"]["rows"]]
print(res["ranks"])
json.dump(res, open(os.path.join(OUT, "fdr.json"), "w"), indent=1)
