"""Deep-dive item 1: does a well-measured change size predict the WR effect, and which kinds of change move WR most?

    D1_H1=<round-1 cache> D1_DEEP=<deep1 cache> python3 scripts/research/d1_dose.py <h1_rows.json> <out_dir>

Outcome: round-1 rows (h1_rows.json): d = WR vs average, patch n minus n-1, Emerald+, main lane, 16.14-16.23.
Size: every line of the champion's riftpatchnotes history block(s) for that patch (hotfix "b" blocks included),
parsed by d1_lines: signed relative change per line, summed per kind (damage, ratio, cooldown, stats, ...).
Models compared by leave-one-out prediction error on the changed champion-patches.
"""
import json
import math
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import d1_common as C  # noqa: E402
import d1_lines as P  # noqa: E402

ROWS, OUT = sys.argv[1], sys.argv[2]
rows = json.load(open(ROWS))
H = C.histories()
res = {}

# ---------- lines per (n, cid) from the champion histories ----------
lines = {}
hist_type = {}
for cid, h in H.items():
    for b in h["blocks"]:
        m = re.fullmatch(r"26\.(\d+)([ab]?)", b["label"])
        if not m:
            continue
        n = int(m.group(1))
        if not (C.FIRST <= n <= C.LAST):
            continue
        if not m.group(2):
            hist_type[(n, cid)] = b["type"]
        for a in b["abilities"]:
            for ln in a["lines"]:
                lines.setdefault((n, cid), []).append(P.parse(ln, a["name"], a["ids"]))
notes_type = C.changed_types()
agree = sum(1 for k, t in notes_type.items() if hist_type.get(k) == t)
res["labelCheck"] = {"notesEntries": len(notes_type), "historySameLabel": agree,
                     "historyMissing": sorted(f"16.{n}/{C.NAME.get(c, c)}" for (n, c) in notes_type if (n, c) not in hist_type)[:20],
                     "disagree": sorted(f"16.{n}/{C.NAME.get(c, c)}: notes {t} vs history {hist_type[(n, c)]}"
                                        for (n, c), t in notes_type.items() if (n, c) in hist_type and hist_type[(n, c)] != t)[:30]}

GROUPS = {"damage": "dmg", "ratio": "dmg", "cooldown": "cd", "stats": "stats", "sustain": "def", "cost": "cost",
          "cc": "util", "mobility": "util", "pve": "pve", "other": "other"}
GNAMES = ["dmgCore", "dmgSide", "cd", "stats", "def", "cost", "util", "pve"]


def features(ls):
    f = {g: 0.0 for g in GNAMES}
    f["nLines"] = len(ls)
    f["nNumeric"] = sum(1 for x in ls if x["pct"] is not None)
    f["nQual"] = sum(1 for x in ls if x["pct"] is None and x["cat"] != "bugfix")
    for x in ls:
        if x["pct"] is None:
            continue
        g = GROUPS.get(x["cat"], "other")
        if g == "dmg":
            g = "dmgSide" if x["side"] else "dmgCore"
        if g == "other":
            continue
        f[g] += x["signed"]
    f["total"] = sum(f[g] for g in GNAMES)
    f["absTotal"] = sum(abs(x["signed"]) for x in ls if x["pct"] is not None)
    f["coreShare"] = (abs(f["dmgCore"]) + abs(f["cd"])) / f["absTotal"] if f["absTotal"] else 0.0
    return f


data = []
for r in rows:
    if r["type"] == "none":
        continue
    ls = lines.get((r["n"], r["cid"]), [])
    f = features(ls)
    data.append({**r, **f, "lines_": [(x["cat"], x["side"], round(x["signed"], 3) if x["signed"] is not None else None, x["line"]) for x in ls],
                 "dpr": math.log(r["prB"] / r["prA"]) if r["prA"] and r["prB"] else 0.0})
res["n"] = {t: sum(1 for d in data if d["type"] == t) for t in ("buff", "nerf", "change")}
res["nWithNumbers"] = sum(1 for d in data if d["nNumeric"])


# ---------- per-kind summaries ----------
def lab_sign(d):
    return {"buff": 1, "nerf": -1}.get(d["type"], 0)


