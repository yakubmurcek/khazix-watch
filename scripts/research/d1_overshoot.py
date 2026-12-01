"""Deep-dive item 2: how often does Riot overshoot (buff then nerf within 3 patches, or the reverse), compared with
how often that champion gets nerfed anyway, and is it predictable from the change size?

    D1_H1=<round-1 cache> D1_DEEP=<deep1 cache> python3 scripts/research/d1_overshoot.py <dose_rows.json> <preview.json> <out_dir>

Labels: riftpatchnotes champion histories (every champion, since release). Patch order by date; hotfix blocks
("26.19b") sit on their base patch. Main analysis: patches 5.1 (2015) .. 26.23; follow-up windows must be complete.
"""
import json
import math
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import d1_common as C  # noqa: E402
import d1_lines as P  # noqa: E402

DOSE, PREVIEW, OUT = sys.argv[1], sys.argv[2], sys.argv[3]
H = C.histories()
res = {}

# ---------- global patch order ----------
MAIN = re.compile(r"^(\d+)\.(S?\d+)(?:\.(\d+))?$")
first_date = {}
for h in H.values():
    for b in h["blocks"]:
        lab = re.sub(r"[ab]$", "", b["label"])
        if MAIN.match(lab) and lab.count(".") <= 2 and not re.match(r"^\d+\.\d+\.\d+\.\d+$", lab) and b["date"]:
            first_date[lab] = min(first_date.get(lab, "9999"), b["date"])
order = sorted(first_date, key=lambda k: first_date[k])
idx = {lab: i for i, lab in enumerate(order)}
start_i = idx["5.1"]
last_i = idx["26.23"]
res["patches"] = {"n": len(order), "from": order[start_i], "to": order[last_i], "nAnalysed": last_i - start_i + 1}

# ---------- events per champion ----------
events = {}  # cid -> list of (i, date, type, absSize, nLines, coreShare, note)
release = {}
for cid, h in H.items():
    for b in h["blocks"]:
        lab = re.sub(r"[ab]$", "", b["label"])
        if lab not in idx:
            continue
        i = idx[lab]
        if b["type"] == "new":
            release[cid] = min(release.get(cid, 10 ** 6), i)
        ps = [P.parse(ln, a["name"], a["ids"]) for a in b["abilities"] for ln in a["lines"]]
        num = [p for p in ps if p["pct"] is not None]
        absz = sum(abs(p["signed"]) for p in num)
        core = sum(abs(p["signed"]) for p in num if p["cat"] in ("damage", "ratio", "cooldown") and not p["side"])
        events.setdefault(cid, []).append({"i": i, "date": b["date"], "type": b["type"], "abs": absz, "nLines": len(ps),
                                            "nNum": len(num), "core": core / absz if absz else 0.0,
                                            "total": sum(p["signed"] for p in num), "note": b["note"] or "", "label": b["label"]})
for cid in events:
    events[cid].sort(key=lambda e: (e["i"], e["date"] or ""))
    release.setdefault(cid, min(e["i"] for e in events[cid]))


def label_at(cid):
    """patch index -> set of labels that patch (hotfixes included)."""
    out = {}
    for e in events[cid]:
        out.setdefault(e["i"], set()).add(e["type"])
    return out


W = 3
cells = {}  # (era, kind at i) -> [n, nerfNext, buffNext]
per_champ = {}
for cid in events:
    lab = label_at(cid)
    for i in range(max(start_i, release[cid] + 1), last_i - W + 1):
        k = "buff" if "buff" in lab.get(i, ()) and "nerf" not in lab.get(i, ()) else \
            "nerf" if "nerf" in lab.get(i, ()) and "buff" not in lab.get(i, ()) else \
            "none" if not lab.get(i) else "change/mixed"
        nxt = set().union(*[lab.get(j, set()) for j in range(i + 1, i + W + 1)])
        era = "2015-2019" if i < idx["10.1"] else "2020-2026"
        for e_ in (era, "all"):
            c = cells.setdefault((e_, k), [0, 0, 0])
            c[0] += 1
            c[1] += "nerf" in nxt
            c[2] += "buff" in nxt
        pc = per_champ.setdefault(cid, {"n": 0, "nerf": 0, "buff": 0})
        pc["n"] += 1
        pc["nerf"] += "nerf" in lab.get(i, ())
        pc["buff"] += "buff" in lab.get(i, ())
res["within3"] = {f"{e}/{k}": {"n": v[0], "nerfWithin3%": round(v[1] / v[0] * 100, 1), "buffWithin3%": round(v[2] / v[0] * 100, 1)}
                  for (e, k), v in sorted(cells.items())}

