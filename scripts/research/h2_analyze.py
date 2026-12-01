"""H5-H9 analysis on the pages h2_fetch.py cached (plus the H1-H4 job's patch notes and lane=all tier lists).

    python3 h2_analyze.py <h2 cache dir> <shared pages dir> <out dir>

Prints every number the report uses and writes results.json to <out dir>. Standard library only.
"""
import json
import math
import os
import statistics as st
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import fetch  # noqa: E402
import insights  # noqa: E402

H2, PAGES, OUT = sys.argv[1:4]
P = list(range(13, 24))           # game versions 16.13 .. 16.23
T = list(zip(P, P[1:]))           # transitions
LANES = ["top", "jungle", "middle", "bottom", "support"]
TIERS = ["iron", "bronze", "silver", "gold", "platinum", "emerald", "diamond", "master_plus"]
GROUPS = {"low": TIERS[:4], "mid": TIERS[4:6], "high": TIERS[6:]}
KHA = "121"
res = {}


def load(d, name):
    p = os.path.join(d, name)
    if not os.path.exists(p):
        return None
    with open(p) as f:
        v = json.load(f)
    return None if not v or "error" in v else v


B = {n: load(H2, f"build_16_{n}.json") for n in P}
TEAM = {n: load(H2, f"team_16_{n}.json") for n in P}
JT = {n: load(H2, f"tl_jungle_16_{n}.json") for n in P}
RT = {(t, n): load(H2, f"tl_{t}_16_{n}.json") for t in TIERS for n in P}
TA = {n: load(PAGES, f"tl_all_16_{n}.json") for n in P}
NOTES = {n: load(PAGES, f"notes_26_{n}.json") for n in P + [24]}
champs = load(PAGES, "champions.json")
NAME = {c["key"]: c["name"] for c in champs.values()}
CID = {c["name"]: c["key"] for c in champs.values()}
CID.update({"Nunu & Willump": "20", "Wukong": "62"})


def label(n):
    return f"26.{n}"


def se(p, n):
    return math.sqrt(max(p, 1) * max(100 - p, 1) / n) if n else 99.0


def wmean(xs, ws):
    s = sum(ws)
    return sum(x * w for x, w in zip(xs, ws)) / s if s else float("nan")


def corr(x, y):
    mx, my = st.mean(x), st.mean(y)
    sxy = sum((a - mx) * (b - my) for a, b in zip(x, y))
    sxx = sum((a - mx) ** 2 for a in x)
    syy = sum((b - my) ** 2 for b in y)
    return sxy / math.sqrt(sxx * syy) if sxx and syy else float("nan")


def r_ci(r, n):
    """95% CI of a Pearson r (Fisher z)."""
    if n <= 3 or abs(r) >= 1:
        return (float("nan"), float("nan"))
    z, s = math.atanh(r), 1 / math.sqrt(n - 3)
    return (round(math.tanh(z - 1.96 * s), 2), round(math.tanh(z + 1.96 * s), 2))


def changed(n):
    """cid -> Riot's label (buff / nerf / change) for patch 16.n (notes 26.n)."""
    out = {}
    for e in (NOTES.get(n) or {}).get("champions", []):
        c = CID.get(e["name"])
        if c:
            out[c] = e["type"]
    return out


# ---------------------------------------------------------------- his patches
W = {n: B[n]["header"]["wr"] for n in P}
AVG = {n: B[n]["avg"] for n in P}
REL = {n: W[n] - AVG[n] for n in P}
G = {n: B[n]["n"] for n in P}
PR = {n: B[n]["header"]["pr"] for n in P}
dREL = {b: REL[b] - REL[a] for a, b in T}
SE_D = {b: math.sqrt(se(W[a], G[a]) ** 2 + se(W[b], G[b]) ** 2) for a, b in T}
var_d = st.pvariance(list(dREL.values()))
noise = st.mean(v * v for v in SE_D.values())
print("== his patch moves (WR - rank average)")
for a, b in T:
    print(f"  16.{a}->16.{b}: {dREL[b]:+.2f} (SE {SE_D[b]:.2f})  pick {PR[a]} -> {PR[b]}")
print(f"  var of moves {var_d:.4f} pts^2 (sd {math.sqrt(var_d):.2f}); mean SE^2 {noise:.4f}; "
      f"sampling share {noise / var_d:.0%}")
res["moves"] = {"var": var_d, "noise": noise, "noiseShare": noise / var_d,
                "d": {f"16.{b}": [round(dREL[b], 2), round(SE_D[b], 2)] for _, b in T}}


# ---------------------------------------------------------------- H5
def rows(n, lane, side="enemy"):
    src = B[n]["enemy"] if side == "enemy" else (TEAM[n] or {}).get("team", {})
    return {str(r[0]): r for r in src.get(lane, []) if r[5] > 0}


def shares(rs):
    tot = sum(r[4] for r in rs.values())
    return {c: r[4] / tot for c, r in rs.items()}


print("\n== identity check: sum(meet share x his WR vs them) vs his WR")
gap = []
for n in P:
    for lane in LANES:
        rs = rows(n, lane)
        s = shares(rs)
        calc = sum(s[c] * rs[c][1] for c in rs)
        gap.append((n, lane, calc - W[n], sum(r[5] for r in rs.values()) / G[n]))
