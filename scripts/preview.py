#!/usr/bin/env python3
"""Find Riot's next patch preview as soon as it is posted and work out what it does to Kha'Zix.

Phroxzon (@RiotPhroxzon) posts "Patch 26.NN Preview!" (names only) ~8 days before a patch and
"Patch 26.NN Full Preview!" (with numbers) a day later, each as one table image. X search is closed
to scripts (fxtwitter's search answers 503 since 2026-11-20), so we find his post links in the
r/leagueoflegends reposts (Arctic Shift archive), read each post through fxtwitter's status API, read the
image twice with Claude, keep only rows both reads agree on, match names to Riot's item/rune lists,
cross-check the numbers against GameRiv's article, and weigh each change by how often Kha'Zix builds it.
Writes data/preview.json. Standard library + `claude` CLI.

  preview.py            the next patch after the live one
  preview.py 26.23      a given patch (to test against its real patch notes)

The image is read by `claude -p` with only the Read tool, confined to a temp directory that holds nothing but
the image, and every row it returns is checked (keys, types, lengths) before use: the image is outside input.
"""

from __future__ import annotations

import datetime as dt
import html
import json
import re
import shlex
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import HTTP_NOT_FOUND, UA, build_share, get, melee_type, norm, to_label, write_json
from fetch import JUNGLE_WORDS, MIN_SHARE, game_version

ROOT = Path(__file__).resolve().parent.parent
DATA, OUT = ROOT / "data" / "khazix.json", ROOT / "data" / "preview.json"
REDDIT = "https://arctic-shift.photon-reddit.com/api/posts/search?subreddit=leagueoflegends&title=preview&limit=50"
STATUS = "https://api.fxtwitter.com/2/status/{}"
AUTHOR = "RiotPhroxzon"
STATUS_RX = re.compile(rf"x\.com/{AUTHOR}/status/(\d+)", re.I)
GAMERIV = "https://gameriv.com/wp-json/wp/v2/posts?search={}&_fields=date_gmt,link,title,content"
MODEL = "claude-sonnet-5-5"
POST_RX = re.compile(r"^Patch (\d+\.\d+) (Full )?Preview", re.I)
# Seconds before each try at the search. At most ~6.5 min with the request timeouts: the unit allows 20 min
# in all and the image reads on the day a preview lands need the rest.
BUSY_WAITS = (0, 60, 240)
# HTTP answers from Arctic Shift that mean "busy, ask later". 530: Cloudflare could not reach it (2026-12-01).
BUSY_CODES = frozenset({422, 429, 500, 502, 503, 504, 530})
HTTP_SERVER_ERROR = 500  # fxtwitter answers at or above this are its own trouble: skip that one status
# No answer at all: DNS or connection failure (URLError, which HTTPError subclasses: catch that first), a reset
# connection, or a read that stalled past the timeout.
NETWORK_ERRORS = (urllib.error.URLError, ConnectionError, TimeoutError)
MAX_BLIND = dt.timedelta(hours=24)  # "busy" for longer than this since the last good read fails the run
SOLID_GAMES = 50000  # a patch with this many games has a settled build to weigh the changes by
# The Read tool goes by the file extension: a PNG saved as .img reads as text (2026-12-01).
IMAGE_TYPES = ((b"\x89PNG\r\n\x1a\n", "png"), (b"\xff\xd8\xff", "jpg"), (b"GIF8", "gif"), (b"RIFF", "webp"))
MAX_IMAGE_BYTES = 20 * 2**20
IMAGE_SCHEMES = ("https",)  # the only URL schemes download() fetches
CLAUDE_TIMEOUT = 600  # seconds per read of the image
# Limits on what a read of the image may return; a row outside them is dropped.
ROW_KEYS = ("mode", "section", "name", "changes")
MAX_ROWS, MAX_CHANGES, MAX_FIELD, MAX_CHANGE = 200, 30, 100, 300
MIN_AGREEING_READS = 2  # a row (and its numbers) counts only when at least this many reads of the image give it
MIN_SUFFIX_CHARS = 5  # a shortened name this long or longer may match the one full name that ends with it

