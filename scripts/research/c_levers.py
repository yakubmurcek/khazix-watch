"""Per-rank "how to climb with Kha'Zix" levers from our own math (research, stdlib only; reads caches, writes JSON).

    python3 c_levers.py <climb cache> <deep2 cache> <deep3 dir> <out json>

Data: Lolalytics jungle build pages per base tier (iron .. master_plus) for Kha'Zix 16.13-16.23 and 8 control
junglers 16.21-16.23 (c_fetch.py), Kha'Zix build-team per tier 16.21-16.23 (c_fetch.py + deep2 cache), 2023-24 EUW
match timelines (deep3, no ranks) for what a gold lead is worth.

Method
- Rank groups: Iron-Silver, Gold-Plat, Emerald, Diamond, Master+ (sums of disjoint base tiers).
- Main window 16.21-16.23 (current meta, same as the controls); 16.13-16.20 is a replication window for Kha-only
  levers. Every contrast is computed per (tier, patch) stratum and pooled inverse-variance, so a choice that is
  more common in Iron than in Silver is not blamed for Iron's lower win rate.
- Effect = win-rate points, option A minus option B in the same games' rank and patch (binomial SE per side).
  Bans: gain per game = meet share x (his WR in other games - his WR vs X), empirical-Bayes shrunk across enemies.
- Kha-specific = the same contrast on Kha minus the mean of the controls (Lee Sin, Viego, Jarvan IV, Graves,
  Rengar, Naafiri, Talon, Nocturne), sampling SE; flag only when that difference survives BH in its own family.
- Benjamini-Hochberg q = 0.05 over EVERY primary test in every rank and family (one family), reported or not.
"""
import json
import math
import os
import statistics as st
import sys

CLIMB, D2, D3, OUT = sys.argv[1:5]
KHA = 121
CONTROLS = [64, 234, 59, 104, 107, 950, 91, 56]
ASSASSIN_CTRL = {107, 950, 91, 56}
GROUPS = {"Iron-Silver": ["iron", "bronze", "silver"], "Gold-Plat": ["gold", "platinum"], "Emerald": ["emerald"],
          "Diamond": ["diamond"], "Master+": ["master_plus"]}
MAIN = (21, 22, 23)
REP = tuple(range(13, 21))
ENGAGE = {12, 89, 111, 526, 497}            # Alistar, Leona, Nautilus, Rell, Rakan (fixed in d2_peel from kits)
PEEL = {201, 44, 117, 40, 902, 888}         # Braum, Taric, Lulu, Janna, Milio, Renata Glasc
MID_ZY = {238, 157}                         # Zed, Yasuo (H9 Emerald+ finding)
AP_BOT = {101, 115, 161, 910, 99, 63, 50, 147}  # Xerath, Ziggs, Vel'Koz, Hwei, Lux, Brand, Swain, Seraphine bot
KEYSTONES = {8005: "Press the Attack", 8008: "Lethal Tempo", 8021: "Fleet Footwork", 8010: "Conqueror",
             8112: "Electrocute", 8128: "Dark Harvest", 9923: "Hail of Blades", 8214: "Summon Aery",
             8229: "Arcane Comet", 8230: "Phase Rush", 8437: "Grasp of the Undying", 8439: "Aftershock",
             8465: "Guardian", 8351: "Glacial Augment", 8360: "Unsealed Spellbook", 8369: "First Strike"}
PETS = {1101: "Scorchclaw (red pet)", 1102: "Gustwalker (blue pet)", 1103: "Mosstomper (green pet)"}
SPELLS = {"4_11": "Flash + Smite", "6_11": "Ghost + Smite", "11_14": "Ignite + Smite"}
BUCKETS = {"1": "0-15", "2": "15-20", "3": "20-25", "4": "25-30", "5": "30-35", "6": "35-40", "7": "40+"}
REACTIVE = {6695, 3033, 3123, 6609, 3156}
MIN_STRATUM = 30


def load(p):
    if not os.path.exists(p):
        return None
    with open(p) as f:
        v = json.load(f)
    return None if not v or (isinstance(v, dict) and ("error" in v or v.get("status") == 404)) else v


