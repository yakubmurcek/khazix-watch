"""Fetch job for the H1-H4 research (findings: docs/methods.md).

Caches every parsed page as JSON under CACHE (default scripts/research/cache/pages, gitignored), 1.5 s between
requests, hard cap MAX_REQ requests per run. Re-running only fetches what is missing.

    python3 scripts/research/h_fetch.py [cache_dir]

Pages:
- Lolalytics tier lists, Emerald+, lane=all, patches 16.13 .. 16.LAST (WR, pick, ban, games per champion)
- Lolalytics tier list, Emerald+, lane=jungle, the live patch (who the most-played junglers are)
- riftpatchnotes patch pages 26.13 .. 26.LAST+1 (every champion change, Riot's buff/nerf label, the lines)
- Lolalytics build page of every champion in its main lane, plus lane=jungle for the 30 most-played junglers:
  only the `graph` block (35 days of daily WR / pick / ban / games per rank), header and game count
"""
import json
import os
import sys
import time
import urllib.error

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import fetch  # noqa: E402
import insights  # noqa: E402

CACHE = os.path.expanduser(sys.argv[1]) if len(sys.argv) > 1 else os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "cache", "pages")
FIRST, LAST = 13, 23
MAX_REQ = 450
PAUSE = 1.5
TL = "https://lolalytics.com/lol/tierlist/?lane={lane}&tier=emerald_plus&patch=16.{n}"
BUILD = "https://lolalytics.com/lol/{slug}/build/?lane={lane}&tier=emerald_plus"
n_req = 0


def cached(name, fn):
    """Cached JSON by name; fn() is a network fetch, counted against the cap. None results are cached too."""
    global n_req
    p = os.path.join(CACHE, name)
    if os.path.exists(p):
        with open(p) as f:
            return json.load(f)
    if n_req >= MAX_REQ:
        raise SystemExit(f"request cap {MAX_REQ} reached, stopping (re-run continues from the cache)")
    n_req += 1
    try:
        v = fn()
    except urllib.error.HTTPError as e:
        v = {"error": e.code}
    except Exception as e:  # noqa: BLE001 - one bad page must not end the run; it is logged and retried next run
        print(f"{name}: {type(e).__name__}: {e}", file=sys.stderr)
        time.sleep(PAUSE)
        return None
    with open(p, "w") as f:
        json.dump(v, f)
    time.sleep(PAUSE)
    return v


def tierlist(lane, n):
    t = insights.tierlist(fetch.get(TL.format(lane=lane, n=n)))
    return t


def build(slug, lane):
    h = fetch.get(BUILD.format(slug=slug, lane=lane))
    objs, r = insights.qwik(h)
    root = next(o for o in objs if isinstance(o, dict) and "popularItem" in o)
    return {"header": r(root["header"]), "n": r(root["n"]), "graph": r(root["graph"]), "avg": insights.page_avg(h)}


def main():
    os.makedirs(CACHE, exist_ok=True)
    champs = cached("champions.json", lambda: json.loads(fetch.get(
        "https://ddragon.leagueoflegends.com/cdn/{}/data/en_US/champion.json".format(
            json.loads(fetch.get("https://ddragon.leagueoflegends.com/api/versions.json"))[0])))["data"])
    slug = {c["key"]: ("wukong" if c["id"] == "MonkeyKing" else c["id"].lower()) for c in champs.values()}
    for n in range(FIRST, LAST + 1):
        t = cached(f"tl_all_16_{n}.json", lambda n=n: tierlist("all", n))
        print(f"tier list 16.{n}: patch seen {t and t.get('patch')}, {t and len(t.get('rows', {}))} rows")
    for n in range(FIRST, LAST + 2):
        notes = cached(f"notes_26_{n}.json", lambda n=n: fetch.patch_notes(f"26.{n}"))
        print(f"notes 26.{n}: {None if not notes else len(notes.get('champions', []))} champions")
    jtl = cached(f"tl_jungle_16_{LAST}.json", lambda: tierlist("jungle", LAST))
    main_tl = cached(f"tl_all_16_{LAST}.json", lambda: None)["rows"]
    for cid, row in sorted(main_tl.items(), key=lambda kv: -kv[1]["games"]):
        if cid not in slug:
            continue
        cached(f"build_{cid}_{row['lane']}.json", lambda cid=cid, row=row: build(slug[cid], row["lane"]))
    top_j = sorted(jtl["rows"].items(), key=lambda kv: -kv[1]["games"])[:30]
    for cid, _ in top_j:
        if cid in slug:
            cached(f"build_{cid}_jungle.json", lambda cid=cid: build(slug[cid], "jungle"))
    print(f"done, {n_req} requests this run")


if __name__ == "__main__":
    main()