PROMPT = """Read the image {path}. It is Riot's League of Legends patch preview table.
Output ONLY a JSON array, no prose. One object per table row:
{{"mode": the game mode header the row sits under (e.g. "SUMMONER'S RIFT", "ARAM"),
  "section": the section header exactly as written (e.g. "CHAMPION BUFFS", "SYSTEM NERFS"),
  "name": the row name exactly as written,
  "changes": every change in the row as its own string, copied exactly (e.g. "Base AA Range: 525 → 550").
             Changes are split by the dash separators and by line breaks. [] when the row lists none.}}
Include every row of every section. Use → for arrows."""


def key(p: str) -> tuple[int, ...]:
    """Sort key of a patch label: "26.9" < "26.10"."""
    return tuple(int(x) for x in p.split("."))


class Busy(Exception):
    """Arctic Shift would not answer the search this run."""


class PreviewError(Exception):
    """The run can't finish: a source answered something we can't use. main() exits non-zero with the message
    and leaves preview.json alone."""


def reddit_posts():
    """Arctic Shift answers 422 "Timeout. Maybe slow down a bit" for minutes at a time, and instantly while
    it lasts, so quick retries only meet the same answer: wait longer each time, then give up on this run."""
    for wait in BUSY_WAITS:
        time.sleep(wait)
        try:
            d = json.loads(get(REDDIT))
        except urllib.error.HTTPError as e:
            if e.code not in BUSY_CODES:
                raise
            e.close()
            continue
        except NETWORK_ERRORS as e:  # unreachable, refused or stalled: the same "try again later" as a busy answer
            print(f"Arctic Shift unreachable: {e!r}", file=sys.stderr)
            continue
        if d.get("data") is not None:
            return d["data"]
    raise Busy


def busy_exit(old: dict, want: str | None, now: dt.datetime, source: str = "Arctic Shift") -> str | None:
    """What a run that only met "busy" (from source) ends with: None (exit 0, the timer tries again in 2 h) while
    the last good read is fresh, else a message for sys.exit, so a red unit means the watch is really blind.
    A run for a given patch always fails: someone is waiting for its file."""
    try:
        age = now - dt.datetime.fromisoformat(old["checkedAt"])
    except (KeyError, TypeError, ValueError):
        age = None
    if want or age is None or age > MAX_BLIND:
        last = "never" if age is None else f"{age.total_seconds() / 3600:.0f} h ago"
        return f"{source} kept answering busy (last good read: {last})"
    print(f"{source} busy, last good read {age.total_seconds() / 3600:.1f} h ago: trying again next run")
    return None


def posts() -> tuple[list[dict], int]:
    """His preview posts, newest first: {label, full, at (UTC ISO), url, image}, and how many statuses fxtwitter
    could not serve this run (5xx or no answer; any of them may be the preview).
    The status ids come from Reddit posts and fxtwitter serves any author's status, so only a status whose
    author is AUTHOR counts: anyone could link their own "Patch 26.NN Preview" image."""
    ids = []
    for r in reddit_posts():
        for i in STATUS_RX.findall((r.get("selftext") or "") + " " + (r.get("url") or "")):
            if i not in ids:
                ids.append(i)
    out, unread = [], 0
    for i in ids:
        try:
            t = json.loads(get(STATUS.format(i))).get("status") or {}
        except urllib.error.HTTPError as e:
            # 404: a made-up or deleted id in someone's post. 5xx: fxtwitter failing on this one. Skip it either
            # way; any other answer still fails the run.
            if e.code != HTTP_NOT_FOUND and e.code < HTTP_SERVER_ERROR:
                raise
            if e.code != HTTP_NOT_FOUND:
                print(f"fxtwitter status {i}: HTTP {e.code}, skipped", file=sys.stderr)
                unread += 1
            e.close()
            continue
        except NETWORK_ERRORS as e:
            print(f"fxtwitter status {i}: {e!r}, skipped", file=sys.stderr)
            unread += 1
            continue
        author = ((t.get("author") or {}).get("screen_name") or "").lower()
        m = POST_RX.match(t.get("text") or "")
        photos = (t.get("media") or {}).get("photos") or []
        if author != AUTHOR.lower() or not m or not photos:
            continue
        try:
            when = dt.datetime.strptime(t["created_at"], "%a %b %d %H:%M:%S %z %Y").astimezone(dt.UTC)
        except (KeyError, TypeError, ValueError) as e:
            raise PreviewError(f"fxtwitter status {i}: no readable created_at ({e!r})") from e
        out.append(
            {
                "label": m.group(1),
                "full": bool(m.group(2)),
                "at": when.isoformat(timespec="minutes"),
                "url": t.get("url") or f"https://x.com/{AUTHOR}/status/{t.get('id') or i}",
                "image": photos[0]["url"],
            }
        )
    return sorted(out, key=lambda p: p["at"], reverse=True), unread