champs = load(os.path.join(D2, "champions.json"))
NAME = {int(c["key"]): c["name"] for c in champs.values()}
items_names = {}
for p in (os.path.join(os.path.dirname(D2), "..", "h4", "data", "items.json"),):
    v = load(p)
    if v:
        items_names = {int(k): (x["name"] if isinstance(x, dict) else x) for k, x in (v.get("data", v)).items()}


def iname(i):
    return items_names.get(i, str(i))


def build(cid, tier, n):
    return load(os.path.join(CLIMB, f"build_{cid}_{tier}_16_{n}.json"))


def team(tier, n):
    return load(os.path.join(CLIMB, f"team_121_{tier}_16_{n}.json")) or load(os.path.join(D2, f"team_121_{tier}_16_{n}.json"))


def p2(z):
    return math.erfc(abs(z) / math.sqrt(2))


def bh(ps, q=0.05):
    order = sorted(range(len(ps)), key=lambda i: ps[i])
    k = max([r + 1 for r, i in enumerate(order) if ps[i] <= q * (r + 1) / len(ps)], default=0)
    return set(order[:k])


def pool(strata):
    """strata: [(winsA, gamesA, winsB, gamesB)] -> (A - B in points, se, games A, games B) pooled inverse-variance."""
    num = den = 0.0
    ga = gb = 0
    for wa, na, wb, nb in strata:
        if na < MIN_STRATUM or nb < MIN_STRATUM:
            continue
        pa, pb = wa / na, wb / nb
        v = 1e4 * (max(pa * (1 - pa), 0.01) / na + max(pb * (1 - pb), 0.01) / nb)
        num += 100 * (pa - pb) / v
        den += 1 / v
        ga += na
        gb += nb
    if not den:
        return None
    return num / den, math.sqrt(1 / den), ga, gb


def split(rows, inA, inB=None):
    """rows: [(key, wr, games)] partitioning the stratum's games. A = keys in inA, B = keys in inB (default rest)."""
    wa = na = wb = nb = 0.0
    for k, wr, g in rows:
        if k in inA:
            wa += wr * g / 100
            na += g
        elif inB is None or k in inB:
            wb += wr * g / 100
            nb += g
    return wa, na, wb, nb


# ---------- row extractors per page: list of (key, wr, games) partitioning the games (or a choice block) ----------

def enemy_rows(lane):
    return lambda b: [(r[0], r[1], r[5]) for r in b["enemy"].get(lane, []) if r[5] > 0]


def ally_rows(lane):
    return lambda t: [(r[0], r[1], r[5]) for r in t["team"].get(lane, []) if r[5] > 0]


def keystone_rows(b):
    return [(int(k), v[0][1], v[0][2]) for k, v in b["runes"]["stats"].items()
            if k.isdigit() and int(k) in KEYSTONES and v and v[0][2]]


def pet_rows(b):
    return [(r[0], r[1], r[3]) for r in b["startItem"] if r[0] in PETS]


def spell_rows(b):
    return [(r[0], r[1], r[3]) for r in b["spells"]]


def skill_rows(b):
    return [(r[0], r[1], r[3]) for r in b["skillOrder"]]


def time_rows(b):
    return [(k, 100 * b["timeWin"][k] / g, g) for k, g in b["time"].items() if g]


def item_rows(slot):
    return lambda b: [(r[0], r[1], r[3]) for r in b.get(slot, []) if r[3]]


def contrast(cid, tiers, patches, getter, A, B=None, src=build):
    strata = []
    for t in tiers:
        for n in patches:
            pg = src(cid, t, n) if src is build else src(t, n)
            if not pg:
                continue
            try:
                rows = getter(pg)
            except (KeyError, TypeError, IndexError):
                continue
            strata.append(split(rows, A, B))
    return pool(strata)


