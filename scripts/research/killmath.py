#!/usr/bin/env python3
"""H10 kill-threshold math: deterministic damage of Kha'Zix's isolated combo on a standard ADC, per patch.

Research script (stdlib only). Reads data/khazix.json (read-only) and the wiki ChampionData module saved by hand
to RAW/ChampionData.lua (https://wiki.leagueoflegends.com/en-us/Module:ChampionData/data). Writes JSON + markdown
tables + one SVG to OUT.

Usage: python3 scripts/research/killmath.py RAW_DIR OUT_DIR

Model (all numbers: wiki Template:Data_Kha'Zix/*, Module:ItemData/data, cross-checked with CommunityDragon
khazix.bin.json 16.18/16.19/latest; item history from riftpatchnotes via data/khazix.json patchNotes):
- stats grow with base + g*(n-1)*(0.7025+0.0175*(n-1)); ddragon 16.23.1 reports AD/level 0, so the wiki is used.
- combo is an ordered event list; HP is tracked so %-current-health and below-50% effects land at the right time.
- physical: armor * (1 - %pen) - lethality (flat since V14.1, floor 0); magic vs MR; true unmitigated.
"""
import json
import math
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

# ---------- Kha'Zix kit, by patch (game version keys) ----------
# Each entry: first game version where the value holds. Sources: data/khazix.json changes (riftpatchnotes).
KIT_HISTORY = [
    # (version, field, value)
    ("14.11", "q_base", [80, 105, 130, 155, 180]),
    ("13.17", "q_ratio", 1.10),
    ("15.6", "p_base", (17, 136)), ("15.6", "p_ratio", 0.5), ("15.6", "e_ratio", 0.4),
    ("15.24", "w_base", [75, 105, 135, 165, 195]),
    ("16.5", "q_ratio", 1.05),
    ("16.19", "p_base", (22, 141)),
]
KIT_BEFORE = {"q_base": [70, 95, 120, 145, 170], "q_ratio": 1.15, "p_base": (14, 116), "p_ratio": 0.4,
              "e_ratio": 0.2, "w_base": [85, 115, 145, 175, 205]}
E_BASE = [65, 100, 135, 170, 205]
W_RATIO = 1.0
Q_ISO = 2.1


def vkey(v):
    a, b = v.split(".")
    return (int(a), int(b))


def kit(version):
    k = dict(KIT_BEFORE)
    for ver, f, val in sorted(KIT_HISTORY, key=lambda x: vkey(x[0])):
        if vkey(ver) <= vkey(version):
            k[f] = val
    return k


# ---------- items, by patch ----------
# ad, lethality, armor pen %, ability haste, hp. Effects handled in combo().
ITEMS = {
    3179: dict(name="Umbral Glaive", ad=60, leth=18, ah=15),
    6699: dict(name="Voltaic Cyclosword", ad=55, leth=10, ah=10),
    2520: dict(name="Bastionbreaker", ad=55, leth=18, ah=15),
    3814: dict(name="Edge of Night", ad=50, leth=15, hp=250),
    6694: dict(name="Serylda's Grudge", ad=45, pen=0.35, ah=15),
    6697: dict(name="Hubris", ad=55, leth=18, ah=10),
    3142: dict(name="Youmuu's Ghostblade", ad=55, leth=18),
    6695: dict(name="Serpent's Fang", ad=55, leth=15),
    3036: dict(name="Lord Dominik's Regards", ad=35, pen=0.35),
    6698: dict(name="Profane Hydra", ad=55, leth=18, ah=10),
    3158: dict(name="Ionian Boots of Lucidity", ah=10),
}


def item_stats(iid, version):
    s = dict(ITEMS[iid])
    v = vkey(version)
    if iid == 2520:  # 26.15 shaped charge 30 -> 50; 26.21 lethality 22 -> 18, base 50 -> 40
        s["leth"] = 22 if v < (16, 21) else 18
        s["charge"] = 30 if v < (16, 15) else (50 if v < (16, 21) else 40)
    if iid == 6699:  # 26.23 Firmament 9% -> 8% current health (melee)
        s["firm"] = 0.09 if v < (16, 23) else 0.08
    return s


# completion minute per item, Emerald+ 16.23 (data/khazix.json insights.items[].minute)
def item_minutes(d):
    return {it["id"]: it["minute"] for it in d["insights"]["items"]["items"]}


# ---------- levels, skill ranks ----------
LEVEL_AT = [(0, 1), (3, 3), (6, 6), (10, 9), (14, 11), (20, 13), (25, 15), (30, 16), (35, 17), (40, 18)]