def clean_rows(raw: object) -> list[dict]:
    """Keep only well-formed rows of one read: exactly ROW_KEYS; section and name non-empty strings and mode a
    string (empty when the table has no mode header), each up to MAX_FIELD chars; changes a list of up to
    MAX_CHANGES strings of up to MAX_CHANGE chars. Anything else (other keys, numbers, nested objects, huge
    text) is dropped. Raises PreviewError when raw is not a list."""
    if not isinstance(raw, list):
        raise PreviewError(f"claude returned {type(raw).__name__}, not a list of rows")
    rows, dropped = [], 0
    for r in raw[:MAX_ROWS]:
        ok = (
            isinstance(r, dict)
            and all(isinstance(r.get(k), str) and 0 < len(r[k].strip()) <= MAX_FIELD for k in ("section", "name"))
            and isinstance(r.get("mode"), str)
            and len(r["mode"]) <= MAX_FIELD
            and isinstance(r.get("changes"), list)
            and len(r["changes"]) <= MAX_CHANGES
            and all(isinstance(c, str) and len(c) <= MAX_CHANGE for c in r["changes"])
        )
        if ok:
            rows.append({k: r[k] for k in ROW_KEYS})
        else:
            dropped += 1
    dropped += max(0, len(raw) - MAX_ROWS)
    if dropped:
        print(f"read_image: dropped {dropped} malformed rows", file=sys.stderr)
    return rows


# PreToolUse hook for the image reads: allow Read of a file inside the session's working directory, block
# anything else. Permission rules alone don't confine Read: a machine whose managed settings add "/" as a
# working directory auto-allows every read (seen 2026-12-01), and deny rules can't express "all but this dir".
READ_GUARD = """
import json, os, sys
d = json.load(sys.stdin)
root = os.path.realpath(d.get("cwd") or os.getcwd())
path = os.path.realpath(os.path.join(root, (d.get("tool_input") or {}).get("file_path") or ""))
if d.get("tool_name") == "Read" and path != root and os.path.commonpath([root, path]) == root:
    sys.exit(0)
print("Only files in the working directory may be read.", file=sys.stderr)
sys.exit(2)
"""


def claude_cmd(name: str) -> list[str]:
    """`claude -p` that can only Read files in its working directory: the Read tool only, READ_GUARD as a
    PreToolUse hook, no user/project settings (--restricted), MCP servers or Chrome, and no permission prompts
    (anything that would ask is denied, not waited on)."""
    hook = {"type": "command", "command": f"{shlex.quote(sys.executable)} -I -c {shlex.quote(READ_GUARD)}"}
    settings = {"hooks": {"PreToolUse": [{"matcher": "*", "hooks": [hook]}]}}
    return [
        "claude",
        "-p",
        "--model",
        MODEL,
        "--restricted",
        "--settings",
        json.dumps(settings),
        "--no-chrome",
        "--strict-mcp-config",
        "--no-session-persistence",
        "--tools",
        "Read",
        "--allowedTools",
        "Read(./**)",
        "--permission-prompts",
        "none",
        "--output-format",
        "json",
        PROMPT.format(path=name),
    ]