for lane in LANES:
    g = [x[2] for x in gap if x[1] == lane]
    cov = [x[3] for x in gap if x[1] == lane]
    print(f"  {lane}: gap mean {st.mean(g):+.3f}, max |gap| {max(map(abs, g)):.3f}; rows cover {min(cov):.0%}-{max(cov):.0%} of games")
res["identityGap"] = {lane: round(max(abs(x[2]) for x in gap if x[1] == lane), 3) for lane in LANES}

# enemy overall WR from Delta 1 (= matchup WR - (100 - opponent's overall WR)), checked against the jungle tier list
chk = []
for n in P:
    for c, r in rows(n, "jungle").items():
        e = 100 - r[1] + r[2]
        t = (JT[n]["rows"].get(c) or {}).get("wr")
        if t and r[5] > 2000:
            chk.append(e - t)
print(f"\n== Delta1-implied enemy WR minus jungle tier list WR: mean {st.mean(chk):+.2f}, sd {st.pstdev(chk):.2f}, n {len(chk)}")
res["d1check"] = [round(st.mean(chk), 2), round(st.pstdev(chk), 2), len(chk)]


def pooled_m(lane, side="enemy"):
    """His pooled matchup (teammate) WR minus his WR on that patch, over all 11 patches, EB-shrunk to 0."""
    acc = {}
    for n in P:
        for c, r in rows(n, lane, side).items():
            a = acc.setdefault(c, [0.0, 0])
            a[0] += (r[1] - W[n]) * r[5]
            a[1] += r[5]
    items = [(c, v / g, g) for c, (v, g) in acc.items() if g > 0]
    spread, nz, used, sh = insights.shrink([(v, g) for _, v, g in items])
    t2 = spread ** 2
    PV[(side, lane)] = {c: t2 * (2500 / g) / (t2 + 2500 / g) for c, _, g in items}
    return {c: s for (c, _, _), s in zip(items, sh)}, spread, nz


PV = {}


M = {(side, lane): pooled_m(lane, side) for lane in LANES for side in ("enemy", "ally") if not (side == "ally" and lane == "jungle")}
print("\n== pooled shrunk matchup spread (sd of true effect / noise sd), pts")
for k, (_, sp, nz) in M.items():
    print(f"  {k}: {sp:.2f} / {nz:.2f}")


def mix(a, b, lane, side="enemy"):
    """Sum of (meet share change) x (his pooled shrunk WR vs them - his avg), and its sampling sd."""
    m = M[(side, lane)][0]
    ra, rb = rows(a, lane, side), rows(b, lane, side)
    sa, sb = shares(ra), shares(rb)
    v = sum((sb.get(c, 0) - sa.get(c, 0)) * m.get(c, 0) for c in set(sa) | set(sb))
    na = sum(r[5] for r in ra.values())
    nb = sum(r[5] for r in rb.values())
    pv = PV[(side, lane)]
    var = sum(m.get(c, 0) ** 2 * (sa.get(c, 0) * (1 - sa.get(c, 0)) / na + sb.get(c, 0) * (1 - sb.get(c, 0)) / nb)
              + (sb.get(c, 0) - sa.get(c, 0)) ** 2 * pv.get(c, 0) for c in set(sa) | set(sb))
    return v, math.sqrt(var)


def strength(a, b):
    """Enemy junglers got stronger/weaker everywhere: -(sum of avg meet share x change in their WR vs the average
    champion). Their WR is the one Delta 1 implies (all their jungle games, not only vs him)."""
    ra, rb = rows(a, "jungle"), rows(b, "jungle")
    sa, sb = shares(ra), shares(rb)
    v = 0.0
    for c in set(ra) & set(rb):
        ea = 100 - ra[c][1] + ra[c][2] - AVG[a]
        eb = 100 - rb[c][1] + rb[c][2] - AVG[b]
        v -= (sa[c] + sb[c]) / 2 * (eb - ea)
    return v


def raw_within(a, b, lane="jungle"):
    ra, rb = rows(a, lane), rows(b, lane)
    sa, sb = shares(ra), shares(rb)
    wa = sum(sa[c] * ra[c][1] for c in ra)
    wb = sum(sb[c] * rb[c][1] for c in rb)
    return wa, wb


print("\n== H5: his move vs the average champion, split (pts)")
print("  patch   move   mixJ  (sd)  strengthJ  himJ   mixOtherEnemy mixAlly   meta  meta/|move|")
h5 = {}
for a, b in T:
    mj, mjs = mix(a, b, "jungle")
    sj = strength(a, b)
    wa, wb = raw_within(a, b)
    move = dREL[b]
    # identity on the jungle rows: (wb - wa) - (AVG change) = move up to the identity gap
    him = move - mj - sj
    other = [mix(a, b, ln, sd) for ln in LANES if ln != "jungle" for sd in ("enemy", "ally")]
    mo = sum(mix(a, b, ln)[0] for ln in LANES if ln != "jungle")
    ma = sum(mix(a, b, ln, "ally")[0] for ln in LANES if ln != "jungle" and TEAM[a] and TEAM[b])
    draft_sd = math.sqrt(sum(x[1] ** 2 for x in other))
    meta = mj + sj
    h5[f"16.{b}"] = {"move": round(move, 2), "se": round(SE_D[b], 2), "mixJ": round(mj, 3), "mixJsd": round(mjs, 3),
                     "strengthJ": round(sj, 3), "him": round(him, 2), "mixOtherEnemy": round(mo, 3),
                     "mixAlly": round(ma, 3), "draft": round(mo + ma, 3), "draftSd": round(draft_sd, 3),
                     "meta": round(meta, 3), "metaAll": round(meta + mo + ma, 3)}
    print(f"  16.{b}  {move:+.2f}  {mj:+.3f} ({mjs:.3f})  {sj:+.3f}   {him:+.2f}   {mo:+.3f}       {ma:+.3f}   "
          f"{meta:+.3f}  {abs(meta) / max(abs(move), 0.05):.0%}")
