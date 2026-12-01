"""Fetch job for the H11-H14 research (findings: docs/methods.md).

Caches every page under CACHE (default scripts/research/cache/h4, gitignored), 1.5-2 s between requests, hard cap
MAX_REQ requests per run (retries count). Re-running only fetches what is missing.

    python3 h4_fetch.py [cache_dir]      # next to fetch.py / insights.py

Pages, in this order (oldest Lolalytics patch first: 16.13 is about to leave Lolalytics' ~11-patch window):
- Lolalytics build pages, Emerald+, jungle, 16.13 .. 16.23: Kha'Zix and the 15 most-played junglers of 16.23
  (header, page average, item1..item5, boots, runes, starters, popularItem)
- riftpatchnotes Kha'Zix page: currentGamePatches = go-live date of every patch (2024-25 too)
- Arctic Shift: every r/KhaZixMains post since 2024-07-01; comments sampled 100 at a time at four offsets inside
  each patch window of interest (day 1, 4, 8, 11: before and after the next patch's preview)
- Wayback Machine: archived Lolalytics Kha'Zix build pages and tier lists since 2024-06 (one per ~10 days)
"""
import datetime as dt
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fetch  # noqa: E402
import insights  # noqa: E402

CACHE = os.path.expanduser(sys.argv[1]) if len(sys.argv) > 1 else os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "cache", "h4")
FIRST, LAST = 13, 23
MAX_REQ = int(os.environ.get("H4_MAX_REQ", 480))  # per run; lower it on a re-run to keep the total near 500
PAUSE = 1.5
BUSY_WAITS = (0, 60, 240)  # preview.py: Arctic Shift answers 422 "busy" for minutes at a time
BUILD = "https://lolalytics.com/lol/{slug}/build/?lane=jungle&tier=emerald_plus&patch=16.{n}"
AS = "https://arctic-shift.photon-reddit.com/api"
POST_FIELDS = "id,created_utc,title,selftext,score,num_comments,link_flair_text"
COMMENT_FIELDS = "id,created_utc,body,score,link_id"
CDX = ("https://web.archive.org/cdx/search/cdx?url={}&matchType=prefix&from=202406&fl=timestamp,original,statuscode"
       "&filter=statuscode:200&collapse=timestamp:8&limit=1000")
N_JUNGLERS = 15
OFFSETS = (1, 4, 8, 11)  # days into a patch window; previews land ~day 7
n_req = 0


class Cap(Exception):
    pass


def hit():
    global n_req
    if n_req >= MAX_REQ:
        raise Cap
    n_req += 1


def cached(name, fn, pause=PAUSE):
    """Cached JSON by name; fn() does the network fetch (and calls hit() per request). None is never cached."""
    p = os.path.join(CACHE, name)
    if os.path.exists(p):
        with open(p) as f:
            return json.load(f)
    try:
        v = fn()
    except Cap:
        raise
    except urllib.error.HTTPError as e:
        v = {"error": e.code}
    except Exception as e:  # noqa: BLE001 - one bad page must not end the run; logged, retried next run
        print(f"{name}: {type(e).__name__}: {e}", file=sys.stderr)
        time.sleep(pause)
        return None
    if v is None:
        return None
    with open(p, "w") as f:
        json.dump(v, f)
    time.sleep(pause)
    return v


def build(slug, n):
    hit()
    h = fetch.get(BUILD.format(slug=slug, n=n))
    objs, r = insights.qwik(h)
    root = next(o for o in objs if isinstance(o, dict) and "popularItem" in o)
    keep = ("header", "n", "item1", "item2", "item3", "boots", "runes", "startItem", "popularItem", "skillOrder")
    return {**{k: r(root[k]) for k in keep if k in root}, "avg": insights.page_avg(h)}


def arctic(url):
    """GET with preview.py's back-off on 422/429/5xx; each try counts against the cap."""
    for wait in BUSY_WAITS:
        time.sleep(wait)
        hit()
        try:
            return json.loads(fetch.get(url))["data"]
        except urllib.error.HTTPError as e:
            if e.code not in (422, 429, 500, 502, 503, 520, 522, 524, 530):
                raise
            print(f"arctic shift {e.code}, backing off", file=sys.stderr)
    return None  # not cached: the next run tries again


def all_posts(since):
    out, after = [], since
    while True:
        page = cached(f"posts_{after}.json", lambda a=after: arctic(
            f"{AS}/posts/search?subreddit=KhaZixMains&after={a}&limit=100&sort=asc&fields={POST_FIELDS}"), 2.0)
        if page is None:
            print("posts: stopped (busy)", file=sys.stderr)
            break
        out += page
        if len(page) < 100:
            break
        after = page[-1]["created_utc"]
    return out


def wayback(stamp, url):
    for _ in range(3):
        hit()
        h = fetch.get(f"https://web.archive.org/web/{stamp}id_/{url}")
        if "Temporarily Offline" in h[:3000]:
            time.sleep(30)
            continue
        return h
    return None