def did(kha, tiers, getter, A, B=None, exclude=(), min_ctrl=4):
    """Kha's contrast minus the mean of the controls' same contrast (main window). Returns (diff, se, ctrl list)."""
    cs = {}
    for c in CONTROLS:
        if c in exclude:
            continue
        r = contrast(c, tiers, MAIN, getter, A, B)
        if r and r[2] >= 300:
            cs[c] = r
    if len(cs) < min_ctrl or not kha:
        return None
    m = st.mean(v[0] for v in cs.values())
    se_m = math.sqrt(sum(v[1] ** 2 for v in cs.values())) / len(cs)
    d = kha[0] - m
    rank = sorted([kha[0]] + [v[0] for v in cs.values()]).index(kha[0]) + 1
    ass = [v[0] for c, v in cs.items() if c in ASSASSIN_CTRL]
    sd = st.stdev(v[0] for v in cs.values())
    # se: sampling only; seSpread adds the real spread between junglers, so "Kha-specific" means outside the
    # normal range of junglers, not just different from their average
    return {"diff": d, "se": math.sqrt(kha[1] ** 2 + se_m ** 2), "seSpread": math.sqrt(kha[1] ** 2 + se_m ** 2 + sd ** 2),
            "ctrlMean": m, "ctrlSd": sd,
            "khaRank": rank, "of": len(cs) + 1, "assassinMean": st.mean(ass) if ass else None, "n": len(cs)}


def total_games(cid, tiers, patches):
    g = 0
    for t in tiers:
        for n in patches:
            b = build(cid, t, n)
            if b:
                g += b["n"]
    return g


tests = []   # every primary test, all ranks and families
dtests = []  # every Kha-specific (DiD) test


def add(rank, family, lever, est, applies, note, d=None, rep=None, games=None, per_game=None, ci=None, z=None):
    e, se, ga, gb = est
    zz = z if z is not None else e / se
    row = {"rank": rank, "family": family, "lever": lever, "effect": round(e, 2),
           "ci_low": round((ci or (e - 1.96 * se, e + 1.96 * se))[0], 2),
           "ci_high": round((ci or (e - 1.96 * se, e + 1.96 * se))[1], 2), "games": int(games or ga),
           "applies": round(applies, 4), "per_game": round(per_game if per_game is not None else e * applies, 3),
           "p": p2(zz), "note": note}
    if d:
        row["vsControls"] = {"diff": round(d["diff"], 2), "se": round(d["se"], 2), "ctrlMean": round(d["ctrlMean"], 2),
                             "ctrlSd": round(d["ctrlSd"], 2), "khaRankLowFirst": f"{d['khaRank']}/{d['of']}",
                             "assassinCtrlMean": d["assassinMean"] and round(d["assassinMean"], 2)}
        row["vsControls"]["seSpread"] = round(d["seSpread"], 2)
        row["vsControls"]["controls"] = d["n"]
        row["_dp"] = p2(d["diff"] / d["seSpread"])
        row["_dps"] = p2(d["diff"] / d["se"])
        row["_extreme"] = d["khaRank"] in (1, d["of"])
        dtests.append(row)
    if rep:
        row["replication_16_13_20"] = {"effect": round(rep[0], 2), "se": round(rep[1], 2), "games": int(rep[2]),
                                       "ok": (rep[0] * e > 0 and p2(rep[0] / rep[1]) < 0.05)}
    tests.append(row)
    return row


def choice_family(rank, tiers, family, getter, names, min_share=0.01, min_games=500, kha_only=False, notes=None,
                  minute_adj=None, min_ctrl=4):
    """Mutually exclusive choices: each option vs the group's most common option."""
    tot = {}
    for t in tiers:
        for n in MAIN:
            b = build(KHA, t, n)
            if b:
                for k, wr, g in getter(b):
                    tot[k] = tot.get(k, 0) + g
    if not tot:
        return
    allg = sum(tot.values())
    main = max(tot, key=tot.get)
    for k, g in sorted(tot.items(), key=lambda x: -x[1]):
        if k == main or g < min_games or g / allg < min_share or (isinstance(names, dict) and k not in names):
            continue
        est = contrast(KHA, tiers, MAIN, getter, {k}, {main})
        if not est:
            continue
        rep = contrast(KHA, tiers, REP, getter, {k}, {main})
        note = f"vs {nm(names, main)} (most common, {100 * tot[main] / allg:.0f}% of games); {nm(names, k)} {100 * g / allg:.1f}%"
        if notes:
            note += "; " + notes(k)
        if minute_adj:
            adj, txt = minute_adj(k, main)
            est = (est[0] - adj, est[1], est[2], est[3])
            note += txt
        d = None if kha_only else did(est, tiers, getter, {k}, {main}, min_ctrl=min_ctrl)
        add(rank, family, f"{nm(names, k)} instead of {nm(names, main)}", est, 1.0, note, d=d, rep=rep)