def read_image(path: Path) -> list[dict]:
    """One read of the table image by Claude, run inside the image's own directory: checked rows."""
    try:
        r = subprocess.run(
            claude_cmd(path.name),
            cwd=path.parent,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=CLAUDE_TIMEOUT,
            check=False,
        )
    except subprocess.TimeoutExpired as e:
        raise PreviewError(f"claude took over {CLAUDE_TIMEOUT} s to read the image") from e
    if not r.stdout.strip():
        raise PreviewError(f"claude returned nothing (exit {r.returncode}): {r.stderr.strip()[-300:]}")
    try:
        res = json.loads(r.stdout)["result"]
        return clean_rows(json.loads(res[res.index("[") : res.rindex("]") + 1]))
    except (KeyError, TypeError, ValueError) as e:  # json.JSONDecodeError and a missing "[" are ValueErrors
        raise PreviewError(f"claude's answer holds no JSON array of rows: {r.stdout.strip()[:300]!r}") from e


def row_key(r: dict) -> tuple[str, str, str]:
    """Which table row a read row is: its mode, section and name, ignoring case and punctuation."""
    return norm(r["mode"]), norm(r["section"]), norm(r["name"])


def row_numbers(r: dict) -> tuple[tuple[str, ...], ...]:
    """The numbers of each change in a row, the part two reads must agree on."""
    return tuple(tuple(numbers(c)) for c in r["changes"])


def agreed_rows(path: Path) -> tuple[list[dict], bool]:
    """Independent reads of the same image. A row counts only if at least two reads have it, and its
    numbers only count as agreed if at least two reads give the same numbers. A third read breaks ties.
    Returns (rows with "agreed", whether the first two reads were identical)."""

    def table(rows):
        return {row_key(r): r for r in rows}

    t = [table(read_image(path)), table(read_image(path))]
    same = t[0].keys() == t[1].keys() and all(row_numbers(t[0][x]) == row_numbers(t[1][x]) for x in t[0])
    if not same:
        t.append(table(read_image(path)))
    rows = []
    for rk in dict.fromkeys(x for tt in t for x in tt):
        have = [tt[rk] for tt in t if rk in tt]
        if len(have) < MIN_AGREEING_READS:
            continue
        votes = {}
        for r in have:
            votes.setdefault(row_numbers(r), []).append(r)
        best = max(votes.values(), key=len)
        r = dict(best[0])
        r["agreed"] = len(best) >= MIN_AGREEING_READS
        rows.append(r)
    return rows, same


def riot_names(version: str) -> tuple[dict[str, str], dict[str, str], dict[str, str]]:
    """Riot's Summoner's Rift item, rune and champion names by id for one ddragon version."""
    base = f"https://ddragon.leagueoflegends.com/cdn/{version}/data/en_US/"
    items = {
        i: v["name"] for i, v in json.loads(get(base + "item.json"))["data"].items() if v.get("maps", {}).get("11")
    }
    runes = {
        str(r["id"]): r["name"]
        for t in json.loads(get(base + "runesReforged.json"))
        for s in t["slots"]
        for r in s["runes"]
    }
    champs = {v["id"]: v["name"] for v in json.loads(get(base + "champion.json"))["data"].values()}
    return items, runes, champs


def resolve(name: str, table: dict[str, str]) -> tuple[str | None, str | None]:
    """Riot's preview shortens names ("Cyclosword"): exact match first, else the one name that ends with it
    (5+ chars). Returns (id, full name), or (None, None) when nothing or more than one name fits. Ids that
    share a name (map variants) count as one name: an exact match gives the first of them, a shortened name the
    last."""
    n = norm(name)
    exact = [i for i, v in table.items() if norm(v) == n]
    if exact:
        return exact[0], table[exact[0]]
    if len(n) < MIN_SUFFIX_CHARS:
        return None, None
    by_name = {v: i for i, v in table.items() if norm(v).endswith(n)}
    if len(by_name) != 1:
        return None, None
    [(full, iid)] = by_name.items()
    return iid, full