def level_at(minute):
    for (m0, l0), (m1, l1) in zip(LEVEL_AT, LEVEL_AT[1:]):
        if m0 <= minute <= m1:
            return int(l0 + (l1 - l0) * (minute - m0) / (m1 - m0))
    return 18


def ranks(level, order="QEW"):
    """Q at 1, W at 2, E at 3 (common start), R at 6/11/16, then max order.
    A basic ability's rank n needs champion level 2n-1 (so rank 5 at level 9)."""
    r = {"Q": 0, "W": 0, "E": 0, "R": 0}
    start = ["Q", "W", "E"]
    for lv in range(1, level + 1):
        if lv in (6, 11, 16):
            r["R"] += 1
            continue
        if lv <= 3:
            r[start[lv - 1]] += 1
            continue
        for s in order:
            if r[s] < 5 and 2 * (r[s] + 1) - 1 <= lv:
                r[s] += 1
                break
    return r


def grow(base, g, n):
    return base + g * (n - 1) * (0.7025 + 0.0175 * (n - 1))


def per_level(lo, hi, n):  # linear 1..18, matches wiki pplevel + CommunityDragon arrays
    return lo + (hi - lo) * (n - 1) / 17


# ---------- targets ----------
ADCS = ["Jinx", "Kai'Sa", "Ezreal", "Caitlyn", "Jhin", "Miss Fortune", "Ashe", "Smolder", "Vayne", "Xayah"]


def parse_champdata(path):
    txt = Path(path).read_text()
    out = {}
    for m in re.finditer(r'^  \["([^"]+)"\] = \{', txt, re.M):
        name = m.group(1)
        block = txt[m.end(): m.end() + 1500]
        st = {}
        for key in ("hp_base", "hp_lvl", "arm_base", "arm_lvl", "mr_base", "mr_lvl", "dam_base", "dam_lvl", "as_base",
                    "as_lvl"):
            mm = re.search(r'\["%s"\]\s*=\s*([-0-9.]+)' % key, block)
            if mm:
                st[key] = float(mm.group(1))
        out[name] = st
    return out


def adc_target(champ, level, extra_armor=0, extra_hp=0):
    hp = grow(champ["hp_base"], champ["hp_lvl"], level) + 80 + per_level(10, 180, level) + extra_hp  # Doran's Blade, HP shard
    arm = grow(champ["arm_base"], champ["arm_lvl"], level)
    return dict(hp=hp, armor_base=arm, armor_bonus=extra_armor, mr=grow(champ["mr_base"], champ["mr_lvl"], level))


# ---------- combo ----------
def kz_state(version, level, build, kz):
    k = kit(version)
    bad = 10.8  # two adaptive shards (9 adaptive = 5.4 AD each)
    leth = pen = ah = 0
    effects = {}
    for iid in build:
        s = item_stats(iid, version)
        bad += s.get("ad", 0)
        leth += s.get("leth", 0)
        ah += s.get("ah", 0)
        if s.get("pen"):
            pen = 1 - (1 - pen) * (1 - s["pen"])
        effects[iid] = s
    base_ad = grow(kz["dam_base"], kz["dam_lvl"], level)
    return dict(k=k, bad=bad, ad=base_ad + bad, leth=leth, pen=pen, ah=ah, fx=effects, level=level)


