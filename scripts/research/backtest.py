"""Backtest Riot's 2020 balance framework lines (insights.framework) on Lolalytics tier lists against
riftpatchnotes changes: was a champion nerfed (buffed) in one of the next two patches, by distance to the nearest
nerf line. Only patches whose next two patch notes exist. Pages are cached in ./cache (gitignored), 1.5 s apart.

    python3 scripts/research/backtest.py 13 21
"""
import json
import os
import sys
import time
import urllib.request

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import fetch  # noqa: E402
import insights  # noqa: E402

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "cache")
os.makedirs(OUT, exist_ok=True)
BINS = [(0, 99), (-1, 0), (-2, -1), (-4, -2), (-99, -4)]


def cached(name, fn):
    p = os.path.join(OUT, name)
    if os.path.exists(p):
        return json.load(open(p))
    v = fn()
    json.dump(v, open(p, "w"))
    time.sleep(insights.PAUSE)
    return v


def tierlist(patch, tier):
    t = insights.tierlist(fetch.get(insights.TIERLIST.format(tier) + f"&patch={patch}"))
    t["patch_seen"] = t.pop("patch")
    return t


def main(first, last):
    ver = json.load(urllib.request.urlopen("https://ddragon.leagueoflegends.com/api/versions.json"))[0]
    champs = json.load(urllib.request.urlopen(
        f"https://ddragon.leagueoflegends.com/cdn/{ver}/data/en_US/champion.json"))["data"]
    name = {c["key"]: c["name"] for c in champs.values()}
    notes = {n: cached(f"notes_26_{n}.json", lambda n=n: fetch.patch_notes(f"26.{n}"))
             for n in range(first + 1, last + 3)}
    for n in range(first + 1, last + 3):
        assert notes.get(n), f"patch notes 26.{n} missing: patch 16.{n - 2} would be censored"
    rows, prev_br = [], {}
    for n in range(first, last + 1):
        lists = {t: cached(f"tl_{t}_16_{n}.json", lambda t=t: tierlist(f"16.{n}", t)) for t in insights.GROUP_TIERS}
        for t, tl in lists.items():
            assert tl["patch_seen"] == f"16.{n}", (t, n, tl["patch_seen"])
        gr = insights.groups(lists)
        for cid in gr["elite"]["rows"].keys() | gr["low"]["rows"].keys():
            fw = insights.framework(gr, cid, prev_br.get(cid))
            if not fw:
                continue
            nm = name.get(cid, cid)
            # Riot's own labels; "change" (mixed) entries are not counted, so these are odds of a clear nerf
            kinds = [e["type"] for k in (n + 1, n + 2) for e in notes[k]["champions"] if e["name"] == nm]
            rows.append({"patch": n, "cid": cid, "name": nm, "gap": fw["near"]["gap"], "buffAll": fw["buffAll"],
                         "nerf": "nerf" in kinds, "buff": "buff" in kinds})
        prev_br = {c: r[1] for c, r in gr["elite"]["rows"].items()}
    json.dump(rows, open(os.path.join(OUT, "results-2020.json"), "w"))
    nerfed = sum(r["nerf"] for r in rows)
    print(f"champion-patches {len(rows)} (16.{first}-16.{last}), nerfed within two patches {nerfed}")
    print("NERF_BINS = [")
    for lo, hi in BINS:
        b = [r for r in rows if lo < r["gap"] <= hi]
        k = sum(r["nerf"] for r in b)
        ch = len({r["cid"] for r in b})
        nch = len({r["cid"] for r in b if r["nerf"]})
        print(f"    ({lo}, {hi}, {k}, {len(b)}, {ch}, {nch}),  # {k / max(len(b), 1):.0%}, 95% {insights.wilson(k, len(b)) if b else '-'}")
    print("]")
    print(f"NERF_BASE = ({nerfed}, {len(rows)})")
    u = [r for r in rows if r["buffAll"]]
    print(f"BUFF_ALL_UNDER = ({sum(r['buff'] for r in u)}, {len(u)})  # base buff "
          f"{sum(r['buff'] for r in rows)}/{len(rows)}")
    # bin-edge sensitivity: shift every edge by 0.5 points
    for d in (-0.5, 0.5):
        s = [(lo + d if lo > -99 else lo, hi + d if hi < 99 else hi) for lo, hi in BINS]
        print(f"edges {d:+}: " + ", ".join(
            f"{sum(r['nerf'] for r in rows if lo < r['gap'] <= hi)}/{sum(1 for r in rows if lo < r['gap'] <= hi)}"
            for lo, hi in s))
    print("Kha'Zix:", [(r["patch"], r["gap"], r["nerf"], r["buff"]) for r in rows if r["cid"] == insights.CID])


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 13, int(sys.argv[2]) if len(sys.argv) > 2 else 21)