def numbers(s: str) -> list[str]:
    """Every number in a change line, as written."""
    return re.findall(r"\d+(?:\.\d+)?", s)


def tokens(s: str) -> list[str]:
    """Numbers with their % sign, so "9%" can be checked but a bare "9" (matches anything) is skipped."""
    return [t for t in re.findall(r"\d+(?:\.\d+)?%?", s) if len(t) > 1]


HEADING_RX = re.compile(r"<h[1-6][^>]*>(.*?)</h[1-6]>", re.S | re.I)
BLOCK_RX = re.compile(r"</?(?:p|li|ul|ol|h[1-6]|br|div|table|tr)\b[^>]*>", re.I)


def plain(h: str) -> str:
    """HTML to plain text: tags dropped, entities decoded, curly apostrophes made straight."""
    return html.unescape(re.sub(r"<[^>]+>", " ", h)).replace("\u2019", "'")


def names_in(name: str, text: str) -> bool:
    """Whether text names this row: the whole name, not inside a longer word ("Vi" is not in "Viego")."""
    n = plain(name).lower().strip()
    return bool(n) and re.search(rf"(?<![a-z0-9]){re.escape(n)}(?![a-z0-9])", text.lower()) is not None


def row_text(content: str, names: list[str]) -> str | None:
    """The part of a GameRiv article about one row: every heading section whose heading names it (GameRiv writes
    "Mel Buffs", then her lines up to the next heading), else every paragraph or list line that names it. None
    when the article doesn't name it at all."""
    parts = HEADING_RX.split(content)  # [before, heading, body, heading, body, ...]
    found = [
        plain(parts[i] + " " + parts[i + 1])
        for i in range(1, len(parts) - 1, 2)
        if any(names_in(n, plain(parts[i])) for n in names)
    ]
    if not found:
        found = [t for t in map(plain, BLOCK_RX.split(content)) if any(names_in(n, t) for n in names)]
    return " ".join(found) or None


def preview_article(label: str, arts: list[dict]) -> dict | None:
    """GameRiv's article on this patch's preview: a title with the label, one that says "preview" first (the
    final patch notes article shares the label and can carry other numbers)."""
    mine = [a for a in arts if label in html.unescape(a["title"]["rendered"])]
    return next((a for a in mine if "preview" in a["title"]["rendered"].lower()), mine[0] if mine else None)


def cross_check(label: str, rows: list[dict], items: dict[str, str] | None = None) -> dict | None:
    """GameRiv transcribes the same table in text 1-3 h later: does the part of its article about each row (the
    section headed by that champion or item, else the lines naming it) carry that row's numbers? A row the
    article doesn't name stays unchecked (no "checked"), it is not a mismatch. items (id -> name) lets a shortened
    name ("Cyclosword") also match by Riot's full name."""
    try:
        arts = json.loads(get(GAMERIV.format(urllib.parse.quote(f"{label} preview"))))
    except Exception:
        return None
    art = preview_article(label, arts)
    if not art:
        return None
    content = art["content"]["rendered"]
    checked = matched = unnamed = 0
    for r in rows:
        names = [r["name"]]
        full = resolve(r["name"], items or {})[1]
        if full and full != r["name"]:
            names.append(full)
        text = row_text(content, names)
        if text is None:
            unnamed += 1
            continue
        have = set(tokens(text))
        for c in r["changes"]:
            ns = tokens(c)
            if ns:
                checked += 1
                ok = all(n in have for n in ns)
                matched += ok
                r.setdefault("checked", []).append(ok)
    return {"article": art["link"], "checked": checked, "matched": matched, "rowsNotNamed": unnamed}