mixes = [v["mixJ"] for v in h5.values()]
strs = [v["strengthJ"] for v in h5.values()]
moves = [v["move"] for v in h5.values()]
metas = [v["meta"] for v in h5.values()]
for k, v in h5.items():
    print(f"  {k}: rest-of-draft mix (other 4 lanes, enemy + ally) {v['draft']:+.3f} +- {v['draftSd']:.3f}; "
          f"all enemy/ally side {v['metaAll']:+.3f}; him {v['move'] - v['metaAll']:+.2f}")
alls = [v["metaAll"] for v in h5.values()]
print(f"  sd all-side meta {st.pstdev(alls):.3f}; corr(all-side meta, move) {corr(alls, moves):.2f} CI {r_ci(corr(alls, moves), 10)}; "
      f"patches with |all-side meta| > |him|: {sum(abs(v['metaAll']) > abs(v['move'] - v['metaAll']) for v in h5.values())}/10; "
      f"> 2 sd of its own noise: {sum(abs(v['metaAll']) > 2 * math.sqrt(v['draftSd'] ** 2 + v['mixJsd'] ** 2) for v in h5.values())}/10")
print(f"  sd: move {st.pstdev(moves):.3f}, mixJ {st.pstdev(mixes):.3f}, strengthJ {st.pstdev(strs):.3f}, meta {st.pstdev(metas):.3f}")
print(f"  share of move variance (cov/var): mixJ {st.mean([x * y for x, y in zip(mixes, moves)]) / st.mean([y * y for y in moves]):.0%} "
      f"(uncentered); corr(meta, move) {corr(metas, moves):.2f}")
res["h5"] = h5

# strength channel is zero-sum over the role: check the pick-weighted average jungler WR change
zs = []
for a, b in T:
    ja, jb = JT[a]["rows"], JT[b]["rows"]
    common = [c for c in ja if c in jb]
    wa = wmean([ja[c]["wr"] for c in common], [ja[c]["games"] for c in common])
    wb = wmean([jb[c]["wr"] for c in common], [jb[c]["games"] for c in common])
    zs.append((wb - JT[b]["avg"]) - (wa - JT[a]["avg"]))
print(f"  games-weighted avg jungler WR (vs page avg) patch-to-patch change: sd {st.pstdev(zs):.3f}, max {max(map(abs, zs)):.3f}")
res["junglerRoleDrift"] = round(st.pstdev(zs), 3)

# ---------------------------------------------------------------- H6
print("\n== H6: items/runes that hit him, diff-in-diff vs games without them")


def item_rows(n):
    out = {}
    for k in ("popularItem", "startItem", "boots"):
        for r in B[n].get(k) or []:
            out.setdefault(str(r[0]), (r[1], r[2], r[3]))
    for rid, ent in ((B[n].get("runes") or {}).get("stats") or {}).items():
        if rid.isdigit() and int(rid) >= 8000 and ent:
            g = sum(e[2] for e in ent)
            if g:
                out.setdefault(rid, (wmean([e[1] for e in ent], [e[2] for e in ent]), 100 * g / G[n], g))
    return out


def did(a, b, iid):
    """share x change in (WR with it - WR without it); sd. None if he doesn't build it."""
    ia, ib = item_rows(a).get(iid), item_rows(b).get(iid)
    if not ia or not ib:
        return None
    out = []
    for n, (wr, pr, g) in ((a, ia), (b, ib)):
        g = min(g, G[n] - 1)
        wo = (W[n] * G[n] - wr * g) / (G[n] - g)
        out.append((wr - wo, se(wr, g) ** 2 + se(wo, G[n] - g) ** 2, g / G[n]))
    p = (out[0][2] + out[1][2]) / 2
    return p * (out[1][0] - out[0][0]), p * math.sqrt(out[0][1] + out[1][1]), p


ITEM_IDS = {}
for n in P:
    for e in (NOTES.get(n) or {}).get("items", []) + (NOTES.get(n) or {}).get("runes", []):
        if e.get("id"):
            ITEM_IDS[e["name"]] = e["id"]