def combo(st, tgt, keystone="FS", extended=False, souls=0, order="QEW", isolated=True):
    """Ordered events: E lands -> Q -> AA (Unseen Threat + Nightstalker) -> W -> AA [-> Q2 (evolved Q) -> AA].
    Returns damage dealt and a per-source breakdown. Starts unseen (fog/brush), target isolated."""
    k, lv = st["k"], st["level"]
    r = ranks(lv, order)
    hp = tgt["hp"]
    hp0 = hp
    parts = {}
    leth_bonus = 0.0
    used = set()
    mult = 1.07 if keystone == "FS" else 1.0

    def phys(raw):
        arm = (tgt["armor_base"] + tgt["armor_bonus"]) * (1 - st["pen"]) - (st["leth"] + leth_bonus)
        arm = max(arm, 0)
        return raw * 100 / (100 + arm)

    def deal(src, amount):
        nonlocal hp
        amount *= mult
        before = hp
        hp -= amount
        parts[src] = parts.get(src, 0) + amount
        # Dark Harvest: first hit that leaves target below 50 %
        if keystone == "DH" and "DH" not in used and hp < hp0 * 0.5 < before + 1e-9:
            used.add("DH")
            dh = phys(30 + 11 * souls + 0.1 * st["bad"])
            hp -= dh
            parts["Dark Harvest"] = parts.get("Dark Harvest", 0) + dh

    def ability_extras():
        nonlocal leth_bonus
        if "first_ability" in used:
            return
        used.add("first_ability")
        if 2520 in st["fx"]:
            deal("Bastionbreaker", st["fx"][2520]["charge"] + 1.5 * (st["leth"] + leth_bonus))
        if 6699 in st["fx"]:
            deal("Voltaic Cyclosword", phys(st["fx"][6699]["firm"] * max(hp, 0)))
            leth_bonus = 15.0

    def sudden_impact():
        if "SI" not in used:
            used.add("SI")
            deal("Sudden Impact", per_level(20, 80, lv))

    def auto(first=False):
        deal("Autos", phys(st["ad"]))
        if first:
            pb = k["p_base"]
            deal("Passive", (per_level(pb[0], pb[1], lv) + k["p_ratio"] * st["bad"]) * 100 / (100 + tgt["mr"]))
            if 3179 in st["fx"]:
                deal("Umbral Glaive", 50 + 1.5 * (st["leth"] + leth_bonus))

    def q():
        raw = k["q_base"][r["Q"] - 1] + k["q_ratio"] * st["bad"]
        deal("Q", phys(raw * (Q_ISO if isolated else 1)))

    # E lands
    if r["E"]:
        deal("E", phys(E_BASE[r["E"] - 1] + k["e_ratio"] * st["bad"]))
        sudden_impact()
        ability_extras()
    q()
    ability_extras()
    auto(first=True)
    if r["W"]:
        deal("W", phys(k["w_base"][r["W"] - 1] + W_RATIO * st["bad"]))
    auto()
    if extended:
        q()
        auto()
    total = hp0 - hp
    return total, parts


# ---------- per patch ----------
def build_order(patch_row):
    """Core Umbral -> Voltaic, then the patch's more-bought of Edge of Night / Bastionbreaker, then Serylda's."""
    it = patch_row["build"]["items"]
    third = max((2520, 3814), key=lambda i: it.get(str(i), 0))
    other = 3814 if third == 2520 else 2520
    return [3179, 6699, third, 6694, other]