def nm(names, k):
    if names is None:
        return str(k)
    if callable(names):
        return names(k)
    return names.get(k, str(k))


def item_minutes(tiers, slot):
    """Games-weighted completion minute per item in this slot, and Kha's WR-per-minute slope over finished items
    (popularItem) in the group: the survivorship/being-ahead tilt that later items get for free."""
    mins, pts = {}, {}
    for t in tiers:
        for n in MAIN:
            b = build(KHA, t, n)
            if not b:
                continue
            for r in b.get(slot, []):
                if r[3] and len(r) > 4 and r[4]:
                    a = mins.setdefault(r[0], [0.0, 0])
                    a[0] += r[4] * r[3]
                    a[1] += r[3]
            for r in b["popularItem"]:
                if r[3] >= 500 and len(r) > 4 and r[4]:
                    a = pts.setdefault(r[0], [0.0, 0.0, 0])
                    a[0] += r[1] * r[3]
                    a[1] += r[4] * r[3]
                    a[2] += r[3]
    m = {k: s / g for k, (s, g) in mins.items() if g}
    xs = [(s1 / g, s2 / g, g) for s1, s2, g in pts.values() if g >= 2000]
    sw = sum(g for *_, g in xs)
    mx = sum(x * g for _, x, g in xs) / sw
    my = sum(y * g for y, _, g in xs) / sw
    slope = sum(g * (x - mx) * (y - my) for y, x, g in xs) / sum(g * (x - mx) ** 2 for _, x, g in xs)
    return m, slope


def skill_baseline(rank, tiers):
    """Deviating from the default max order: each control's 2nd most common skill order vs its most common. If
    every jungler's deviators win ~+1, Kha's QEW edge is the same "players who deviate know more" selection."""
    row = next((t for t in tests if t["rank"] == rank and t["family"] == "skill order" and t["applies"] == 1.0), None)
    if not row:
        return
    cs = {}
    for c in CONTROLS:
        tot = {}
        for t in tiers:
            for n in MAIN:
                b = build(c, t, n)
                if b:
                    for k, wr, g in skill_rows(b):
                        tot[k] = tot.get(k, 0) + g
        if len(tot) < 2:
            continue
        first, second = sorted(tot, key=tot.get, reverse=True)[:2]
        r = contrast(c, tiers, MAIN, skill_rows, {second}, {first})
        if r and r[2] >= 300:
            cs[c] = (r, first, second, tot[second] / sum(tot.values()))
    if len(cs) < 4:
        return
    vals = [v[0][0] for v in cs.values()]
    m, sd = st.mean(vals), st.stdev(vals)
    se_m = math.sqrt(sum(v[0][1] ** 2 for v in cs.values())) / len(cs)
    se = row["ci_high"] - row["effect"]
    se = se / 1.96
    d = {"diff": row["effect"] - m, "se": math.sqrt(se ** 2 + se_m ** 2), "seSpread": math.sqrt(se ** 2 + se_m ** 2 + sd ** 2),
         "ctrlMean": m, "ctrlSd": sd, "khaRank": sorted(vals + [row["effect"]]).index(row["effect"]) + 1,
         "of": len(cs) + 1, "assassinMean": st.mean([v[0][0] for c, v in cs.items() if c in ASSASSIN_CTRL] or [0]),
         "n": len(cs)}
    row["vsControls"] = {"diff": round(d["diff"], 2), "se": round(d["se"], 2), "ctrlMean": round(m, 2),
                         "ctrlSd": round(sd, 2), "khaRankLowFirst": f"{d['khaRank']}/{d['of']}",
                         "assassinCtrlMean": round(d["assassinMean"], 2), "seSpread": round(d["seSpread"], 2),
                         "controls": len(cs), "baseline": "each control's 2nd most common skill order vs its most common: " +
                         ", ".join(f"{NAME[c]} {v[2]} vs {v[1]} {v[0][0]:+.2f} ({100 * v[3]:.0f}%)" for c, v in cs.items())}
    row["_dp"] = p2(d["diff"] / d["seSpread"])
    row["_dps"] = p2(d["diff"] / d["se"])
    row["_extreme"] = d["khaRank"] in (1, d["of"])
    dtests.append(row)