ITEM_IDS.setdefault("Bastion Breaker", "2520")
ITEM_IDS.setdefault("Bastionbreaker", "2520")
h6 = {}
for a, b in T:
    hits = []
    for kind in ("items", "runes"):
        for e in (NOTES.get(b) or {}).get(kind, []):
            iid = e.get("id") or ITEM_IDS.get(e["name"])
            if not iid:
                continue
            share = item_rows(a).get(str(iid), (0, 0, 0))[1]
            if share < 5 or not [c for c in e["changes"] if not fetch.is_bug_fix(c)]:
                continue
            d = did(a, b, str(iid))
            if d:
                hits.append({"name": e["name"], "id": iid, "type": fetch.melee_type(e), "share": round(share, 1),
                             "effect": round(d[0], 3), "sd": round(d[1], 3)})
    item_total = sum(h["effect"] for h in hits)
    item_sd = math.sqrt(sum(h["sd"] ** 2 for h in hits))
    dil = 0.2 * math.log2(PR[b] / PR[a])  # round 2: unchanged champions, +0.2 pts per pick-rate doubling
    own = changed(b).get(KHA)
    h6[f"16.{b}"] = {"items": hits, "itemTotal": round(item_total, 3), "itemSd": round(item_sd, 3),
                     "dilution": round(dil, 3), "own": own}
    for h in hits:
        print(f"  16.{b} {h['name']} ({h['type']}, {h['share']}% of games): {h['effect']:+.3f} +- {h['sd']:.3f}")
print("\n  patch  move   mixJ   strJ   items  dilut  own   residual")
comp = {k: [] for k in ("move", "mixJ", "strengthJ", "draft", "items", "dilution", "residual")}
for a, b in T:
    k = f"16.{b}"
    move, mj, sj = h5[k]["move"], h5[k]["mixJ"], h5[k]["strengthJ"]
    it, dil = h6[k]["itemTotal"], h6[k]["dilution"]
    dr = h5[k]["draft"]
    resid = move - mj - sj - dr - it - dil
    h6[k]["residual"] = round(resid, 2)
    for kk, v in zip(comp, (move, mj, sj, dr, it, dil, resid)):
        comp[kk].append(v)
    print(f"  {k}  {move:+.2f}  {mj:+.3f} {sj:+.3f} {it:+.3f} {dil:+.3f} {h6[k]['own'] or '-':5} {resid:+.2f}")
# share-weighted item/rune exposure (+ buff, - nerf, "change" 0) vs what is left after the enemy side
xs_, ys_ = [], []
for a, b in T:
    k = f"16.{b}"
    x = sum((1 if h["type"] == "buff" else -1 if h["type"] == "nerf" else 0) * h["share"] / 100 for h in h6[k]["items"])
    h6[k]["exposure"] = round(x, 3)
    xs_.append(x)
    ys_.append(h5[k]["move"] - h5[k]["metaAll"])
mx_, my_ = st.mean(xs_), st.mean(ys_)
sxx = sum((x - mx_) ** 2 for x in xs_)
slope = sum((x - mx_) * (y - my_) for x, y in zip(xs_, ys_)) / sxx
rss = sum((y - my_ - slope * (x - mx_)) ** 2 for x, y in zip(xs_, ys_))
se_slope = math.sqrt(rss / (len(xs_) - 2) / sxx)
print(f"  exposure regression (move minus enemy side ~ share-weighted item exposure): slope {slope:+.2f} +- {se_slope:.2f} "
      f"pts per 100% of games, n {len(xs_)} ({sum(1 for x in xs_ if x)} patches with any exposure): "
      + ", ".join(f"16.{b} {x:+.2f}" for (a, b), x in zip(T, xs_) if x))
res["h6exposure"] = {"slope": slope, "se": se_slope, "x": xs_}
for kk, (a, b) in zip(range(len(T)), T):
    comp["items"][kk] = slope * xs_[kk]
    comp["residual"][kk] = (comp["move"][kk] - comp["mixJ"][kk] - comp["strengthJ"][kk] - comp["draft"][kk]
                            - comp["items"][kk] - comp["dilution"][kk])
    h6[f"16.{b}"]["residualFinal"] = round(comp["residual"][kk], 3)
    h6[f"16.{b}"]["itemsFinal"] = round(comp["items"][kk], 3)
print("  final split (items = exposure regression; DiD above is confounded by who completes the item):")
print("  patch  move   mixJ   strJ   draft  items  dilut  residual")
for i, (a, b) in enumerate(T):
    print(f"  16.{b}  " + "  ".join(f"{comp[k][i]:+.3f}" for k in comp))
vm = st.pvariance(comp["move"])
mm = st.mean(comp["move"])
shares_ = {}
for kk in ("mixJ", "strengthJ", "draft", "items", "dilution", "residual"):
    c = comp[kk]
    cov = sum((x - st.mean(c)) * (y - mm) for x, y in zip(c, comp["move"])) / len(c)
    shares_[kk] = cov / vm
print("  share of the variance of his moves (cov(part, move) / var(move), sums to 1): " +
      ", ".join(f"{k} {v:.0%}" for k, v in shares_.items()))
print(f"  of which sampling noise (mean SE^2 / var): {noise / vm:.0%}")
res["h6"] = {"rows": h6, "shares": shares_, "noiseShare": noise / vm}
# leave-one-out stability of the shares
loo = {k: [] for k in shares_}
for i in range(len(comp["move"])):
    mv = [x for j, x in enumerate(comp["move"]) if j != i]
    v_ = st.pvariance(mv)
    for kk in shares_:
        c = [x for j, x in enumerate(comp[kk]) if j != i]
        loo[kk].append(sum((x - st.mean(c)) * (y - st.mean(mv)) for x, y in zip(c, mv)) / len(c) / v_)