def main():
    raw, out = Path(sys.argv[1]), Path(sys.argv[2])
    out.mkdir(parents=True, exist_ok=True)
    d = json.loads((ROOT / "data" / "khazix.json").read_text())
    champs = parse_champdata(raw / "ChampionData.lua")
    kz = champs["Kha'Zix"]
    assert abs(grow(kz["hp_base"], kz["hp_lvl"], 18) - (643 + 99 * 17)) < 1e-6, "growth formula self-check"
    adc_avg = {key: sum(champs[a][key] for a in ADCS) / len(ADCS) for key in ("hp_base", "hp_lvl", "arm_base",
                                                                               "arm_lvl", "mr_base", "mr_lvl")}
    mins = item_minutes(d)
    res = {"assumptions": {}, "patches": [], "history": [], "adc": {a: champs[a] for a in ADCS}, "adcAvg": adc_avg}

    checkpoints = [(14, 1), (20, 2), (25, 3)]  # minute, legendary items (Umbral ~11, Voltaic ~17, 3rd ~21-24)
    souls_at = {14: 4, 20: 7, 25: 9}
    for p in d["patches"]:
        ver = p["patch"]
        order = build_order(p)
        row = {"patch": ver, "label": "26." + ver.split(".")[1], "build": [ITEMS[i]["name"] for i in order[:3]],
               "share": {ITEMS[i]["name"]: p["build"]["items"].get(str(i)) for i in order}, "cp": []}
        for minute, n in checkpoints:
            lv = level_at(minute)
            st = kz_state(ver, lv, order[:n] + [3158], kz)
            tgt = adc_target(adc_avg, lv)
            cell = {"minute": minute, "level": lv, "items": n, "targetHp": round(tgt["hp"])}
            for name, ks, ext in (("burstFS", "FS", False), ("fullFS", "FS", True), ("fullDH", "DH", True)):
                tot, parts = combo(st, tgt, ks, ext, souls_at[minute])
                cell[name] = round(100 * tot / tgt["hp"], 1)
                if name == "fullFS":
                    cell["parts"] = {k2: round(v2) for k2, v2 in sorted(parts.items(), key=lambda x: -x[1])}
            row["cp"].append(cell)
        # fixed 3-item builds at 25 min, so item changes show regardless of which 3rd item was bought more
        tgt25 = adc_target(adc_avg, level_at(25))
        for key, third in (("bastion25", 2520), ("eon25", 3814)):
            st = kz_state(ver, level_at(25), [3179, 6699, third, 3158], kz)
            row[key] = round(100 * combo(st, tgt25, "FS", True)[0] / tgt25["hp"], 2)
            row[key + "Burst"] = round(100 * combo(st, tgt25, "FS", False)[0] / tgt25["hp"], 2)
        # items needed to one-shot: walk the build; level/ADC level follow completion minute
        need = {}
        for name, ks, ext in (("burstFS", "FS", False), ("fullFS", "FS", True)):
            need[name] = None
            for n in range(1, 6):
                minute = max(mins.get(i, 30) for i in order[:n])
                lv = level_at(minute)
                st = kz_state(ver, lv, order[:n] + [3158], kz)
                tot, _ = combo(st, adc_target(adc_avg, lv), ks, ext, souls_at.get(minute, int(minute / 3)))
                if tot >= adc_target(adc_avg, lv)["hp"]:
                    need[name] = {"items": n, "minute": minute}
                    break
        row["oneShot"] = need
        res["patches"].append(row)

    # champion-only history at fixed items (today's Umbral + Voltaic, 20 min, level 13), items held at 16.23 values
    hist_versions = ["14.10", "14.11", "15.5", "15.6", "15.23", "15.24", "16.4", "16.5", "16.18", "16.19"]
    lv = 13
    tgt = adc_target(adc_avg, lv)
    prev = None
    for v in hist_versions:
        st = kz_state("16.23", lv, [3179, 6699, 3158], kz)
        st["k"] = kit(v)
        tot, _ = combo(st, tgt, "FS", True, 7)
        pct = 100 * tot / tgt["hp"]
        res["history"].append({"version": v, "pct": round(pct, 2), "delta": None if prev is None else round(pct - prev, 2)})
        prev = pct

    # sensitivity: non-isolated, per-ADC spread, armor boots
    st = kz_state("16.23", 13, [3179, 6699, 3158], kz)
    sens = {}
    t = adc_target(adc_avg, 13)
    sens["base"] = round(100 * combo(st, t, "FS", True)[0] / t["hp"], 1)
    sens["notIsolated"] = round(100 * combo(st, t, "FS", True, isolated=False)[0] / t["hp"], 1)
    sens["QWEmax"] = round(100 * combo(st, t, "FS", True, order="QWE")[0] / t["hp"], 1)
    t2 = adc_target(adc_avg, 13, extra_armor=25)
    sens["steelcaps"] = round(100 * combo(st, t2, "FS", True)[0] / t2["hp"], 1)
    t3 = adc_target(adc_avg, 13, extra_armor=45)
    sens["guardianAngel"] = round(100 * combo(st, t3, "FS", True)[0] / t3["hp"], 1)
    per_adc = {}
    for a in ADCS:
        ta = adc_target(champs[a], 13)
        per_adc[a] = round(100 * combo(st, ta, "FS", True)[0] / ta["hp"], 1)
    sens["perAdc"] = per_adc
    for dl in (-1, 1):
        st2 = kz_state("16.23", 13 + dl, [3179, 6699, 3158], kz)
        ta = adc_target(adc_avg, 13)
        sens[f"kzLevel{13 + dl}"] = round(100 * combo(st2, ta, "FS", True)[0] / ta["hp"], 1)
    res["sensitivity"] = sens

    # validation numbers (rank 5 isolated Q, 100 bonus AD, vs 0 armor)
    k = kit("16.23")
    res["validation"] = {"isoQ_r5_100bAD": (180 + 1.05 * 100) * 2.1, "passive_lvls": [per_level(22, 141, n) for n in (1, 9, 18)],
                         "kz_hp18": grow(kz["hp_base"], kz["hp_lvl"], 18), "q_ratio_1623": k["q_ratio"]}
    (out / "killmath.json").write_text(json.dumps(res, indent=1))
    write_md(res, out)
    write_svg(res, out)
    print((out / "killmath.md").read_text())