# ------------------------------------------------------------------ run per rank
summary = {}
for rank, tiers in GROUPS.items():
    G = total_games(KHA, tiers, MAIN)
    Grep = total_games(KHA, tiers, REP)
    wins = sum(build(KHA, t, n)["header"]["wr"] * build(KHA, t, n)["n"] / 100 for t in tiers for n in MAIN if build(KHA, t, n))
    avg = sum(build(KHA, t, n)["avg"] * build(KHA, t, n)["n"] / 100 for t in tiers for n in MAIN if build(KHA, t, n))
    summary[rank] = {"games": G, "gamesRep": Grep, "wr": round(100 * wins / G, 2), "rankAvgWr": round(100 * avg / G, 2)}

    # --- bans: every enemy in every lane with >= 300 games (any champion can be banned); shrunk within lane
    LANE_NAME = {"jungle": "jungle", "support": "support", "middle": "mid", "top": "top", "bottom": "bot"}
    for lane, lab in LANE_NAME.items():
        er = enemy_rows(lane)
        meet = {}
        for t in tiers:
            for n in MAIN:
                b = build(KHA, t, n)
                if b:
                    for k, wr, g in er(b):
                        meet[k] = meet.get(k, 0) + g
        ban = []
        for k, g in meet.items():
            if g < 300 or k == KHA:
                continue
            est = contrast(KHA, tiers, MAIN, er, {k})
            if est:
                ban.append((k, g, est))
        if len(ban) < 5:
            continue
        # empirical Bayes across enemies in this lane: true spread of (WR vs X - rest)
        v = [e[0] for _, _, e in ban]
        noise = st.mean(e[1] ** 2 for _, _, e in ban)
        tau2 = max(st.pvariance(v) - noise, 1e-6)
        for k, g, est in ban:
            share = g / G
            B = tau2 / (tau2 + est[1] ** 2)
            post, post_sd = B * est[0], math.sqrt(B) * est[1]
            gain, gain_sd = -share * post, share * post_sd
            rep = contrast(KHA, tiers, REP, er, {k})
            d = did(est, tiers, er, {k}, exclude={k} if lane == "jungle" else ())
            add(rank, "ban", f"Ban {NAME.get(k, k)} ({lab})", (gain, share * est[1], g, 0), share,
                f"meet {100 * share:.1f}% of games; his WR vs {NAME.get(k, k)} {est[0]:+.2f} +- {1.96 * est[1]:.2f} vs his "
                f"other games (shrunk {post:+.2f}); effect = shrunk gain per game of banning; vsControls = his "
                "(WR vs X - rest) minus other junglers' (a strong champion every jungler loses to is a generic ban)",
                d=d, rep=(-share * rep[0], share * rep[1], rep[2]) if rep else None, games=g, per_game=gain,
                ci=(gain - 1.96 * gain_sd, gain + 1.96 * gain_sd), z=-est[0] / est[1])

    # --- draft: enemy supports (sets + single supports >= 1000 games), enemy mid/bot single champions not scanned
    sup = {}
    for t in tiers:
        for n in MAIN:
            b = build(KHA, t, n)
            if b:
                for k, wr, g in enemy_rows("support")(b):
                    sup[k] = sup.get(k, 0) + g
    for label, S in (("enemy engage support (Alistar, Leona, Nautilus, Rell, Rakan)", ENGAGE),
                     ("enemy peel support (Braum, Taric, Lulu, Janna, Milio, Renata)", PEEL)):
        est = contrast(KHA, tiers, MAIN, enemy_rows("support"), S)
        rep = contrast(KHA, tiers, REP, enemy_rows("support"), S)
        d = did(est, tiers, enemy_rows("support"), S)
        add(rank, "draft", label, est, est[2] / G,
            "his WR when the enemy support is in the set vs other supports; set fixed from kits in d2_peel before "
            "looking; found on Emerald+ 16.21-23 (Emerald here is not independent of that)", d=d, rep=rep)
    # single enemy supports: tested once, as bans (same contrast)

    # --- draft: teammates (Kha build-team only, 16.21-23; no control teammate pages)
    def tcontrast(lane, S, patches=MAIN):
        """Lolalytics d2 synergy (both champions' strength removed): games-weighted d2 of the set minus the rest,
        per (tier, patch) stratum, pooled inverse-variance (d2_peel index)."""
        num = den = 0.0
        ga = gb = 0
        for t in tiers:
            for n in patches:
                tm = team(t, n)
                if not tm:
                    continue
                rows = [r for r in tm["team"].get(lane, []) if r[5] > 0]
                a = [(r[3], r[5]) for r in rows if r[0] in S]
                b = [(r[3], r[5]) for r in rows if r[0] not in S]
                na, nb = sum(g for _, g in a), sum(g for _, g in b)
                if na < MIN_STRATUM or nb < MIN_STRATUM:
                    continue
                dlt = sum(v * g for v, g in a) / na - sum(v * g for v, g in b) / nb
                var = 2500 / na + 2500 / nb
                num += dlt / var
                den += 1 / var
                ga += na
                gb += nb
        return (num / den, math.sqrt(1 / den), ga, gb) if den else None
    tg = {}
    for t in tiers:
        for n in MAIN:
            tm = team(t, n)
            if tm:
                for k, wr, g in ally_rows("support")(tm):
                    tg[k] = tg.get(k, 0) + g
    TG = sum(tg.values()) or 1
    for label, lane, S in (("ally Braum", "support", {201}), ("ally peel support", "support", PEEL),
                           ("ally engage support", "support", ENGAGE), ("ally Zed or Yasuo mid", "middle", MID_ZY),
                           ("ally AP mage bot lane", "bottom", AP_BOT)):
        est = tcontrast(lane, S)
        if not est:
            continue
        add(rank, "draft", label, est, est[2] / (est[2] + est[3]),
            "synergy (Lolalytics d2: both champions' own strength removed) with this teammate vs other teammates in "
            "that lane; assassin-wide per H9 at Emerald+, not re-checked per rank (no control teammate pages)")
    for k, g in tg.items():
        if g < 1000 or k == 201:
            continue
        est = tcontrast("support", {k})
        if est:
            add(rank, "draft", f"ally support {NAME.get(k, k)}", est, g / TG,
                "synergy (d2, strengths removed) vs other supports; no controls")

    # --- choices
    choice_family(rank, tiers, "keystone", keystone_rows, KEYSTONES,
                  notes=lambda k: "self-selected (who takes it, into what): not a randomized effect")
    choice_family(rank, tiers, "pet", pet_rows, PETS,
                  notes=lambda k: "raw per rank (enemy not fixed); H13 at Emerald+ with enemy fixed: Mosstomper +2.1 +- 0.8")
    choice_family(rank, tiers, "summoners", spell_rows, SPELLS)
    choice_family(rank, tiers, "skill order", skill_rows, None, kha_only=True,
                  notes=lambda k: "likely win-more selection (max E when ahead / safe), players say so")
    skill_baseline(rank, tiers)
    for slot, fam in (("item1", "first item"), ("item2", "second item")):
        mins, slope = item_minutes(tiers, slot)

        def adj(k, main, mins=mins, slope=slope, slot=slot):
            dm = mins.get(k, 0) - mins.get(main, 0)
            txt = (f"; finished {mins.get(k, 0):.1f} vs {mins.get(main, 0):.1f} min, adjusted {-slope * dm:+.2f} "
                   f"(his {slope:.2f} pts/min over finished items)")
            if slot == "item2":
                txt += "; second item: bought when ahead / reacting to the game, read with care"
            if k in REACTIVE:
                txt += "; reactive item (bought into specific enemies)"
            return slope * dm, txt
        choice_family(rank, tiers, fam, item_rows(slot), iname, min_share=0.02, minute_adj=adj, min_ctrl=3)

    # --- pace: WR in games of each length vs his other games, and vs controls
    for k, lab in BUCKETS.items():
        est = contrast(KHA, tiers, MAIN, time_rows, {k})
        if not est:
            continue
        rep = contrast(KHA, tiers, REP, time_rows, {k})
        d = did(est, tiers, time_rows, {k})
        add(rank, "descriptive", f"games ending {lab} min", est, est[2] / G,
            "his WR in games of this length vs his other games (descriptive: when he is weakest, not a button); "
            "vsControls = same profile minus the 8 control junglers'", d=d, rep=rep)