def wb_read(h):
    """Kha'Zix's WR and the page average from an archived Lolalytics build page or tier list."""
    t = fetch.text_of(h)
    out = {}
    m = re.search(r"has a ([\d.]+)% win rate in ([\w+ ]+?) on Patch (\d+\.\d+)", t)
    if m:
        out.update(wr=float(m.group(1)), elo=m.group(2), patch=m.group(3))
    m = re.search(r"Average [\w+ ]+ Win Rate:\s*([\d.]+)", t)
    if m:
        out["avg"] = float(m.group(1))
    m = re.search(r"([\d,]+)\s*Games", t)
    if m:
        out["games"] = int(m.group(1).replace(",", ""))
    try:
        tl = insights.tierlist(h)
        row = tl["rows"].get(insights.CID)
        out["tl"] = {"patch": tl["patch"], "avg": tl["avg"], "row": row, "n": len(tl["rows"])}
    except Exception as e:  # noqa: BLE001 - build pages have no tier list
        out["tlError"] = str(e)[:80]
    return out


def main():
    os.makedirs(CACHE, exist_ok=True)
    jl = json.load(open(os.path.join(CACHE, "tl_jungle_16_23.json")))
    champs = json.load(open(os.path.join(CACHE, "champions.json")))
    slug = {c["key"]: ("wukong" if c["id"] == "MonkeyKing" else c["id"].lower()) for c in champs.values()}
    top = sorted(jl["rows"].items(), key=lambda kv: -kv[1]["games"])
    cids = [insights.CID] + [c for c, _ in top if c != insights.CID][:N_JUNGLERS]
    try:
        for n in range(FIRST, LAST + 1):
            for c in cids:
                b = cached(f"build_{c}_16_{n}.json", lambda c=c, n=n: build(slug[c], n))
                if b and "header" in b and b["header"]["patch"] != f"16.{n}":
                    print(f"build {c} 16.{n}: page shows {b['header']['patch']}", file=sys.stderr)
            print(f"builds 16.{n} done, {n_req} requests")

        def dates():
            hit()
            return fetch.changes()[1]
        pd = cached("patch_dates.json", dates)
        print(f"patch dates: {len(pd or {})}")

        posts = all_posts(int(dt.datetime(2024, 7, 1, tzinfo=dt.timezone.utc).timestamp()))
        print(f"posts: {len(posts)}, {n_req} requests")

        # comment windows: every patch with a Lolalytics reading or a direct Kha'Zix change, plus the windows the
        # Wayback snapshots land in (added below once known)
        want = [f"16.{n}" for n in range(FIRST, LAST + 1)] + ["14.23", "14.22", "15.6", "15.5", "15.24", "15.23",
                                                              "16.5", "16.4", "16.19", "16.18", "14.19"]
        wb = {}
        for site, url in (("build", "lolalytics.com/lol/khazix/build/"), ("tl", "lolalytics.com/lol/tierlist/")):
            def cdx(url=url):
                hit()
                return [ln.split() for ln in fetch.get(CDX.format(url)).splitlines() if ln.strip()]
            rows = cached(f"cdx_{site}.json", cdx, 3.0) or []
            last = None
            for stamp, orig, _ in rows:
                q = urllib.parse.urlparse(orig).query
                if "patch=" in q or ("tier=" in q and "emerald_plus" not in q):
                    continue  # a pinned patch or another rank: not the live Emerald+ reading
                if site == "tl" and "lane=" in q and "lane=all" not in q:
                    continue
                day = dt.datetime.strptime(stamp[:8], "%Y%m%d")
                if last and (day - last).days < (10 if site == "build" else 30):
                    continue
                last = day
                h = cached(f"wb_{site}_{stamp}.json", lambda s=stamp, o=orig: (
                    lambda h: h and {"stamp": s, "url": o, **wb_read(h)})(wayback(s, o)), 3.0)
                if h:
                    wb[f"{site}_{stamp}"] = h
        print(f"wayback reads: {len(wb)}, {n_req} requests")

        windows = sorted(((k, v) for k, v in (pd or {}).items()), key=lambda kv: kv[1])
        for p in {w.get("patch") for w in wb.values() if w.get("patch")} | {
                (w.get("tl") or {}).get("patch") for w in wb.values()} - {None}:
            want.append(p)
        start = {k: dt.datetime.fromisoformat(str(v)[:10]) for k, v in windows}
        for p in dict.fromkeys(want):
            if p not in start:
                print(f"no date for {p}", file=sys.stderr)
                continue
            for off in OFFSETS:
                t0 = int((start[p] + dt.timedelta(days=off)).replace(tzinfo=dt.timezone.utc).timestamp())
                cached(f"comments_{p}_d{off}.json", lambda t0=t0: arctic(
                    f"{AS}/comments/search?subreddit=KhaZixMains&after={t0}&limit=100&sort=asc"
                    f"&fields={COMMENT_FIELDS}"), 2.0)
            print(f"comments {p} done, {n_req} requests")
    except Cap:
        print(f"request cap {MAX_REQ} reached, stopping (re-run continues from the cache)")
    print(f"requests this run: {n_req}")


if __name__ == "__main__":
    main()