def write_md(res, out):
    L = ["| Patch | Build (3rd item by share) | 14 min burst / full | 20 min burst / full | 25 min burst / full | 25 min DH full | one-shot (burst / full) |",
         "|---|---|---|---|---|---|---|"]
    for r in res["patches"]:
        c = r["cp"]
        os_ = r["oneShot"]
        fmt = lambda x: f"{x['items']} items @{x['minute']}m" if x else "never (5 items)"
        L.append(f"| {r['label']} | {r['build'][2]} | {c[0]['burstFS']} / {c[0]['fullFS']} | {c[1]['burstFS']} / "
                 f"{c[1]['fullFS']} | {c[2]['burstFS']} / {c[2]['fullFS']} | {c[2]['fullDH']} | {fmt(os_['burstFS'])} / {fmt(os_['fullFS'])} |")
    L.append("")
    L.append("| Patch | 25 min Umbral+Voltaic+Bastion full / burst | 25 min Umbral+Voltaic+EoN full / burst |")
    L.append("|---|---|---|")
    for r in res["patches"]:
        L.append(f"| {r['label']} | {r['bastion25']} / {r['bastion25Burst']} | {r['eon25']} / {r['eon25Burst']} |")
    L.append("")
    L.append("Breakdown 16.23, 20 min, full combo (damage after armor):")
    L.append("`" + json.dumps(res["patches"][-1]["cp"][1]["parts"]) + "`, target HP " + str(res["patches"][-1]["cp"][1]["targetHp"]))
    L.append("")
    L.append("| Champion-only history (items fixed at 16.23 Umbral + Voltaic, lvl 13) | % ADC HP | change |")
    L.append("|---|---|---|")
    for h in res["history"]:
        L.append(f"| {h['version']} | {h['pct']} | {'' if h['delta'] is None else h['delta']} |")
    L.append("")
    L.append("Sensitivity (16.23, 20 min, full combo): `" + json.dumps(res["sensitivity"]) + "`")
    (out / "killmath.md").write_text("\n".join(L) + "\n")


def write_svg(res, out):
    """Example chart: % of ADC HP per full combo at 20 min, per patch, with markers where items/kit changed."""
    rows = res["patches"]
    W, H, pl, pr, pt, pb = 640, 300, 50, 20, 30, 40
    vals = [r["cp"][1]["fullFS"] for r in rows] + [r["cp"][2]["fullFS"] for r in rows] + [r["cp"][0]["fullFS"] for r in rows]
    lo, hi = math.floor(min(vals) / 10) * 10, math.ceil(max(vals + [100]) / 10) * 10
    x = lambda i: pl + i * (W - pl - pr) / (len(rows) - 1)
    y = lambda v: pt + (hi - v) * (H - pt - pb) / (hi - lo)
    s = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" font-family="sans-serif" font-size="11">',
         f'<rect width="{W}" height="{H}" fill="#111"/>',
         f'<line x1="{pl}" x2="{W - pr}" y1="{y(100)}" y2="{y(100)}" stroke="#e44" stroke-dasharray="4 3"/>',
         f'<text x="{pl + 4}" y="{y(100) - 4}" fill="#e44">kill line (100% of ADC HP)</text>']
    for idx, col, lab in ((0, "#9a8", "14 min, 1 item"), (1, "#c8f", "20 min, 2 items"), (2, "#f8c", "25 min, 3 items")):
        pts = " ".join(f"{x(i):.1f},{y(r['cp'][idx]['fullFS']):.1f}" for i, r in enumerate(rows))
        s.append(f'<polyline points="{pts}" fill="none" stroke="{col}" stroke-width="2"/>')
        s.append(f'<text x="{W - pr - 2}" y="{y(rows[-1]["cp"][idx]["fullFS"]) - 6:.1f}" fill="{col}" text-anchor="end">{lab}</text>')
    for i, r in enumerate(rows):
        s.append(f'<text x="{x(i):.1f}" y="{H - pb + 16}" fill="#aaa" text-anchor="middle">{r["label"]}</text>')
    for lab, mark in (("26.15", "Bastion +"), ("26.19", "P buff"), ("26.21", "Bastion -"), ("26.23", "Voltaic -")):
        i = [r["label"] for r in rows].index(lab)
        s.append(f'<line x1="{x(i):.1f}" x2="{x(i):.1f}" y1="{pt}" y2="{H - pb}" stroke="#555"/>')
        s.append(f'<text x="{x(i):.1f}" y="{pt - 6}" fill="#ccc" text-anchor="middle">{mark}</text>')
    for v in range(lo, hi + 1, 10):
        s.append(f'<text x="{pl - 6}" y="{y(v) + 4:.1f}" fill="#888" text-anchor="end">{v}%</text>')
    s.append("</svg>")
    (out / "killmath.svg").write_text("\n".join(s))


if __name__ == "__main__":
    main()