# ------------------------------------------------------------------ lead worth (2023-24 match data, no ranks)
games = [json.loads(x) for x in open(os.path.join(D3, "kz_games.jsonl"))]
an = json.load(open(os.path.join(D3, "analysis.json")))
ex = json.load(open(os.path.join(D3, "extra.json")))


def logit_fit(xs, ys, it=50):
    a = b = 0.0
    for _ in range(it):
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
        a += (hbb * ga - hab * gb) / det
        b += (haa * gb - hab * ga) / det
    return a, b


import random  # noqa: E402
random.seed(7)
lead = {}
for mi in ("10", "15"):
    rows = [(g["player"], g["gd"][mi] / 1000, g["win"]) for g in games if mi in g["gd"]]
    a, b = logit_fit([x for _, x, _ in rows], [y for *_, y in rows])
    players = sorted({p for p, *_ in rows})
    by = {}
    for r in rows:
        by.setdefault(r[0], []).append(r)
    bs = []
    for _ in range(400):  # cluster bootstrap by player: ~10 seed accounts play 2/3 of the games
        smp = [r for p in random.choices(players, k=len(players)) for r in by[p]]
        bs.append(logit_fit([x for _, x, _ in smp], [y for *_, y in smp], it=25))
    pts = lambda a_, b_: 100 * (1 / (1 + math.exp(-(a_ + b_))) - 1 / (1 + math.exp(-a_)))  # 0 -> +1k
    eff = pts(a, b)
    bse = st.stdev(pts(x, y) for x, y in bs)
    oth = an["p4"]["otherJunglersPooled"][mi]
    conv = next(r for r in ex["conversion"][mi]["table"] if r["champ"] == "Khazix")
    lead[mi] = {"est": eff, "se": bse, "n": len(rows), "players": len(players),
                "otherSlope": oth["slopePer1k"], "otherSe": oth["se"], "otherN": oth["n"],
                "slope": b, "slopeSe": st.stdev(y for _, y in bs), "resid": conv["residual"], "residSe": conv["se"],
                "meanGd": conv["meanGoldDiff"]}
