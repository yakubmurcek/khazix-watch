#!/usr/bin/env python3
"""Deep-dive 3: analyses on the features d3_hf_extract.py pulled from the HF AngryBacteria/league_of_legends dump
(EUW, patches 13.6-14.24, ~12.7k matches, ~750 with Kha'Zix).

  P6  death-recap Q check: real Q damage in CHAMPION_KILL.victimDamageReceived vs the kit formula fed with his real
      bonus AD (minute frame), Q rank (SKILL_LEVEL_UP), lethality (items held, ddragon text per version) and the
      victim's real armor (minute frame). Ratio actual / one plain Q: peaks at 1.0 / 2.1 / 2.0 / 3.1 ... if the math holds.
  P2  isolation: share of his kills with no assist, strict 1v1 (no other champion damaged the victim), isolated Q.
  P4  power curve: gold/xp/cs diff vs the enemy jungler per minute, and how much 1k gold at minute m is worth (logit
      slope), Kha'Zix vs other junglers.
  P3  evolve order (SKILL_LEVEL_UP levelUpType EVOLVE) vs win, with gold diff at that minute (correlational).

Usage: python3 scripts/research/d3_analyze.py DEEP3_DIR   (reads matches.jsonl.gz, tl_*.jsonl.gz, raw_cd/, raw_dd/)
Writes DEEP3_DIR/analysis.json and prints a summary.
"""
import collections as C
import glob
import gzip
import json
import math
import random
import re
import sys
from pathlib import Path

DRAFT_QUEUES = {400, 420, 440}  # normal draft, ranked solo, ranked flex
Q_SPELLS = ("khazixq", "khazixqlong")
SLOT = {1: "Q", 2: "W", 3: "E", 4: "R"}


def short(v):
    return ".".join(v.split(".")[:2])


def vkey(v):
    a, b = v.split(".")[:2]
    return int(a), int(b)


def grow(base, g, n):
    return base + g * (n - 1) * (0.7025 + 0.0175 * (n - 1))


# ---------- static data per version ----------
def load_kit(d3):
    kit = {}
    for fn in glob.glob(str(d3 / "raw_cd" / "kz_*.json")):
        v = Path(fn).stem[3:]
        dd = json.load(open(fn))
        for k, val in dd.items():
            if k.endswith("/KhazixQ"):
                s = val["mSpell"]
                dv = {x["name"]: x["values"][1] for x in s.get("DataValues", s.get("mDataValues", [])) if "values" in x}
                iso = s.get("mSpellCalculations", {}).get("IsoDamage", {}).get("mMultiplier", {}).get("mNumber", 2.1)
                kit[v] = {"base": s["mEffectAmount"][0]["value"][1:6],
                          "ratio": dv.get("BonusADRatio", s.get("mCoefficient")), "iso": iso}
    return kit


def load_dd(d3):
    leth, champ = {}, {}
    for fn in glob.glob(str(d3 / "raw_dd" / "item_*.json")):
        v = Path(fn).stem[5:]
        out = {}
        for iid, it in json.load(open(fn))["data"].items():
            txt = re.sub("<[^>]+>", " ", it.get("description", ""))
            m = re.search(r"(\d+)\s+Lethality", txt)
            if m:
                out[int(iid)] = int(m.group(1))
        leth[v] = out
    for fn in glob.glob(str(d3 / "raw_dd" / "champ_*.json")):
        v = Path(fn).stem[6:]
        champ[v] = {c["id"]: c["stats"] for c in json.load(open(fn))["data"].values()}
    return leth, champ


# ---------- helpers ----------
def inventory(events, pid, t):
    """Items held by pid just before time t, from ITEM_* events."""
    inv = []
    for e in events:
        if e["timestamp"] >= t:
            break
        if e.get("participantId") != pid:
            continue
        ty = e["type"]
        if ty == "ITEM_PURCHASED":
            inv.append(e["itemId"])
        elif ty in ("ITEM_SOLD", "ITEM_DESTROYED"):
            if e["itemId"] in inv:
                inv.remove(e["itemId"])
        elif ty == "ITEM_UNDO":
            if e.get("beforeId") and e["beforeId"] in inv:
                inv.remove(e["beforeId"])
            if e.get("afterId"):
                inv.append(e["afterId"])
    return inv