print("  leave-one-patch-out range: " + ", ".join(f"{k} {min(v):.0%}..{max(v):.0%}" for k, v in loo.items()))
res["h6"]["loo"] = {k: [min(v), max(v)] for k, v in loo.items()}

# ---------------------------------------------------------------- H7
print("\n== H7: what a buff/nerf does to a champion's pick and WR (main lane, Emerald+, vs unchanged same patch)")


def effects(tables, min_pr=0.3):
    ev = {"buff": [], "nerf": [], "change": []}
    for a, b in T:
        ch = changed(b)
        ta, tb = tables[a], tables[b]
        if not ta or not tb:
            continue
        base = []
        cur = []
        for c, ra in ta["rows"].items():
            rb = tb["rows"].get(c)
            if not rb or ra.get("pr", 0) < min_pr or rb.get("pr", 0) <= 0 or ra.get("lane") != rb.get("lane"):
                continue
            dl = math.log(rb["pr"] / ra["pr"])
            dw = (rb["wr"] - tb["avg"]) - (ra["wr"] - ta["avg"])
            (cur if c in ch else base).append((c, dl, dw, ra, rb))
        bl = st.mean(x[1] for x in base)
        bw = st.mean(x[2] for x in base)
        for c, dl, dw, ra, rb in cur:
            ev[ch[c]].append({"patch": b, "cid": c, "dlogpr": dl - bl, "dwr": dw - bw, "pr": ra["pr"],
                              "games": ra["games"]})
    return ev


EV = effects(TA)
EVJ = effects(JT)
el = {}
for name, ev in (("all champions (tl lane=all)", EV), ("junglers (jungle tier list)", EVJ)):
    for t in ("buff", "nerf", "change"):
        xs = ev[t]
        if len(xs) < 3:
            continue
        dl = [x["dlogpr"] for x in xs]
        dw = [x["dwr"] for x in xs]
        mdl, sdl = st.mean(dl), st.stdev(dl) / math.sqrt(len(dl))
        mdw, sdw = st.mean(dw), st.stdev(dw) / math.sqrt(len(dw))
        print(f"  {name} {t}: n {len(xs)}, pick x{math.exp(mdl):.2f} (log {mdl:+.2f} +- {sdl:.2f}, median x{math.exp(st.median(dl)):.2f}), "
              f"WR {mdw:+.2f} +- {sdw:.2f} pts (sd {st.stdev(dw):.2f})")
        el[(name, t)] = (mdl, mdw, len(xs), st.stdev(dl), st.stdev(dw))
res["h7elastic"] = {f"{k[0]}|{k[1]}": v for k, v in el.items()}
EL = {t: el[("junglers (jungle tier list)", t)] for t in ("buff", "nerf")}


def predict(n_from, changes_):
    """changes_: cid -> buff/nerf. His expected move (pts) from enemy junglers alone, in two parts:
    strength (they win more vs everyone) and mix (he meets them more often)."""
    ra = rows(n_from, "jungle")
    s = shares(ra)
    m = M[("enemy", "jungle")][0]
    out = []
    for c, t in changes_.items():
        if t not in EL or c not in s:
            continue
        dl, dw = EL[t][0], EL[t][1]
        ds = s[c] * (math.exp(dl) - 1)
        out.append({"cid": c, "name": NAME.get(c, c), "type": t, "meet": round(100 * s[c], 2),
                    "strength": -s[c] * dw, "mix": ds * m.get(c, 0), "m": m.get(c, 0)})
    for o in out:
        o["total"] = o["strength"] + o["mix"]
    return sorted(out, key=lambda o: o["total"])


print("\n  backtest: predicted (from labels + average effects) vs actual enemy-jungler channel (changed ones only)")
bt = []
for a, b in T:
    ch = {c: t for c, t in changed(b).items() if t in ("buff", "nerf") and c != KHA}
    pr_ = predict(a, ch)
    pred = sum(o["total"] for o in pr_)
    ra, rb = rows(a, "jungle"), rows(b, "jungle")
    sa, sb = shares(ra), shares(rb)
    m = M[("enemy", "jungle")][0]
    act = 0.0
    for c in ch:
        if c in ra and c in rb:
            ea = 100 - ra[c][1] + ra[c][2] - AVG[a]
            eb = 100 - rb[c][1] + rb[c][2] - AVG[b]
            act += -(sa[c] + sb[c]) / 2 * (eb - ea) + (sb[c] - sa[c]) * m.get(c, 0)
    bt.append((pred, act, dREL[b]))
    print(f"  16.{b}: {len(pr_)} changed enemy junglers, predicted {pred:+.3f}, actual {act:+.3f}, his move {dREL[b]:+.2f}")
pp, aa, mv = zip(*bt)
r1, r2 = corr(pp, aa), corr(pp, mv)
print(f"  corr(predicted, actual channel) {r1:.2f} CI {r_ci(r1, len(pp))}; corr(predicted, his move) {r2:.2f} CI {r_ci(r2, len(pp))}")
print(f"  sd predicted {st.pstdev(pp):.3f}, sd actual channel {st.pstdev(aa):.3f}, sd his move {st.pstdev(mv):.3f}")
res["h7backtest"] = {"rows": bt, "rPredAct": r1, "rPredMove": r2}