def wil(p, n):
    k, z = p * n / 100, 1.96
    c = (k + z * z / 2) / (n + z * z)
    h = z * math.sqrt(k * (n - k) / n + z * z / 4) / (n + z * z)
    return f"{100 * (c - h):.0f}-{100 * (c + h):.0f}"


def ff(mi):
    w = an["p4"]["wrByGoldDiff"]
    k, o = w[mi], w[f"others_{mi}"]
    return "; WR by gold diff bucket (Kha vs other junglers, 95% Wilson): " + ", ".join(
        f"{b} {k[b][0]:.0f}% [{wil(*k[b])}] n {k[b][1]} vs {o[b][0]:.0f}%" for b in k)


for mi, L in lead.items():
    o_pts = 100 * (1 / (1 + math.exp(-L["otherSlope"])) - 0.5)
    add("All ranks (2023-24 EUW, no rank data)", "descriptive", f"Lead worth: +1,000 gold over the enemy jungler at {mi} min",
        (L["est"], L["se"], L["n"], 0), 1.0,
        f"Kha'Zix logit slope {L['slope']:.2f} +- {L['slopeSe']:.2f}/1k (cluster bootstrap by player, {L['players']} players) vs "
        f"other junglers pooled {L['otherSlope']:.2f} +- {L['otherSe']:.2f} (~{o_pts:.0f} pts per 1k, n {L['otherN']}); "
        f"he averages +{L['meanGd']} gold here yet wins {L['resid']:+.1f} +- {1.96 * L['residSe']:.1f} vs what his lead predicts "
        "(feast or famine: leads are worth MORE to him, but his even/behind games are worse); 470 games, mixed queues, "
        "~10 seed accounts, patches 13.6-14.24, no ranks" + ff(mi), games=L["n"], per_game=None)