def download(url: str, folder: Path) -> Path:
    """Save the preview image into folder as preview.<its type>. Refuses anything over MAX_IMAGE_BYTES or
    that is not a PNG, JPEG, GIF or WebP, and any URL that is not https:// (it comes from fxtwitter's answer, so
    it must not reach file:, ftp: or plain http:)."""
    if urllib.parse.urlsplit(url).scheme.lower() not in IMAGE_SCHEMES:
        raise PreviewError(f"preview image URL is not https: {url!r}")
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=60) as r:
        body = r.read(MAX_IMAGE_BYTES + 1)
    if len(body) > MAX_IMAGE_BYTES:
        raise PreviewError(f"preview image over {MAX_IMAGE_BYTES} bytes: {url}")
    ext = next((e for magic, e in IMAGE_TYPES if body.startswith(magic)), None)
    if not ext:
        raise PreviewError(f"preview image is not a PNG, JPEG, GIF or WebP: {url}")
    path = folder / f"preview.{ext}"
    path.write_bytes(body)
    return path


def main() -> None:
    try:
        run()
    except PreviewError as e:
        sys.exit(f"preview: {e}")


def run() -> None:
    data = json.loads(DATA.read_text())
    live_label = to_label(data["patches"][-1]["patch"])
    want = sys.argv[1] if len(sys.argv) > 1 else None
    old = json.loads(OUT.read_text()) if OUT.exists() else {}
    utc = dt.datetime.now(dt.UTC)
    now = utc.isoformat(timespec="minutes")

    try:
        found, unread = posts()
    except Busy:
        # preview.json keeps its old checkedAt, so the page and the next run still see the last good read.
        sys.exit(busy_exit(old, want, utc))
    post = pick_post(found, want, live_label)
    if not post:
        if unread:  # an unread status may be the preview: "none" would hide a good read and reset the 24 h alarm
            sys.exit(busy_exit(old, want, utc, f"fxtwitter ({unread} status unread)"))
        if want:  # someone is waiting for this patch's file (busy_exit's rule)
            raise PreviewError(f"no preview post for {want} found")
        write_json(OUT, {"status": "none", "checkedAt": now, "after": live_label}, ensure_ascii=True)
        print(f"no preview after {live_label} yet")
        return
    label = post["label"]

    rows, agree = table_rows(post, old, want)
    items, runes, _ = riot_names(data["ddragon"]["version"])
    cc = cross_check(label, rows, items) if post["full"] else None
    solid = settled_patch(data["patches"])
    share = build_share(solid["build"])
    hits = khazix_hits(rows, share, items, runes)

    out = {
        "status": "found",
        "checkedAt": now,
        "patch": game_version(label),
        "label": label,
        "stage": "full" if post["full"] else "preview",
        "foundAt": post["at"],
        "post": post["url"],
        "image": post["image"],
        "sources": [post["url"]] + ([cc["article"]] if cc else []),
        "agreement": agree,
        "crossCheck": cc,
        "buildFrom": to_label(solid["patch"]),
        "hits": hits,
        "entries": rows,
    }
    target = OUT if not want else OUT.with_name(f"preview-{label}.json")
    write_json(target, out)
    print(
        f"{label} {out['stage']}: {len(rows)} rows (reads agree: {agree}), {len(hits)} hit Kha'Zix: "
        + ", ".join(f"{h['name']} {h['type']} {h['share']}%" for h in hits)
        + (f"; numbers matched GameRiv {cc['matched']}/{cc['checked']}" if cc else "")
    )


def pick_post(found: list[dict], want: str | None, live_label: str) -> dict | None:
    """The post to read: for the wanted patch, else the newest patch after the live one; its full preview
    (numbers) when there is one, else the names-only one. None when no post fits."""
    ps = [p for p in found if (p["label"] == want if want else key(p["label"]) > key(live_label))]
    if not ps:
        return None
    label = max((p["label"] for p in ps), key=key)
    mine = [p for p in ps if p["label"] == label]
    return next((p for p in mine if p["full"]), mine[0])