# per-champion threat table: buff of each frequent enemy jungler, from the live patch
print("\n  threat table (if X is buffed / nerfed next patch), from 16.23 meet shares:")
s23 = shares(rows(23, "jungle"))
tbl = []
for c in sorted(s23, key=lambda c: -s23[c])[:15]:
    pb = predict(23, {c: "buff"})
    pn = predict(23, {c: "nerf"})
    if pb and pn:
        tbl.append({"name": NAME.get(c, c), "meet": round(100 * s23[c], 1), "m": round(pb[0]["m"], 2),
                    "buff": round(pb[0]["total"], 3), "buffMix": round(pb[0]["mix"], 3), "nerf": round(pn[0]["total"], 3)})
for t_ in tbl:
    print(f"  {t_['name']:12} meet {t_['meet']:4}%  his edge {t_['m']:+.2f}  buff {t_['buff']:+.3f} (mix part {t_['buffMix']:+.3f})  nerf {t_['nerf']:+.3f}")
res["h7table"] = tbl

for f in ("preview.json", "preview-26.23.json"):
    pv = load(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "data"), f)
    if not pv:
        continue
    ch = {}
    for e in pv["entries"]:
        if e.get("mode") != "SUMMONER'S RIFT":
            continue
        t = "buff" if "BUFF" in e["section"] else "nerf" if "NERF" in e["section"] else None
        if t and CID.get(e["name"]):
            ch[CID[e["name"]]] = t
    n0 = int(pv["patch"].split(".")[1]) - 1
    n0 = min(n0, 23)
    pr_ = predict(n0, ch)
    tot = sum(o["total"] for o in pr_)
    print(f"\n  preview {pv['label']} ({len(ch)} champion entries; meet shares from 16.{n0}): total {tot:+.3f} pts")
    for o in pr_:
        if abs(o["total"]) >= 0.005:
            print(f"    {o['name']} {o['type']}: {o['total']:+.3f} (strength {o['strength']:+.3f}, mix {o['mix']:+.3f}; meet {o['meet']}%)")
    res[f"h7preview_{pv['label']}"] = {"total": tot, "rows": pr_}
    if n0 + 1 <= 23:
        print(f"    actual his move 16.{n0}->16.{n0 + 1}: {dREL[n0 + 1]:+.2f}; actual enemy-jungler channel: "
              f"{[x for x in bt][T.index((n0, n0 + 1))][1]:+.3f}")

# ---------------------------------------------------------------- H8
print("\n== H8: change effects by rank (WR vs that rank's average, change n-1 -> n, minus unchanged champions)")


def group_rel(n, c, grp):
    num = den = 0.0
    var = 0.0
    lane = None
    for t in GROUPS[grp]:
        tl = RT.get((t, n))
        r = tl and tl["rows"].get(c)
        if not r or not r.get("games"):
            continue
        if lane and r.get("lane") != lane:
            return None
        lane = r.get("lane")
        num += r["games"] * (r["wr"] - tl["avg"])
        den += r["games"]
        var += r["games"] ** 2 * se(r["wr"], r["games"]) ** 2
    if den < 300:
        return None
    return num / den, math.sqrt(var) / den, den, lane


h8 = {"buff": [], "nerf": []}
for a, b in T:
    ch = changed(b)
    base = {g: [] for g in GROUPS}
    cur = []
    allc = set().union(*[(RT.get((t, b)) or {}).get("rows", {}).keys() for t in TIERS])
    for c in allc:
        rr = {}
        for g in GROUPS:
            x, y = group_rel(a, c, g), group_rel(b, c, g)
            if not x or not y or x[3] != y[3]:
                break
            rr[g] = (y[0] - x[0], math.sqrt(x[1] ** 2 + y[1] ** 2), min(x[2], y[2]))
        else:
            if c in ch:
                cur.append((c, ch[c], rr))
            else:
                for g in GROUPS:
                    base[g].append(rr[g][0])
    bm = {g: st.mean(v) for g, v in base.items()}
    for c, t, rr in cur:
        if t in h8:
            h8[t].append({"patch": b, "cid": c, "name": NAME.get(c, c),
                          **{g: (rr[g][0] - bm[g], rr[g][1], rr[g][2]) for g in GROUPS}})
for t in ("buff", "nerf"):
    ev = h8[t]
    line = []
    for g in GROUPS:
        xs = [e[g][0] for e in ev]
        ws = [1 / e[g][1] ** 2 for e in ev]
        line.append(f"{g} {st.mean(xs):+.2f} (IVW {wmean(xs, ws):+.2f}, med {st.median(xs):+.2f})")
    hl = [e["high"][0] - e["low"][0] for e in ev]
    sd_hl = [math.sqrt(e["high"][1] ** 2 + e["low"][1] ** 2) for e in ev]
    m_hl = st.mean(hl)
    se_hl = st.stdev(hl) / math.sqrt(len(hl))
    noise_hl = math.sqrt(st.mean(x * x for x in sd_hl))
    print(f"  {t}s n {len(ev)}: " + "; ".join(line))
    print(f"    high minus low per event: mean {m_hl:+.2f} +- {se_hl:.2f} (t {m_hl / se_hl:.1f}); sd {st.stdev(hl):.2f} vs "
          f"sampling sd {noise_hl:.2f}; corr(low, high) {corr([e['low'][0] for e in ev], [e['high'][0] for e in ev]):.2f}")
    res[f"h8_{t}"] = {"n": len(ev), "means": {g: st.mean([e[g][0] for e in ev]) for g in GROUPS},
                      "highMinusLow": [m_hl, se_hl], "sdHL": st.stdev(hl), "noiseHL": noise_hl}