def auc(xs, ys):
    """AUC of score xs for binary ys (Mann-Whitney)."""
    pos = [x for x, y in zip(xs, ys) if y]
    neg = [x for x, y in zip(xs, ys) if not y]
    if not pos or not neg:
        return None
    allv = sorted((x, i) for i, x in enumerate(pos + neg))
    ranks = [0.0] * len(allv)
    i = 0
    while i < len(allv):
        j = i
        while j + 1 < len(allv) and allv[j + 1][0] == allv[i][0]:
            j += 1
        for k in range(i, j + 1):
            ranks[allv[k][1]] = (i + j) / 2 + 1
        i = j + 1
    rp = sum(ranks[: len(pos)])
    return (rp - len(pos) * (len(pos) + 1) / 2) / (len(pos) * len(neg))


def logit_slope(xs, ys, iters=50):
    """1-D logistic regression y ~ a + b x by Newton; returns (a, b, se_b)."""
    a = b = 0.0
    for _ in range(iters):
        ga = gb = haa = hab = hbb = 0.0
        for x, y in zip(xs, ys):
            p = 1 / (1 + math.exp(-(a + b * x)))
            w = p * (1 - p)
            ga += y - p
            gb += (y - p) * x
            haa += w
            hab += w * x
            hbb += w * x * x
        det = haa * hbb - hab * hab
        if det <= 0:
            break
        a += (hbb * ga - hab * gb) / det
        b += (haa * gb - hab * ga) / det
    return a, b, math.sqrt(haa / det) if det > 0 else None


def r3(x):
    return None if x is None else round(x, 3)


def mean_ci(xs):
    n = len(xs)
    if n < 2:
        return None
    m = sum(xs) / n
    sd = math.sqrt(sum((x - m) ** 2 for x in xs) / (n - 1))
    return round(m, 1), round(1.96 * sd / math.sqrt(n), 1), n


def cluster_boot(rows, stat, key, n=1000, seed=7):
    """Bootstrap over players (key) -> 95% interval of stat(rows)."""
    rnd = random.Random(seed)
    groups = C.defaultdict(list)
    for r in rows:
        groups[key(r)].append(r)
    keys = list(groups)
    vals = []
    for _ in range(n):
        smp = [r for k in (rnd.choice(keys) for _ in keys) for r in groups[k]]
        v = stat(smp)
        if v is not None:
            vals.append(v)
    vals.sort()
    return vals[int(0.025 * len(vals))], vals[int(0.975 * len(vals)) - 1]