# Champion-adjusted: expected chance of a nerf within 3 patches from the champion's own nerf rate per patch
adj = {}
for era_lo, era_hi, name in ((start_i, last_i, "all"), (idx["10.1"], last_i, "2020-2026")):
    for k, opp in (("buff", "nerf"), ("nerf", "buff")):
        obs = exp_ = n = 0
        same_obs = same_exp = 0
        for cid in events:
            lab = label_at(cid)
            span = [i for i in range(max(start_i, release[cid] + 1), last_i + 1)]
            if not span:
                continue
            r_opp = sum(opp in lab.get(i, ()) for i in span) / len(span)
            r_same = sum(k in lab.get(i, ()) for i in span) / len(span)
            for i in range(max(era_lo, release[cid] + 1), last_i - W + 1):
                labs_i = lab.get(i, ())
                if k not in labs_i or opp in labs_i:
                    continue
                nxt = set().union(*[lab.get(j, set()) for j in range(i + 1, i + W + 1)])
                n += 1
                obs += opp in nxt
                exp_ += 1 - (1 - r_opp) ** W
                same_obs += k in nxt
                same_exp += 1 - (1 - r_same) ** W
        adj[f"{name}/{k}->{opp}"] = {"n": n, "observed%": round(obs / n * 100, 1), "championBaseline%": round(exp_ / n * 100, 1),
                                     "ratio": round(obs / exp_, 2),
                                     f"{k}Again_observed%": round(same_obs / n * 100, 1), f"{k}Again_baseline%": round(same_exp / n * 100, 1)}
res["championAdjusted"] = adj

# Timing: how many patches after a buff does the first nerf come (2020-2026), vs after an untouched patch
timing = {}
for k in ("buff", "none"):
    hist = [0] * 7
    tot = 0
    for cid in events:
        lab = label_at(cid)
        for i in range(max(idx["10.1"], release[cid] + 1), last_i - 6 + 1):
            li = lab.get(i, set())
            if (k == "buff" and ("buff" not in li or "nerf" in li)) or (k == "none" and li):
                continue
            tot += 1
            j = next((j for j in range(i + 1, i + 7) if "nerf" in lab.get(j, ())), None)
            if j:
                hist[j - i] += 1
    timing[k] = {"n": tot, "firstNerfAtPatch+k%": {kk: round(hist[kk] / tot * 100, 1) for kk in range(1, 7)}}
res["timing2020"] = timing

# ---------- predictability of a reversal from size (2020-2026 buffs and nerfs) ----------
pred = {}
for k, opp in (("buff", "nerf"), ("nerf", "buff")):
    X, y, base_rate = [], [], []
    for cid in events:
        lab = label_at(cid)
        span = [i for i in range(max(start_i, release[cid] + 1), last_i + 1)]
        r_opp = sum(opp in lab.get(i, ()) for i in span) / len(span)
        for e in events[cid]:
            if e["type"] != k or e["i"] < idx["10.1"] or e["i"] > last_i - W or opp in lab.get(e["i"], ()) or not e["nNum"]:
                continue
            nxt = set().union(*[lab.get(j, set()) for j in range(e["i"] + 1, e["i"] + W + 1)])
            X.append([1.0, math.log(e["abs"] + 0.02), e["core"], math.log(e["nLines"]), math.log(1 - (1 - r_opp) ** W + 1e-3)])
            y.append(1 if opp in nxt else 0)
    coef = C.logistic(X, y)
    # tertiles of size
    order_ = sorted(range(len(X)), key=lambda i: X[i][1])
    t3 = len(order_) // 3
    pred[f"{k}->{opp}"] = {"n": len(y), "rate%": round(sum(y) / len(y) * 100, 1),
                           "logit": dict(zip(["const", "logAbsSize", "coreShare", "logLines", "logChampionBaseline"], coef)),
                           "bySizeTertile%": [round(sum(y[i] for i in g) / len(g) * 100, 1) for g in (order_[:t3], order_[t3:2 * t3], order_[2 * t3:])],
                           "sizeTertileCuts": [round(math.exp(X[order_[t3]][1]) - 0.02, 3), round(math.exp(X[order_[2 * t3]][1]) - 0.02, 3)]}
res["predictFromSize2020"] = pred

# ---------- Riot's own words: notes that say the last change went too far ----------
OVER = re.compile(r"overshot|overshoot|overtuned|over-tuned|too far|went too|too much power|overcorrect|over-correct|"
                  r"overbuff|over-buff|overnerf|over-nerf|recent buffs?|recent nerfs?|last patch'?s? (?:buff|nerf|change)|"
                  r"previous (?:buff|nerf)|hit (?:him|her|them) harder|harder than (?:we )?(?:expected|intended)|"
                  r"stronger than (?:we )?(?:expected|intended)|more than (?:we )?(?:expected|intended)|roll(?:ing)? back|revert", re.I)
words = {}
for k in ("buff", "nerf"):
    tot = hit = 0
    ex = []
    for cid in events:
        for e in events[cid]:
            if e["type"] == k and e["i"] >= idx["10.1"] and e["note"]:
                tot += 1
                if OVER.search(e["note"]):
                    hit += 1
                    if len(ex) < 6:
                        ex.append(f"{C.NAME.get(cid, cid)} {e['label']}: {e['note'][:160]}")
    words[k] = {"notes": tot, "admitsPriorChangeOff": hit, "%": round(hit / tot * 100, 1), "examples": ex}