# mean reversion control: unchanged champions' change in (high - low) predicted from their (high - low) gap before
ux, uy = [], []
ev_gap = {"buff": [], "nerf": []}
for a, b in T:
    ch = changed(b)
    allc = set().union(*[(RT.get((t, b)) or {}).get("rows", {}).keys() for t in TIERS])
    for c in allc:
        ha, la, hb, lb = group_rel(a, c, "high"), group_rel(a, c, "low"), group_rel(b, c, "high"), group_rel(b, c, "low")
        if not (ha and la and hb and lb) or len({ha[3], la[3], hb[3], lb[3]}) > 1:
            continue
        x, y = ha[0] - la[0], (hb[0] - lb[0]) - (ha[0] - la[0])
        if c in ch:
            if ch[c] in ev_gap:
                ev_gap[ch[c]].append((x, y))
        else:
            ux.append(x)
            uy.append(y)
mux, muy = st.mean(ux), st.mean(uy)
bu = sum((x - mux) * (y - muy) for x, y in zip(ux, uy)) / sum((x - mux) ** 2 for x in ux)
au = muy - bu * mux
print(f"  unchanged champion-patches n {len(ux)}: change in (high - low) = {au:+.2f} {bu:+.2f} x gap before (mean reversion)")
for t in ("buff", "nerf"):
    rr = [y - (au + bu * x) for x, y in ev_gap[t]]
    gx = st.mean(x for x, _ in ev_gap[t])
    m_, s_ = st.mean(rr), st.stdev(rr) / math.sqrt(len(rr))
    print(f"  {t}s: high minus low after removing mean reversion {m_:+.2f} +- {s_:.2f} (t {m_ / s_:.1f}, n {len(rr)}); "
          f"their average gap before {gx:+.2f} (unchanged {mux:+.2f})")
    res[f"h8_{t}"]["adjusted"] = [m_, s_, len(rr), gx]
res["h8_reversion"] = [au, bu, len(ux)]
# do skill-curve champions' changes hit high elo harder? split by their high-low gap before
for t in ("buff", "nerf"):
    ev = h8[t]
    split = []
    for e in ev:
        a = e["patch"] - 1
        hi, lo = group_rel(a, e["cid"], "high"), group_rel(a, e["cid"], "low")
        if hi and lo:
            split.append((hi[0] - lo[0], e["high"][0] - e["low"][0]))
    if len(split) > 5:
        r = corr([x for x, _ in split], [y for _, y in split])
        print(f"  {t}s: corr(skill gap before, high-low effect) {r:.2f} CI {r_ci(r, len(split))}, n {len(split)} "
              "(negative = mean reversion, expected from noise)")
# per single tier
for t in ("buff", "nerf"):
    line = []
    for tier in TIERS:
        xs = []
        for e in h8[t]:
            a, b = e["patch"] - 1, e["patch"]
            ra = (RT.get((tier, a)) or {}).get("rows", {}).get(e["cid"])
            rb = (RT.get((tier, b)) or {}).get("rows", {}).get(e["cid"])
            if ra and rb and ra.get("lane") == rb.get("lane"):
                xs.append((rb["wr"] - RT[(tier, b)]["avg"]) - (ra["wr"] - RT[(tier, a)]["avg"]))
        line.append(f"{tier} {st.mean(xs):+.2f}")
    print(f"  {t}s per tier (raw, not minus unchanged): " + ", ".join(line))
# Kha'Zix himself, per tier and group, every patch move
print("\n  Kha'Zix per rank group, WR vs rank average and move (pts):")
kg = {}
for a, b in T:
    row = []
    for g in GROUPS:
        x, y = group_rel(a, KHA, g), group_rel(b, KHA, g)
        row.append((y[0] - x[0], math.sqrt(x[1] ** 2 + y[1] ** 2)) if x and y else None)
    kg[f"16.{b}"] = row
    print(f"  16.{b}: " + "  ".join(f"{g} {r[0]:+.2f}+-{r[1]:.2f}" for g, r in zip(GROUPS, row) if r)
          + ("   <- his buff" if changed(b).get(KHA) else ""))
res["h8kha"] = kg
print("  Kha 26.19 buff per tier (WR - tier avg, 16.18 -> 16.19):")
for t in TIERS:
    a_, b_ = (RT[(t, 18)] or {}).get("rows", {}).get(KHA), (RT[(t, 19)] or {}).get("rows", {}).get(KHA)
    if a_ and b_:
        d = (b_["wr"] - RT[(t, 19)]["avg"]) - (a_["wr"] - RT[(t, 18)]["avg"])
        print(f"    {t}: {d:+.2f} +- {math.sqrt(se(a_['wr'], a_['games']) ** 2 + se(b_['wr'], b_['games']) ** 2):.2f} "
              f"(games {a_['games']} -> {b_['games']})")