# ---------- main ----------
def main():
    d3 = Path(sys.argv[1])
    kit = load_kit(d3)
    leth, champ = load_dd(d3)
    matches = {}
    for line in gzip.open(d3 / "matches.jsonl.gz", "rt"):
        r = json.loads(line)
        matches[r["matchId"]] = r

    p4 = C.defaultdict(lambda: C.defaultdict(list))  # champ -> minute -> [(gold, xp, cs, win)]
    kills, games = [], []
    stat = C.Counter()
    for fn in sorted(glob.glob(str(d3 / "tl_*.jsonl.gz"))):
        for line in gzip.open(fn, "rt"):
            t = json.loads(line)
            m = matches.get(t["matchId"])
            if not m:
                stat["timeline without match"] += 1
                continue
            stat["timelines"] += 1
            by_puuid = {p["puuid"]: p for p in m["participants"]}
            part = {int(pid): by_puuid.get(pu) for pid, pu in t["participants"].items()}
            if any(v is None for v in part.values()):
                stat["puuid join failed"] += 1
                continue
            if m["queueId"] not in DRAFT_QUEUES or m["gameDuration"] < 900:
                continue
            jg = {p["teamId"]: pid for pid, p in part.items() if p["teamPosition"] == "JUNGLE"}
            if len(jg) != 2:
                stat["no two junglers"] += 1
                continue
            stat["draft games with 2 junglers"] += 1
            # ---- P4: every jungler, diff vs the enemy jungler per minute
            for team, pid in jg.items():
                enemy = jg[300 - team]
                p = part[pid]
                for minute, fr in enumerate(t["frames"]):
                    a, b = fr.get(str(pid)), fr.get(str(enemy))
                    if not a or not b or minute > 35:
                        continue
                    p4[p["championName"]][minute].append(
                        (a[0] - b[0], a[1] - b[1], (a[3] + a[4]) - (b[3] + b[4]), int(p["win"])))
            # ---- Kha'Zix games
            kzpids = [pid for pid, p in part.items() if p["championName"] == "Khazix" and p["teamPosition"] == "JUNGLE"]
            if not kzpids or not t.get("kz") or "stats" not in t:
                continue
            kzp = kzpids[0]
            kz = part[kzp]
            ver = short(m["gameVersion"])
            if ver not in kit or ver not in leth:
                stat["kz version missing static data"] += 1
                continue
            stat["kz jungle games"] += 1
            ev = t["events"]
            enemy_jg = jg[300 - kz["teamId"]]
            g = {"matchId": t["matchId"], "player": kz["puuid"][:12], "win": int(kz["win"]), "version": ver,
                 "kills": kz["kills"], "deaths": kz["deaths"], "assists": kz["assists"], "duration": m["gameDuration"],
                 "keystone": kz["keystone"], "kzKills": 0, "solo": 0, "noAssist": 0, "isoQ": 0, "plainQ": 0,
                 "gd": {mi: fr[str(kzp)][0] - fr[str(enemy_jg)][0] for mi, fr in enumerate(t["frames"])
                        if str(kzp) in fr and str(enemy_jg) in fr}}
            # evolves
            evo = [(e["timestamp"], SLOT.get(e["skillSlot"])) for e in ev
                   if e["type"] == "SKILL_LEVEL_UP" and e.get("participantId") == kzp and e.get("levelUpType") == "EVOLVE"]
            g["evolves"] = [s for _, s in evo]
            g["evolveMin"] = [round(ts / 60000, 1) for ts, _ in evo]
            items_ts = [e for e in ev if e["type"].startswith("ITEM_")]
            kst = champ[ver]["Khazix"]
            for e in ev:
                if e["type"] != "CHAMPION_KILL":
                    continue
                vdr = e.get("victimDamageReceived") or []
                mine = [x for x in vdr if x.get("participantId") == kzp]
                if e.get("killerId") == kzp:
                    g["kzKills"] += 1
                    champs_dmg = {x["participantId"] for x in vdr if x.get("type") == "OTHER" and 1 <= x["participantId"] <= 10}
                    if not e.get("assistingParticipantIds"):
                        g["noAssist"] += 1
                        if champs_dmg <= {kzp}:
                            g["solo"] += 1
                if not mine:
                    continue
                ts = e["timestamp"]
                f = ts // 60000
                victim = e["victimId"]
                vic = part[victim]
                try:
                    ks = t["stats"][f][str(kzp)]["c"]
                    vs = t["stats"][f][str(victim)]["c"]
                    kzlvl = t["frames"][f][str(kzp)][2]
                    vlvl = t["frames"][f][str(victim)][2]
                except (IndexError, KeyError, TypeError):
                    stat["kill without frame"] += 1
                    continue
                qrank = sum(1 for x in ev if x["type"] == "SKILL_LEVEL_UP" and x.get("participantId") == kzp
                            and x.get("skillSlot") == 1 and x.get("levelUpType") == "NORMAL" and x["timestamp"] < ts)
                bought = any(x.get("participantId") == kzp and f * 60000 <= x["timestamp"] < ts for x in items_ts)
                inv = inventory(ev, kzp, ts)
                lt = sum(leth[ver].get(i, 0) for i in set(inv))
                # Sudden Impact gave 9 lethality for 5 s after a leap/stealth until 14.10 (then true damage, ddragon
                # runesReforged). His E/R almost always trigger it before the kill; without this the pre-14.10 Q
                # ratios sit ~5 % high.
                if vkey(ver) < (14, 10) and 8143 in (kz.get("perks") or []):
                    lt += 9
                bad = ks["attackDamage"] - grow(kst["attackdamage"], kst["attackdamageperlevel"], kzlvl)
                vst = champ[ver].get(vic["championName"])
                varm = vs["armor"]
                vbonus = max(0.0, varm - grow(vst["armor"], vst["armorperlevel"], vlvl)) if vst else 0.0
                arm = varm * (1 - ks["armorPenPercent"] / 100) - vbonus * ks.get("bonusArmorPenPercent", 0) / 100
                flat = lt if vkey(ver) >= (14, 1) else lt * (0.6 + 0.4 * vlvl / 18)
                arm = max(0.0, arm - flat) if arm > 0 else arm
                mult = 100 / (100 + arm) if arm >= 0 else 2 - 100 / (100 - arm)
                k = kit[ver]
                q1 = (k["base"][qrank - 1] + k["ratio"] * bad) * mult if qrank else None
                qdmg = sum(x["physicalDamage"] for x in mine if x["spellName"] in Q_SPELLS)
                by = C.Counter()
                for x in mine:
                    nm = x["spellName"] or "(item/rune)"
                    nm = {"khazixqlong": "khazixq", "khazixwlong": "khazixw", "khazixelong": "khazixe",
                          "khazixbasicattack2": "khazixbasicattack"}.get(nm, nm)
                    by[nm] += x["physicalDamage"] + x["magicDamage"] + x["trueDamage"]
                tot = sum(by.values())
                others = {x["participantId"] for x in vdr if x.get("type") == "OTHER" and 1 <= x["participantId"] <= 10
                          and x["participantId"] != kzp}
                row = {"matchId": t["matchId"], "player": g["player"], "win": g["win"], "t": round(ts / 60000, 2),
                       "killer": e.get("killerId") == kzp, "victim": vic["championName"], "vpos": vic["teamPosition"],
                       "qrank": qrank, "bAD": round(bad), "leth": lt, "vArmor": varm, "effArmor": round(arm, 1),
                       "vHpMax": vs["healthMax"], "q1": q1 and round(q1, 1), "qDmg": qdmg, "kzDmg": tot,
                       "by": dict(by), "othersDamaged": len(others), "boughtSinceFrame": bought, "ver": ver}
                if q1 and qdmg:
                    row["ratio"] = round(qdmg / q1, 3)
                    if row["killer"] and not bought:
                        if 0.9 <= row["ratio"] <= 1.1:
                            g["plainQ"] += 1
                        elif 2.0 <= row["ratio"] <= 2.25:
                            g["isoQ"] += 1
                kills.append(row)
            games.append(g)

    res = {"counts": dict(stat), "nGames": len(games), "nKillsWithKzDamage": len(kills)}
    res.update(p6(kills))
    res.update(p2(games, kills))
    res.update(p4_summary(p4, games))
    res.update(p3(games))
    (d3 / "analysis.json").write_text(json.dumps(res, indent=1))
    (d3 / "kz_kills.jsonl").write_text("\n".join(json.dumps(k) for k in kills) + "\n")
    (d3 / "kz_games.jsonl").write_text("\n".join(json.dumps(g) for g in games) + "\n")
    print(json.dumps({k: v for k, v in res.items() if k not in ("p4curves",)}, indent=1)[:20000])