def table_rows(post: dict, old: dict, want: str | None) -> tuple[list[dict], bool | None]:
    """The image's rows and whether the reads agreed: reused from the last run when the image is the same
    (and no given patch was asked for), else read afresh. Separators misread as letters are cleaned up."""
    if old.get("image") == post["image"] and "entries" in old and not want:
        rows, agree = old["entries"], old.get("agreement")
    else:
        with tempfile.TemporaryDirectory() as tmp:
            rows, agree = agreed_rows(download(post["image"], Path(tmp)))
    for r in rows:
        r.pop("checked", None)
        # The image's "9% | 7%" separator often reads as a letter: "9% I 7%".
        r["changes"] = [re.sub(r"(?<=[\d%])\s*[|Il]\s*(?=\d)", " / ", c) for c in r["changes"]]
    return rows, agree


def settled_patch(patches: list[dict]) -> dict:
    """What he builds right now: the last patch with SOLID_GAMES+ games and a build."""
    solid = next((p for p in reversed(patches) if (p.get("games") or 0) >= SOLID_GAMES), None)
    if not solid or not solid.get("build"):
        raise PreviewError(f"no patch in {DATA.name} with {SOLID_GAMES}+ games and a build to weigh changes by")
    return solid


def entry(r: dict, items: dict[str, str], runes: dict[str, str]) -> dict | None:
    """One Summoner's Rift row as a change entry: buff/nerf/change, and what it changes (champion, item, rune,
    jungle or other system). None for rows of other modes (ARAM, Arena, ...): they don't touch his ranked games.
    An item's split melee/ranged change is typed by its melee side (common.melee_type), as for the live patch.
    "agreed" False: the reads of the image gave different numbers, so the page shows the row without them."""
    if "rift" not in norm(r["mode"]) and norm(r["mode"]) not in ("", "summonersrift"):
        return None
    sec = r["section"].upper()
    typ = "buff" if "BUFF" in sec else "nerf" if "NERF" in sec else "change"
    e = {
        "name": r["name"],
        "type": typ,
        "agreed": r.get("agreed", False),
        "crossOk": all(r["checked"]) if r.get("checked") else None,
        "changes": [{"ability": None, "details": r["changes"]}],
    }
    if "CHAMPION" in sec:
        e["kind"] = "champion"
        return e
    iid, iname = resolve(r["name"], items)
    rid, rname = (None, None) if iid else resolve(r["name"], runes)
    if iid:
        e.update(
            kind="item", id=iid, name=iname, type=melee_type(e) if e.get("agreed") else e["type"]
        )  # unread numbers type nothing
    elif rid:
        e.update(kind="rune", id=rid, name=rname)
    else:
        e["kind"] = "jungle" if JUNGLE_WORDS.search(" ".join([r["name"]] + r["changes"])) else "system"
    return e


def hit_share(e: dict, share: dict[tuple[str, str], float]) -> float | None:
    """How much of his game a change touches, in % (100 for his own and jungle changes), or None when it
    misses him: another champion, or an item or rune in under MIN_SHARE % of his games."""
    if e["kind"] == "champion":
        return 100 if norm(e["name"]) == "khazix" else None
    if e["kind"] == "jungle":
        return 100
    v = share.get((e["kind"], e.get("id")), 0)
    return round(v, 1) if v >= MIN_SHARE else None


def khazix_hits(
    rows: list[dict], share: dict[tuple[str, str], float], items: dict[str, str], runes: dict[str, str]
) -> list[dict]:
    """The rows' changes that reach Kha'Zix, each with the share of his games it touches."""
    hits = []
    for r in rows:
        e = entry(r, items, runes)
        if e is None:
            continue
        v = hit_share(e, share)
        if v is not None:
            hits.append({**e, "share": v})
    return hits


if __name__ == "__main__":
    main()