kinds = {}
for g in GNAMES:
    xs = [d for d in data if abs(d[g]) > 0.005]
    # "dominant": this kind carries >= 70% of the patch's absolute size
    dom = [d for d in xs if abs(d[g]) >= 0.7 * sum(abs(d[h]) for h in GNAMES)]
    kinds[g] = {"nPatchesWithKind": len(xs),
                "nDominant": len(dom),
                "dominant_signedWr": (round(C.mean([math.copysign(1, d[g]) * d["d"] for d in dom]), 3),
                                      round(C.se_mean([math.copysign(1, d[g]) * d["d"] for d in dom]), 3)) if len(dom) > 1 else None,
                "dominant_medianSize": round(sorted(abs(d[g]) for d in dom)[len(dom) // 2], 3) if dom else None,
                "dominant_signedPick%": round((math.exp(C.mean([math.copysign(1, d[g]) * d["dpr"] for d in dom])) - 1) * 100, 1) if dom else None}
res["byKind"] = kinds


# ---------- models, leave-one-out ----------
def design(d, model):
    x = [1.0, d["relA"]]
    if model in ("label", "label+kinds", "label+total"):
        x += [1.0 if d["type"] == "buff" else 0.0, 1.0 if d["type"] == "nerf" else 0.0]
    if model in ("total", "label+total"):
        x += [d["total"]]
    if model in ("kinds", "label+kinds"):
        x += [d[g] for g in GNAMES]
    if model == "signTotal":
        x += [math.copysign(1, d["total"]) if abs(d["total"]) > 0.005 else 0.0]
    return x


def loo(model, field="d", ridge=0.0):
    errs = []
    for i in range(len(data)):
        tr = data[:i] + data[i + 1:]
        _, beta = C.ols([design(d, model) for d in tr], [d[field] for d in tr], ridge=ridge)
        errs.append(sum(a * b for a, b in zip(design(data[i], model), beta)) - data[i][field])
    return math.sqrt(C.mean(e * e for e in errs))


models = ["base", "label", "signTotal", "total", "kinds", "label+total", "label+kinds"]
res["looRmse_wr"] = {m: round(loo(m), 4) for m in models}
res["looRmse_wr_ridge1"] = {m: round(loo(m, ridge=1.0), 4) for m in ("kinds", "label+kinds")}
res["looRmse_pick"] = {m: round(loo(m, "dpr"), 4) for m in models}
res["sampleNoiseRmse"] = round(math.sqrt(C.mean(d["se"] ** 2 for d in data)), 3)
fit, _ = C.ols([design(d, "kinds") for d in data], [d["d"] for d in data], names=["const", "relA"] + GNAMES)
res["fitKinds_wrPer100pct"] = fit
fitp, _ = C.ols([design(d, "kinds") for d in data], [d["dpr"] for d in data], names=["const", "relA"] + GNAMES)
res["fitKinds_logPickPer100pct"] = fitp
fitl, betal = C.ols([design(d, "label+total") for d in data], [d["d"] for d in data], names=["const", "relA", "buff", "nerf", "total"])
res["fitLabelTotal"] = fitl

# ---------- dose within label ----------
dose = {}
for t in ("buff", "nerf"):
    g = sorted([d for d in data if d["type"] == t and d["nNumeric"]], key=lambda d: abs(d["total"]))
    k = len(g) // 3
    s = lab_sign(g[0])
    dose[t] = {"n": len(g),
               "tertiles": [{"absTotal": [round(abs(x[0]["total"]), 3), round(abs(x[-1]["total"]), 3)], "n": len(x),
                             "signedWr": round(C.mean(s * d["d"] for d in x), 3), "se": round(C.se_mean(s * d["d"] for d in x), 3),
                             "pick%": round((math.exp(C.mean(d["dpr"] for d in x)) - 1) * 100, 1)}
                            for x in (g[:k], g[k:2 * k], g[2 * k:])],
               "r_absTotal_signedWr": round(C.pearson([abs(d["total"]) for d in g], [s * d["d"] for d in g]), 3),
               "r_logAbsTotal_signedWr": round(C.pearson([math.log(abs(d["total"]) + 0.01) for d in g], [s * d["d"] for d in g]), 3),
               "r_absTotal_signedPick": round(C.pearson([abs(d["total"]) for d in g], [s * d["dpr"] for d in g]), 3),
               "r_coreShare_signedWr": round(C.pearson([d["coreShare"] for d in g], [s * d["d"] for d in g]), 3),
               "r_nLines_signedWr": round(C.pearson([d["nLines"] for d in g], [s * d["d"] for d in g]), 3),
               "signedWr_coreHeavy": None}
    core = [d for d in g if d["coreShare"] >= 0.5]
    side = [d for d in g if d["coreShare"] < 0.5]
    dose[t]["coreHeavy"] = {"n": len(core), "signedWr": round(C.mean(s * d["d"] for d in core), 3), "se": round(C.se_mean(s * d["d"] for d in core), 3)}
    dose[t]["sideHeavy"] = {"n": len(side), "signedWr": round(C.mean(s * d["d"] for d in side), 3), "se": round(C.se_mean(s * d["d"] for d in side), 3)}
    # Pick-rate jump vs WR (dilution check: bigger pick jump, smaller WR gain?), controlling for size
    if t == "buff":
        X = [[1.0, d["dpr"], abs(d["total"]), d["relA"]] for d in g]
        dose[t]["wr_on_pickJump_size_start"] = C.ols(X, [d["d"] for d in g], names=["const", "logPickJump", "absTotal", "relA"])[0]
res["dose"] = dose

# ---------- Kha'Zix 26.19 ----------
kz = next(d for d in data if d["cid"] == C.KHA and d["n"] == 19)
buffs = [d for d in data if d["type"] == "buff"]
res["kha26.19"] = {
    "lines": kz["lines_"], "features": {k: round(kz[k], 3) for k in GNAMES + ["total", "absTotal", "coreShare"]},
    "d": round(kz["d"], 3), "band": round(kz["band"], 3), "pick%": round((math.exp(kz["dpr"]) - 1) * 100, 1),
    "pctileAbsTotalAmongBuffs": round(sum(1 for d in buffs if abs(d["total"]) < abs(kz["total"])) / len(buffs) * 100),
    "pctileCoreDmgAmongBuffs": round(sum(1 for d in buffs if d["dmgCore"] + d["cd"] < kz["dmgCore"] + kz["cd"]) / len(buffs) * 100),
    "pctileWrAmongBuffs": round(sum(1 for d in buffs if d["d"] < kz["d"]) / len(buffs) * 100),
    "pctilePickAmongBuffs": round(sum(1 for d in buffs if d["dpr"] < kz["dpr"]) / len(buffs) * 100),
    "predicted": {m: round(sum(a * b for a, b in zip(design(kz, m), C.ols([design(d, m) for d in data if d is not kz],
                                                                         [d["d"] for d in data if d is not kz])[1])), 3)
                  for m in ("label", "total", "kinds", "label+total")},
    "sameShapeBuffs": [(d["name"], f"16.{d['n']}", round(d["d"], 2), round(d["coreShare"], 2), round(d["total"], 3))
                       for d in buffs if d["coreShare"] < 0.5 and d is not kz],
}
res["biggestBuffsBySize"] = [(d["name"], f"16.{d['n']}", round(d["total"], 2), round(d["d"], 2)) for d in sorted(buffs, key=lambda d: -d["total"])[:8]]
res["smallestBuffsBySize"] = [(d["name"], f"16.{d['n']}", round(d["total"], 3), round(d["d"], 2)) for d in sorted(buffs, key=lambda d: d["total"])[:8]]
os.makedirs(OUT, exist_ok=True)
with open(os.path.join(OUT, "dose.json"), "w") as f:
    json.dump(res, f, indent=1)
with open(os.path.join(OUT, "dose_rows.json"), "w") as f:
    json.dump([{k: v for k, v in d.items() if k != "ch"} for d in data], f)
print(json.dumps({k: v for k, v in res.items() if k not in ("kha26.19",)}, indent=1))
print(json.dumps(res["kha26.19"], indent=1))

# ---------- by ability slot: patches whose numeric lines all sit on one slot ----------
slot_of = {}
for cid, h in H.items():
    for b in h["blocks"]:
        m = re.fullmatch(r"26\.(\d+)([ab]?)", b["label"])
        if m and C.FIRST <= int(m.group(1)) <= C.LAST:
            for a in b["abilities"]:
                for ln in a["lines"]:
                    p = P.parse(ln, a["name"], a["ids"])
                    if p["pct"] is not None:
                        slot_of.setdefault((int(m.group(1)), cid), set()).add(a["ids"][0])
slots = {}
for d in data:
    s = slot_of.get((d["n"], d["cid"]))
    sg = lab_sign(d)
    if not s or len(s) != 1 or not sg:
        continue
    slots.setdefault(next(iter(s)), []).append(sg * d["d"])
res["bySingleSlot_signedWr"] = {k: {"n": len(v), "mean": round(C.mean(v), 3), "se": round(C.se_mean(v), 3)} for k, v in slots.items()}
with open(os.path.join(OUT, "dose.json"), "w") as f:
    json.dump(res, f, indent=1)
print(json.dumps(res["bySingleSlot_signedWr"]))

# ---------- shape groups (core dmg/cd vs utility/side vs stats/def/cost), >= 50% of the absolute size ----------


def shape(d):
    a = {g: abs(d[g]) for g in GNAMES}
    t = sum(a.values())
    if not t:
        return "noNumbers"
    if (a["dmgCore"] + a["cd"]) / t >= 0.5:
        return "core"
    if (a["util"] + a["dmgSide"]) / t >= 0.5:
        return "util/side"
    if (a["stats"] + a["def"] + a["cost"]) / t >= 0.5:
        return "stats/def/cost"
    return "mixed"


sg = {}
for t, s in (("buff", 1), ("nerf", -1)):
    for d in data:
        if d["type"] == t:
            sg.setdefault(f"{t}/{shape(d)}", []).append(d)
res["shapeGroups"] = {k: {"n": len(v), "signedWr": round(C.mean({"buff": 1, "nerf": -1}[k.split("/")[0]] * d["d"] for d in v), 3),
                          "se": round(C.se_mean({"buff": 1, "nerf": -1}[k.split("/")[0]] * d["d"] for d in v), 3) if len(v) > 1 else None,
                          "pick%": round((math.exp(C.mean({"buff": 1, "nerf": -1}[k.split("/")[0]] * d["dpr"] for d in v)) - 1) * 100, 1)}
                      for k, v in sorted(sg.items())}
u = [d["d"] for d in sg["buff/util/side"] if d["cid"] != C.KHA]
res["shapeGroups"]["buff/util/side_withoutKha"] = {"n": len(u), "signedWr": round(C.mean(u), 3), "se": round(C.se_mean(u), 3)}
with open(os.path.join(OUT, "dose.json"), "w") as f:
    json.dump(res, f, indent=1)
print(json.dumps(res["shapeGroups"]))