def p6(kills):
    clean = [k for k in kills if k.get("ratio") and not k["boughtSinceFrame"]]
    hist = C.Counter(min(99, int(k["ratio"] / 0.05)) for k in clean)
    peaks = {}
    for name, lo, hi in (("~1.0 (one plain Q)", 0.9, 1.1), ("~2.0-2.25 (iso Q or 2 plain)", 2.0, 2.25),
                         ("~3.0-3.25", 3.0, 3.25), ("~4.0-4.4", 4.0, 4.4), ("<0.9", 0, 0.9)):
        sel = [k["ratio"] for k in clean if lo <= k["ratio"] < hi]
        peaks[name] = {"n": len(sel), "share": round(len(sel) / max(1, len(clean)), 3),
                       "median": round(sorted(sel)[len(sel) // 2], 3) if sel else None}
    # fine structure around 1 and 2.1
    near1 = sorted(k["ratio"] for k in clean if 0.8 <= k["ratio"] <= 1.2)
    near2 = sorted(k["ratio"] for k in clean if 1.8 <= k["ratio"] <= 2.4)
    solo = [k for k in kills if k["killer"] and k["othersDamaged"] == 0]
    share_hp = sorted(k["kzDmg"] / k["vHpMax"] for k in kills if k["killer"] and k["vHpMax"])
    comp = C.Counter()
    for k in solo:
        for nm, v in k["by"].items():
            comp[nm] += v
    totc = sum(comp.values())
    q = lambda xs, p: round(xs[int(p * (len(xs) - 1))], 3) if xs else None
    return {"p6": {
        "killsWithQ_clean": len(clean), "ratioHist005": {round(b * 0.05, 2): n for b, n in sorted(hist.items())},
        "peaks": peaks, "near1_quartiles": [q(near1, x) for x in (.25, .5, .75)],
        "near2_quartiles": [q(near2, x) for x in (.25, .5, .75)],
        "soloKills": len(solo),
        "soloKillDamageShare": {nm: round(v / totc, 3) for nm, v in comp.most_common(12)},
        "kzDamageShareOfVictimMaxHp_kills": {"n": len(share_hp), "p25": q(share_hp, .25), "median": q(share_hp, .5),
                                             "p75": q(share_hp, .75)},
    }}


def p2(games, kills):
    # per-kill shares, player-cluster bootstrap
    rows = [g for g in games if g["kzKills"]]
    tot = lambda gs: sum(g["kzKills"] for g in gs)
    share = lambda f: (lambda gs: sum(f(g) for g in gs) / max(1, tot(gs)))
    out = {}
    for name, f in (("noAssist", lambda g: g["noAssist"]), ("strict1v1", lambda g: g["solo"])):
        s = share(f)(rows)
        out[name] = {"share": round(s, 3), "ci95": [round(x, 3) for x in cluster_boot(rows, share(f), lambda g: g["player"])],
                     "kills": tot(rows)}
    # win relation: per game, solo-kill share among his kills (games with >= 3 kills), split at median
    rel = {}
    for name, f in (("strict1v1", lambda g: g["solo"]), ("isoQdetected", lambda g: g["isoQ"])):
        gs = [g for g in games if g["kzKills"] >= 3]
        xs = [f(g) / g["kzKills"] for g in gs]
        ys = [g["win"] for g in gs]
        a, b, se = logit_slope(xs, ys)
        # control for kills: residualize within kill-count bins (3-5, 6-8, 9+)
        strata = C.defaultdict(list)
        for g, x in zip(gs, xs):
            strata[min(2, (g["kzKills"] - 3) // 3)].append((x, g["win"]))
        within = {}
        for s_, v in sorted(strata.items()):
            hi = [w for x, w in v if x >= 0.5]
            lo = [w for x, w in v if x < 0.5]
            within[["3-5 kills", "6-8 kills", "9+ kills"][s_]] = {
                "wr_share>=50%": hi and round(100 * sum(hi) / len(hi), 1), "n_hi": len(hi),
                "wr_share<50%": lo and round(100 * sum(lo) / len(lo), 1), "n_lo": len(lo)}
        rel[name] = {"n": len(gs), "logitSlope": round(b, 2), "se": se and round(se, 2), "byKills": within}
    out["winRelation"] = rel
    # comparison: other assassin junglers' no-assist share comes from p4 data? (not stored) -> challenges soloKills
    return {"p2": out}


def p4_summary(p4, games):
    curves = {}
    for ch, mins in p4.items():
        n10 = len(mins.get(10, []))
        if n10 < 100:
            continue
        row = {"n": n10, "gold": {}, "xp": {}, "auc": {}, "slopePer1k": {}, "wr": None}
        wins = [w for *_, w in mins[10]]
        row["wr"] = round(100 * sum(wins) / len(wins), 1)
        for mi in (5, 8, 10, 12, 15, 20, 25):
            v = mins.get(mi, [])
            if len(v) < 60:
                continue
            row["gold"][mi] = mean_ci([x[0] for x in v])
            row["xp"][mi] = mean_ci([x[1] for x in v])
            row["auc"][mi] = r3(auc([x[0] for x in v], [x[3] for x in v]))
            a, b, se = logit_slope([x[0] / 1000 for x in v], [x[3] for x in v])
            row["slopePer1k"][mi] = (round(b, 3), se and round(se, 3))
        curves[ch] = row
    # rank Kha'Zix among junglers at each minute (gold diff and slope)
    rank = {}
    for mi in (5, 8, 10, 12, 15, 20, 25):
        cs = [(c, r["gold"][mi][0]) for c, r in curves.items() if mi in r["gold"]]
        cs.sort(key=lambda x: -x[1])
        sl = [(c, r["slopePer1k"][mi][0]) for c, r in curves.items() if mi in r["slopePer1k"]]
        sl.sort(key=lambda x: -x[1])
        rank[mi] = {"goldDiffRank": [i + 1 for i, (c, _) in enumerate(cs) if c == "Khazix"],
                    "of": len(cs), "slopeRank": [i + 1 for i, (c, _) in enumerate(sl) if c == "Khazix"],
                    "goldDiffMedianJungler": cs[len(cs) // 2][1] if cs else None}
    pooled = C.defaultdict(list)
    for ch, mins in p4.items():
        if ch == "Khazix":
            continue
        for mi, v in mins.items():
            pooled[mi].extend(v)
    pool = {}
    for mi in (5, 8, 10, 12, 15, 20, 25):
        v = pooled[mi]
        a, b, se = logit_slope([x[0] / 1000 for x in v], [x[3] for x in v])
        pool[mi] = {"slopePer1k": r3(b), "se": r3(se), "auc": r3(auc([x[0] for x in v], [x[3] for x in v])),
                    "n": len(v)}
    # Kha'Zix win rate by gold-diff bucket at 10 and 15
    buckets = {}
    for mi in (10, 15):
        v = p4["Khazix"].get(mi, [])
        bk = C.defaultdict(list)
        for gd, xp, cs, w in v:
            bk[max(-2, min(2, round(gd / 1000)))].append(w)
        buckets[mi] = {f"{k:+d}k": (round(100 * sum(x) / len(x), 1), len(x)) for k, x in sorted(bk.items())}
        vo = pooled[mi]
        bo = C.defaultdict(list)
        for gd, xp, cs, w in vo:
            bo[max(-2, min(2, round(gd / 1000)))].append(w)
        buckets[f"others_{mi}"] = {f"{k:+d}k": (round(100 * sum(x) / len(x), 1), len(x)) for k, x in sorted(bo.items())}
    return {"p4": {"khazix": curves.get("Khazix"), "rank": rank, "otherJunglersPooled": pool, "wrByGoldDiff": buckets,
                   "nJunglerChamps": len(curves)}, "p4curves": curves}


def p3(games):
    first = C.defaultdict(list)
    order = C.Counter()
    for g in games:
        if g["evolves"]:
            first[g["evolves"][0]].append(g)
            order["".join(g["evolves"][:3])] += 1
    out = {"firstEvolve": {}, "orders3": order.most_common(8), "nWithEvolve": sum(len(v) for v in first.values())}
    for s, gs in first.items():
        mins = sorted(g["evolveMin"][0] for g in gs)
        gd = [g["gd"].get(str(int(g["evolveMin"][0]))) or g["gd"].get(int(g["evolveMin"][0])) for g in gs]
        gd = [x for x in gd if x is not None]
        out["firstEvolve"][s] = {"n": len(gs), "wr": round(100 * sum(g["win"] for g in gs) / len(gs), 1),
                                 "medianMinute": mins[len(mins) // 2],
                                 "goldDiffAtEvolve": mean_ci(gd)}
    # second evolve conditional on first Q
    sec = C.defaultdict(list)
    for g in games:
        if len(g["evolves"]) >= 2:
            sec["".join(g["evolves"][:2])].append(g)
    out["firstTwo"] = {}
    for k, gs in sorted(sec.items(), key=lambda x: -len(x[1])):
        if len(gs) < 15:
            continue
        gd = [g["gd"].get(int(g["evolveMin"][1])) for g in gs]
        gd = [x for x in gd if x is not None]
        # adjust: win ~ golddiff at 2nd evolve, compare residual by group
        out["firstTwo"][k] = {"n": len(gs), "wr": round(100 * sum(g["win"] for g in gs) / len(gs), 1),
                              "medianMinute2nd": sorted(g["evolveMin"][1] for g in gs)[len(gs) // 2],
                              "goldDiffAt2nd": mean_ci(gd)}
    return {"p3": out}


if __name__ == "__main__":
    main()