res["riotWords2020"] = words

# ---------- WR side (16.14-16.20 buffs/nerfs, plus the 26.24 preview for 16.21+) ----------
dose = json.load(open(DOSE))
pv = json.load(open(PREVIEW))
pv_lab = {}
if pv.get("label") == "26.24":
    for e in pv.get("entries", []):
        cid = C.cid_of(e["name"])
        if cid and "BUFF" in e["section"].upper():
            pv_lab[cid] = "buff"
        elif cid and "NERF" in e["section"].upper():
            pv_lab[cid] = "nerf"


def later(cid, n, opp):
    lab = label_at(cid)
    i = idx.get(f"26.{n}")
    hits = [j for j in range(i + 1, i + W + 1) if opp in lab.get(j, ())]
    if 24 - n <= W and pv_lab.get(cid) == opp:
        hits.append(idx["26.23"] + 1)
    return bool(hits)


wr = {}
for k, opp, s in (("buff", "nerf", 1), ("nerf", "buff", -1)):
    g = [d for d in dose if d["type"] == k]
    rev = [d for d in g if later(d["cid"], d["n"], opp)]
    keep = [d for d in g if not later(d["cid"], d["n"], opp)]
    wr[f"{k}->{opp}"] = {"n": len(g), "reversed": len(rev),
                         "reversedSignedWr": round(C.mean(s * d["d"] for d in rev), 3) if rev else None,
                         "reversedSe": round(C.se_mean(s * d["d"] for d in rev), 3) if len(rev) > 1 else None,
                         "keptSignedWr": round(C.mean(s * d["d"] for d in keep), 3),
                         "reversedEndRel": round(C.mean(d["relB"] for d in rev), 3) if rev else None,
                         "keptEndRel": round(C.mean(d["relB"] for d in keep), 3),
                         "reversedList": [(d["name"], f"16.{d['n']}", round(d["d"], 2), round(d["relB"], 2)) for d in rev],
                         "note": "follow-up window incomplete for 16.21+ (26.24 preview counted)"}
res["wrWindow"] = wr

# Kha'Zix's own history: every buff/nerf since 2015 and what followed within 3 patches
kh = []
lab = label_at(C.KHA)
for e in events[C.KHA]:
    if e["i"] >= start_i and e["type"] in ("buff", "nerf"):
        nxt = sorted({t for j in range(e["i"] + 1, e["i"] + W + 1) for t in lab.get(j, ()) if t in ("buff", "nerf")})
        kh.append((e["label"], e["type"], round(e["abs"], 2), nxt))
res["kha"] = kh
os.makedirs(OUT, exist_ok=True)
with open(os.path.join(OUT, "overshoot.json"), "w") as f:
    json.dump(res, f, indent=1)
print(json.dumps(res, indent=1))

# ---------- by year: reversal rates (did 2026 overshoot more, or did Riot just start saying so?) ----------
ADMIT = re.compile(r"overshot|overshoot|too far|harder than (?:we )?(?:expected|intended|anticipated)|"
                   r"more (?:impactful|than) (?:we )?(?:expected|intended|anticipated)|stronger than (?:we )?(?:expected|intended|anticipated)|"
                   r"overcorrect|over-correct|walk(?:ing)? back|partially revert|undershot", re.I)
by_year = {}
for cid in events:
    lab = label_at(cid)
    for e in events[cid]:
        if e["type"] not in ("buff", "nerf") or e["i"] < start_i or e["i"] > last_i - W or not e["date"]:
            continue
        opp = "nerf" if e["type"] == "buff" else "buff"
        y = by_year.setdefault(e["date"][:4], {"buff": [0, 0], "nerf": [0, 0], "admit": 0, "notes": 0})
        y[e["type"]][0] += 1
        y[e["type"]][1] += any(opp in lab.get(j, ()) for j in range(e["i"] + 1, e["i"] + W + 1))
for cid in events:
    for e in events[cid]:
        if e["type"] in ("buff", "nerf") and e["note"] and e["date"] and e["date"][:4] in by_year:
            by_year[e["date"][:4]]["notes"] += 1
            by_year[e["date"][:4]]["admit"] += bool(ADMIT.search(e["note"]))
res["byYear"] = {y: {"buffs": v["buff"][0], "buffNerfedWithin3%": round(v["buff"][1] / max(1, v["buff"][0]) * 100, 1),
                     "nerfs": v["nerf"][0], "nerfBuffedWithin3%": round(v["nerf"][1] / max(1, v["nerf"][0]) * 100, 1),
                     "notesAdmittingMiss": v["admit"], "notesWithText": v["notes"]}
                 for y, v in sorted(by_year.items())}
with open(os.path.join(OUT, "overshoot.json"), "w") as f:
    json.dump(res, f, indent=1)
print(json.dumps(res["byYear"], indent=0))