# where his buff sits among all buffs per group
for g in GROUPS:
    xs = sorted(e[g][0] for e in h8["buff"])
    k = next((e[g][0] for e in h8["buff"] if e["cid"] == KHA), None)
    if k is not None:
        print(f"  his buff in {g}: {k:+.2f}, percentile {sum(x < k for x in xs) / len(xs):.0%} of {len(xs)} buffs")

# ---------------------------------------------------------------- H9
print("\n== H9: teammates (Lolalytics build-team, pooled 16.13-16.23, normalised synergy delta d2, EB-shrunk)")
h9 = {}
for lane in ("top", "middle", "bottom", "support"):
    acc = {}
    for n in P:
        for r in (TEAM[n] or {}).get("team", {}).get(lane, []):
            if r[5] <= 0:
                continue
            a = acc.setdefault(str(r[0]), [0.0, 0.0, 0.0, 0])
            a[0] += r[3] * r[5]
            a[1] += r[2] * r[5]
            a[2] += r[1] * r[5]
            a[3] += r[5]
    items = [(c, v[0] / v[3], v[1] / v[3], v[2] / v[3], v[3]) for c, v in acc.items()]
    spread, nz, used, sh = insights.shrink([(d2, g) for _, d2, _, _, g in items])
    rows_ = sorted([{"name": NAME.get(c, c), "d2": round(d2, 2), "shrunk": round(s, 2), "d1": round(d1, 2),
                     "wr": round(wr, 2), "games": g} for (c, d2, d1, wr, g), s in zip(items, sh)], key=lambda r: -r["shrunk"])
    big = [r for r in rows_ if r["games"] >= 5000]
    h9[lane] = {"spread": spread, "noise": nz, "used": used, "best": big[:5], "worst": big[-5:]}
    print(f"  {lane}: true spread sd {spread:.2f} pts, noise sd {nz:.2f} ({used} teammates >= 200 games)")
    print("    best: " + ", ".join(f"{r['name']} {r['shrunk']:+.2f} ({r['games']})" for r in big[:5]))
    print("    worst: " + ", ".join(f"{r['name']} {r['shrunk']:+.2f} ({r['games']})" for r in big[-5:]))
# damage profile: ddragon info.magic - info.attack (0-10 each) vs shrunk synergy, games-weighted, all lanes pooled
info = {c["key"]: c["info"] for c in champs.values()}
xs, ys, ws = [], [], []
for lane in ("top", "middle", "bottom", "support"):
    acc = {}
    for n in P:
        for r in (TEAM[n] or {}).get("team", {}).get(lane, []):
            if r[5] > 0:
                a = acc.setdefault(str(r[0]), [0.0, 0])
                a[0] += r[3] * r[5]
                a[1] += r[5]
    items = [(c, v / g, g) for c, (v, g) in acc.items()]
    _, _, _, sh = insights.shrink([(v, g) for _, v, g in items])
    for (c, _, g), s_ in zip(items, sh):
        if c in info and g >= 2000:
            xs.append(info[c]["magic"] - info[c]["attack"])
            ys.append(s_)
            ws.append(g)
mx, my = wmean(xs, ws), wmean(ys, ws)
cxy = sum(w * (x - mx) * (y - my) for x, y, w in zip(xs, ys, ws))
cxx = sum(w * (x - mx) ** 2 for x, w in zip(xs, ws))
cyy = sum(w * (y - my) ** 2 for y, w in zip(ys, ws))
rw = cxy / math.sqrt(cxx * cyy)
ru = corr(xs, ys)
apm = st.mean(y for x, y in zip(xs, ys) if x >= 4)
adm = st.mean(y for x, y in zip(xs, ys) if x <= -4)
print(f"  synergy vs teammate damage type (ddragon magic - attack): games-weighted r {rw:.2f}, unweighted r {ru:.2f} "
      f"CI {r_ci(ru, len(xs))}, n {len(xs)} teammates x lanes; mean shrunk synergy AP-heavy (>= +4) {apm:+.2f}, AD-heavy (<= -4) {adm:+.2f}")
res["h9damage"] = {"rw": rw, "r": ru, "n": len(xs), "ap": apm, "ad": adm}
# compare with counter spread (jungle)
print(f"  for scale: enemy jungler matchup spread (pooled WR, not d2) {M[('enemy', 'jungle')][1]:.2f}")
res["h9"] = h9

# matchup-effect spread with d2 pooled (same scale as synergy d2)
acc = {}
for n in P:
    for c, r in rows(n, "jungle").items():
        a = acc.setdefault(c, [0.0, 0])
        a[0] += r[3] * r[5]
        a[1] += r[5]
sp, nz, used, _ = insights.shrink([(v / g, g) for v, g in acc.values()])
print(f"  enemy jungler d2 (matchup effect) pooled spread {sp:.2f}, noise {nz:.2f}, used {used}")
res["h9counterD2"] = sp

os.makedirs(OUT, exist_ok=True)
with open(os.path.join(OUT, "results.json"), "w") as f:
    json.dump(res, f, indent=1, default=str)
print("\nwrote", os.path.join(OUT, "results.json"))