# ------------------------------------------------------------------ multiple testing and output
keep = bh([t["p"] for t in tests])
dkeep = bh([t["_dp"] for t in dtests])
dk = {id(dtests[i]) for i in dkeep}
dskeep = {id(dtests[i]) for i in bh([t["_dps"] for t in dtests])}
for i, t in enumerate(tests):
    t["survives_fdr"] = i in keep
    t["kha_specific"] = id(t) in dk and (t["vsControls"]["diff"] * t["effect"] > 0 if t["family"] != "ban"
                                          else t["vsControls"]["diff"] * t["effect"] < 0)
    t["p"] = float(f"{t['p']:.3g}")
    same = "vsControls" in t and ((t["vsControls"]["diff"] * t["effect"] > 0) if t["family"] != "ban"
                                  else (t["vsControls"]["diff"] * t["effect"] < 0))
    t["kha_leaning"] = (not t["kha_specific"] and same and id(t) in dskeep and t.get("_extreme", False))
    for k in ("_dp", "_dps", "_extreme"):
        t.pop(k, None)
    rp = t.get("replication_16_13_20")
    if not t["survives_fdr"]:
        t["grade"] = "noise"
    elif rp and not rp["ok"]:
        t["grade"] = "not replicated on 16.13-20"
    elif t["kha_specific"]:
        t["grade"] = "kha-specific"
    elif t["kha_leaning"]:
        t["grade"] = "kha-leaning (most extreme of 9 junglers)"
    elif "vsControls" in t:
        t["grade"] = "within the jungler range"
    else:
        t["grade"] = "real, specificity unchecked"
    t["is_lever"] = t["family"] != "descriptive" and not (t["family"] == "ban" and t["effect"] <= 0)
    if t["family"] == "ban" and t["effect"] <= 0:
        t["note"] += "; negative = easy matchup, don't spend the ban here"

out = {"meta": {"generated": "2026-12-01", "source": "Lolalytics jungle build + build-team pages, per base tier; HF "
                "AngryBacteria/league_of_legends timelines (lead)", "window": "16.21-16.23 main, 16.13-16.20 replication",
                "controls": [NAME[c] for c in CONTROLS], "tests": len(tests), "survive": len(keep),
                "didTests": len(dtests), "didSurvive": len(dkeep), "bhQ": 0.05, "summary": summary,
                "fields": "effect/ci in win-rate points (ban: gain per game); applies = share of games the condition "
                          "holds (1 for a choice); per_game = effect x applies; survives_fdr = BH q .05 over every "
                          "test (beats sampling noise only; at 100k+ games most things do); kha_specific = outside the spread "
                          "of 8 control junglers on the same contrast (z on sqrt(se^2 + controls sd^2), BH over those "
                          "tests); kha_leaning = beats sampling noise vs the controls' mean (BH) and Kha is the most extreme of the 9 "
                          "junglers; grade combines these + replication on 16.13-20; is_lever false for descriptive rows "
                          "(game length, lead) and negative bans (easy matchups)"},
       "ranks": {}}
for t in tests:
    out["ranks"].setdefault(t.pop("rank"), []).append(t)
for r, rows in out["ranks"].items():
    order = ["kha-specific", "kha-leaning (most extreme of 9 junglers)", "real, specificity unchecked",
             "within the jungler range", "not replicated on 16.13-20", "noise"]
    rows.sort(key=lambda t: (not t["is_lever"], order.index(t["grade"]), -abs(t["per_game"])))
with open(OUT, "w") as f:
    json.dump(out, f, indent=1)
print(f"{len(tests)} tests, {len(keep)} survive BH; {len(dtests)} DiD tests, {len(dkeep)} survive")
for r, rows in out["ranks"].items():
    s = summary.get(r)
    print(f"\n== {r}" + (f": {s['games']} games 16.21-23, WR {s['wr']} vs rank avg {s['rankAvgWr']}" if s else ""))
    for t in rows:
        if not t["survives_fdr"]:
            continue
        vc = t.get("vsControls")
        print(f"  [{t['family']}] {t['lever']}: {t['effect']:+.2f} [{t['ci_low']:+.2f}, {t['ci_high']:+.2f}] n {t['games']} "
              f"applies {100 * t['applies']:.1f}% per-game {t['per_game']:+.3f}"
              + (f" | vs ctrl {vc['diff']:+.2f}+-{vc['se']:.2f} rank {vc['khaRankLowFirst']}" if vc else "")
              + (" KHA" if t["kha_specific"] else "")
              + (f" | rep {t['replication_16_13_20']['effect']:+.2f} {'ok' if t['replication_16_13_20']['ok'] else 'NO'}"
                 if t.get("replication_16_13_20") else ""))
