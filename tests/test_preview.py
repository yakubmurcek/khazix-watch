"""preview.py against a stubbed Arctic Shift. Run: python3 -m unittest discover tests"""

import contextlib
import datetime as dt
import http.server
import io
import json
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from typing import ClassVar
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import common
import preview

BUSY = (422, {"data": None, "error": "Timeout. Maybe slow down a bit"})
EMPTY = (200, {"data": []})
STALL = ("stall", {})  # the stub holds the request past the client's timeout and closes without an answer
STALL_SECONDS, CLIENT_TIMEOUT = 2, 0.3  # only the stall tests shorten the client's timeout


def closed_port():
    """A local port nothing listens on: connecting is refused at once."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Stub(http.server.BaseHTTPRequestHandler):
    answers: ClassVar[list[tuple[int, dict]]] = []  # (status, body) per request; the last one repeats
    hits: ClassVar[int] = 0

    def do_GET(self):
        cls = type(self)
        status, body = cls.answers[min(cls.hits, len(cls.answers) - 1)]
        cls.hits += 1
        if status == "stall":
            threading.Event().wait(STALL_SECONDS)  # not time.sleep: the tests stub that out for preview's waits
            self.close_connection = True
            return
        raw = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, *args):
        pass


class PreviewBusy(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Stub)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name) / "preview.json"
        self.sleeps = []
        Stub.hits = 0
        for p in (
            mock.patch.object(preview, "REDDIT", f"http://127.0.0.1:{self.server.server_address[1]}/search"),
            mock.patch.object(preview, "OUT", self.out),
            mock.patch.object(preview.time, "sleep", self.sleeps.append),
        ):
            p.start()
            self.addCleanup(p.stop)

    def last_good(self, hours_ago):
        at = dt.datetime.now(dt.UTC) - dt.timedelta(hours=hours_ago)
        text = json.dumps({"status": "none", "checkedAt": at.isoformat(timespec="minutes"), "after": "26.23"})
        self.out.write_text(text)
        return text

    def run_main(self, *argv):
        """The exit code and what the run printed."""
        buf = io.StringIO()
        with mock.patch.object(sys, "argv", ["preview.py", *argv]), contextlib.redirect_stdout(buf):
            try:
                preview.main()
            except SystemExit as e:
                return e.code, buf.getvalue()
        return None, buf.getvalue()

    def test_busy_with_a_fresh_good_read_passes_and_keeps_the_file(self):
        Stub.answers = [BUSY]
        before = self.last_good(3)
        code, said = self.run_main()
        self.assertIsNone(code)
        self.assertIn("trying again next run", said)
        self.assertEqual(self.out.read_text(), before)
        self.assertEqual(Stub.hits, len(preview.BUSY_WAITS))
        self.assertEqual(self.sleeps, list(preview.BUSY_WAITS))

    def test_busy_with_a_day_old_good_read_fails(self):
        Stub.answers = [BUSY]
        before = self.last_good(25)
        code, _ = self.run_main()
        self.assertIn("kept answering busy", code)
        self.assertIn("25 h ago", code)
        self.assertEqual(self.out.read_text(), before)

    def test_busy_without_any_good_read_fails(self):
        Stub.answers = [BUSY]
        code, _ = self.run_main()
        self.assertIn("last good read: never", code)
        self.out.write_text('{"status": "none"}')
        self.assertIn("last good read: never", self.run_main()[0])

    def test_busy_on_a_run_for_a_given_patch_fails(self):
        Stub.answers = [BUSY]
        self.last_good(1)
        code, _ = self.run_main("26.23")
        self.assertIn("kept answering busy", code)

    def test_busy_then_an_answer_counts_as_a_good_read(self):
        Stub.answers = [BUSY, BUSY, EMPTY]
        self.last_good(30)
        code, said = self.run_main()
        self.assertIsNone(code)
        self.assertIn("no preview after", said)
        self.assertEqual(Stub.hits, 3)
        age = dt.datetime.now(dt.UTC) - dt.datetime.fromisoformat(json.loads(self.out.read_text())["checkedAt"])
        self.assertLess(age, dt.timedelta(minutes=2))

    def test_cloudflare_530_counts_as_busy(self):
        # 2026-12-01: a 530 from Cloudflare in front of Arctic Shift crashed the run instead of retrying
        Stub.answers = [(530, {}), (504, {}), EMPTY]
        self.last_good(30)
        code, _ = self.run_main()
        self.assertIsNone(code)
        self.assertEqual(Stub.hits, 3)

    def test_an_unreachable_arctic_shift_counts_as_busy(self):
        self.last_good(3)
        err = io.StringIO()
        with (
            mock.patch.object(preview, "REDDIT", f"http://127.0.0.1:{closed_port()}/search"),
            contextlib.redirect_stderr(err),
        ):
            code, said = self.run_main()
            self.assertIsNone(code)
            self.assertIn("trying again next run", said)
            self.assertEqual(err.getvalue().count("Arctic Shift unreachable"), len(preview.BUSY_WAITS))
            self.last_good(25)
            self.assertIn("kept answering busy", self.run_main()[0])

    def test_a_stalled_arctic_shift_counts_as_busy(self):
        Stub.answers = [STALL, STALL, EMPTY]
        self.last_good(30)
        with (
            mock.patch.object(common, "HTTP_TIMEOUT", CLIENT_TIMEOUT),
            contextlib.redirect_stderr(io.StringIO()) as err,
        ):
            code, said = self.run_main()
        self.assertIsNone(code)
        self.assertIn("no preview after", said)
        self.assertEqual(Stub.hits, 3)
        self.assertIn("TimeoutError", err.getvalue())

    def test_an_answer_without_data_counts_as_busy(self):
        Stub.answers = [(200, {"data": None, "error": "Timeout. Maybe slow down a bit"}), (503, {})]
        self.last_good(3)
        code, said = self.run_main()
        self.assertIsNone(code)
        self.assertIn("trying again next run", said)
        self.last_good(25)
        self.assertIn("kept answering busy", self.run_main()[0])

    def test_other_http_errors_still_fail_at_once(self):
        Stub.answers = [(404, {"error": "gone"})]
        self.last_good(1)
        with self.assertRaises(preview.urllib.error.HTTPError) as raised:
            self.run_main()
        raised.exception.close()
        self.assertEqual(Stub.hits, 1)

    def test_no_post_for_a_given_patch_fails(self):
        Stub.answers = [EMPTY]
        before = self.last_good(1)
        code, _ = self.run_main("26.23")
        self.assertIn("no preview post for 26.23", code)
        self.assertEqual(self.out.read_text(), before)

    def test_only_his_own_status_counts(self):
        # fxtwitter serves any author's status, and anyone can link one in a Reddit post
        def status(author, i):
            return (
                200,
                {
                    "status": {
                        "id": i,
                        "author": {"screen_name": author},
                        "text": "Patch 26.24 Full Preview!",
                        "created_at": "Wed Nov 25 08:08:29 +0000 2026",
                        "url": f"https://x.com/{author}/status/{i}",
                        "media": {"photos": [{"url": f"https://img/{i}.png"}]},
                    }
                },
            )

        links = "https://x.com/RiotPhroxzon/status/111 https://x.com/riotphroxzon/status/222"
        links += " https://x.com/RiotPhroxzon/status/333"  # made up: fxtwitter 404s
        Stub.answers = [
            (200, {"data": [{"selftext": links, "url": ""}]}),
            status("SomeoneElse", "111"),
            status("riotPHROXZON", "222"),
            (404, {"code": 404}),
        ]
        with mock.patch.object(preview, "STATUS", f"http://127.0.0.1:{self.server.server_address[1]}/status/{{}}"):
            got, unread = preview.posts()
        self.assertEqual(unread, 0)  # a 404 is a made-up id, not a status we failed to read
        self.assertEqual([p["image"] for p in got], ["https://img/222.png"])
        self.assertEqual(
            got[0],
            {
                "label": "26.24",
                "full": True,
                "at": "2026-11-25T08:08+00:00",
                "url": "https://x.com/riotPHROXZON/status/222",
                "image": "https://img/222.png",
            },
        )

    def test_one_failing_status_is_skipped_not_the_run(self):
        # fxtwitter failing (5xx) or not answering for one status must not cost the others
        good = (
            200,
            {
                "status": {
                    "id": "222",
                    "author": {"screen_name": "RiotPhroxzon"},
                    "text": "Patch 26.24 Preview!",
                    "created_at": "Tue Nov 24 08:08:29 +0000 2026",
                    "media": {"photos": [{"url": "https://img/222.png"}]},
                }
            },
        )
        links = " ".join(f"https://x.com/RiotPhroxzon/status/{i}" for i in ("111", "222", "333"))
        Stub.answers = [(200, {"data": [{"selftext": links, "url": ""}]}), (503, {}), good, STALL]
        port = self.server.server_address[1]
        with (
            mock.patch.object(preview, "STATUS", f"http://127.0.0.1:{port}/status/{{}}"),
            mock.patch.object(common, "HTTP_TIMEOUT", CLIENT_TIMEOUT),
            contextlib.redirect_stderr(io.StringIO()) as err,
        ):
            got, unread = preview.posts()
        self.assertEqual(unread, 2)
        self.assertEqual([p["image"] for p in got], ["https://img/222.png"])
        lines = err.getvalue().splitlines()
        self.assertEqual(len(lines), 2)
        self.assertIn("status 111: HTTP 503, skipped", lines[0])
        self.assertIn("status 333: TimeoutError", lines[1])
        with mock.patch.object(preview, "STATUS", f"http://127.0.0.1:{closed_port()}/status/{{}}"):
            Stub.answers = [(200, {"data": [{"selftext": links, "url": ""}]})]
            with contextlib.redirect_stderr(io.StringIO()) as err:
                self.assertEqual(preview.posts(), ([], 3))
            self.assertEqual(err.getvalue().count("skipped"), 3)

    def test_an_unread_status_keeps_the_last_good_preview(self):
        # fxtwitter down for the one status Reddit links: writing "none" would hide the preview on the page and
        # refresh checkedAt, so the 24 h alarm would never fire. Keep the file; fail once the read is stale.
        found = {"status": "found", "label": "26.24", "entries": []}
        reddit = (200, {"data": [{"selftext": "https://x.com/RiotPhroxzon/status/111", "url": ""}]})
        port = self.server.server_address[1]
        with mock.patch.object(preview, "STATUS", f"http://127.0.0.1:{port}/status/{{}}"):
            for hours, fails in ((3, False), (25, True)):
                at = dt.datetime.now(dt.UTC) - dt.timedelta(hours=hours)
                before = json.dumps({**found, "checkedAt": at.isoformat(timespec="minutes")})
                self.out.write_text(before)
                Stub.answers, Stub.hits = [reddit, (503, {})], 0
                with contextlib.redirect_stderr(io.StringIO()):
                    code, said = self.run_main()
                if fails:
                    self.assertIn("fxtwitter (1 status unread) kept answering busy", code)
                else:
                    self.assertIsNone(code)
                    self.assertIn("trying again next run", said)
                self.assertEqual(self.out.read_text(), before)

    def test_other_status_errors_still_fail_the_run(self):
        Stub.answers = [(200, {"data": [{"selftext": "https://x.com/RiotPhroxzon/status/111", "url": ""}]}), (403, {})]
        port = self.server.server_address[1]
        with (
            mock.patch.object(preview, "STATUS", f"http://127.0.0.1:{port}/status/{{}}"),
            self.assertRaises(preview.urllib.error.HTTPError) as raised,
        ):
            preview.posts()
        raised.exception.close()

    def test_download_refuses_what_is_not_an_image(self):
        Stub.answers = [(200, {"not": "an image"})]
        with (
            mock.patch.object(preview, "IMAGE_SCHEMES", ("http",)),  # the stub speaks plain http
            tempfile.TemporaryDirectory() as tmp,
            self.assertRaises(preview.PreviewError),
        ):
            preview.download(f"http://127.0.0.1:{self.server.server_address[1]}/img", Path(tmp))

    def test_download_only_fetches_https(self):
        port = self.server.server_address[1]
        for url in (f"http://127.0.0.1:{port}/img", "file:///etc/passwd", "ftp://example.com/x.png", "img.png"):
            with tempfile.TemporaryDirectory() as tmp, self.assertRaises(preview.PreviewError) as ex:
                preview.download(url, Path(tmp))
            self.assertIn("not https", str(ex.exception))
        self.assertEqual(Stub.hits, 0)


def row(name, changes, mode="SUMMONER'S RIFT", section="CHAMPION NERFS"):
    return {"mode": mode, "section": section, "name": name, "changes": changes}


class CleanRows(unittest.TestCase):
    def test_keeps_good_rows_and_only_the_known_keys(self):
        r = row("Ahri", ["Q Damage: 40 → 35"])
        self.assertEqual(preview.clean_rows([{**r, "extra": "x"}]), [r])

    def test_drops_rows_of_the_wrong_shape(self):
        good = row("Ahri", [])
        bad = [
            "Ahri",
            None,
            {"name": "Ahri"},
            {**good, "name": 7},
            {**good, "name": " "},
            {**good, "section": None},
            {**good, "mode": ["x"]},
            {**good, "changes": "Q Damage: 40 → 35"},
            {**good, "changes": [{"text": "x"}]},
            {**good, "name": "A" * (preview.MAX_FIELD + 1)},
            {**good, "changes": ["x" * (preview.MAX_CHANGE + 1)]},
            {**good, "changes": ["x"] * (preview.MAX_CHANGES + 1)},
        ]
        with mock.patch("sys.stderr", io.StringIO()) as err:
            self.assertEqual(preview.clean_rows([*bad, good]), [good])
        self.assertIn(f"dropped {len(bad)}", err.getvalue())

    def test_caps_the_row_count(self):
        with mock.patch("sys.stderr", io.StringIO()):
            self.assertEqual(len(preview.clean_rows([row("Ahri", [])] * (preview.MAX_ROWS + 5))), preview.MAX_ROWS)

    def test_not_a_list_is_an_error(self):
        for raw in ({"rows": []}, "[]", None):
            with self.assertRaises(preview.PreviewError):
                preview.clean_rows(raw)


class ReadImage(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "preview.png"

    def run_with(self, stdout="", returncode=0, side_effect=None):
        done = subprocess.CompletedProcess([], returncode, stdout=stdout, stderr="err")
        with mock.patch.object(preview.subprocess, "run", return_value=done, side_effect=side_effect) as run:
            return preview.read_image(self.path), run

    def test_claude_runs_confined_to_the_image_folder(self):
        r = row("Ahri", ["Q Damage: 40 → 35"])
        answer = json.dumps({"result": "Here it is:\n" + json.dumps([r]) + "\nDone."})
        rows, run = self.run_with(answer)
        self.assertEqual(rows, [r])
        argv, kw = run.call_args.args[0], run.call_args.kwargs
        self.assertEqual(kw["cwd"], self.path.parent)
        self.assertEqual(argv[argv.index("--tools") + 1], "Read")
        self.assertEqual(argv[argv.index("--allowedTools") + 1], "Read(./**)")
        self.assertEqual(argv[argv.index("--permission-prompts") + 1], "none")
        self.assertIn("--strict-mcp-config", argv)
        self.assertIn("Read the image preview.png.", argv[-1])
        self.assertNotIn(str(self.path.parent), " ".join(argv))

    def guard(self, tool, file_path):
        """Exit code of READ_GUARD for one tool call made from the image folder."""
        hook = {"tool_name": tool, "tool_input": {"file_path": file_path}, "cwd": str(self.path.parent)}
        return subprocess.run(
            [sys.executable, "-I", "-c", preview.READ_GUARD],
            input=json.dumps(hook),
            capture_output=True,
            text=True,
            check=False,
        ).returncode

    def test_the_hook_allows_only_reads_inside_the_image_folder(self):
        # Permission rules alone let Read out where managed settings make "/" a working directory (2026-12-01)
        self.path.write_bytes(b"x")
        outside = self.path.parent.parent / "secret.txt"
        (self.path.parent / "link").symlink_to(outside)
        self.assertEqual(self.guard("Read", str(self.path)), 0)
        self.assertEqual(self.guard("Read", "preview.png"), 0)
        for tool, target in (
            ("Read", str(outside)),
            ("Read", "../secret.txt"),
            ("Read", "link"),
            ("Read", "/etc/passwd"),
            ("Read", ""),
            ("Read", "."),
            ("Bash", str(self.path)),
        ):
            with self.subTest(tool=tool, target=target):
                self.assertEqual(self.guard(tool, target), 2)

    def test_the_command_carries_the_hook(self):
        argv = preview.claude_cmd("preview.png")
        settings = json.loads(argv[argv.index("--settings") + 1])
        command = settings["hooks"]["PreToolUse"][0]["hooks"][0]["command"]
        self.assertIn(preview.shlex.quote(preview.READ_GUARD), command)
        self.assertIn("--restricted", argv)

    def test_unusable_answers_raise_the_domain_error(self):
        for out in (
            "",
            "not json",
            json.dumps({"no": "result"}),
            json.dumps({"result": "I can't see it."}),
            json.dumps({"result": "[not json]"}),
            json.dumps({"result": '{"a": 1} [{"b": ]'}),
        ):
            with self.subTest(out=out), self.assertRaises(preview.PreviewError):
                self.run_with(out)
        with self.assertRaises(preview.PreviewError):
            self.run_with(side_effect=subprocess.TimeoutExpired("claude", 600))

    def test_main_turns_the_domain_error_into_an_exit_message(self):
        with (
            mock.patch.object(preview, "run", side_effect=preview.PreviewError("claude returned nothing")),
            self.assertRaises(SystemExit) as ex,
        ):
            preview.main()
        self.assertEqual(ex.exception.code, "preview: claude returned nothing")


class AgreedRows(unittest.TestCase):
    def agree(self, *reads):
        calls = iter(reads)
        with mock.patch.object(preview, "read_image", side_effect=lambda path: next(calls)) as ri:
            out = preview.agreed_rows(Path("x.png"))
        return out, ri.call_count

    def test_two_equal_reads_are_enough(self):
        a = [row("Ahri", ["Q: 40 → 35"]), row("Vi", ["W: 4% → 5%"], section="CHAMPION BUFFS")]
        b = [row("ahri", ["Q: 40 -> 35"]), row("Vi", ["W: 4% → 5%"], section="Champion Buffs")]  # case, arrow
        (rows, same), calls = self.agree(a, b)
        self.assertTrue(same)
        self.assertEqual(calls, 2)
        self.assertEqual([(r["name"], r["agreed"]) for r in rows], [("Ahri", True), ("Vi", True)])

    def test_a_third_read_breaks_ties_and_lone_rows_drop(self):
        a = [row("Ahri", ["Q: 40 → 35"]), row("Ghost", ["X: 1 → 2"])]
        b = [row("Ahri", ["Q: 40 → 36"])]
        c = [row("Ahri", ["Q: 40 → 35"])]
        (rows, same), calls = self.agree(a, b, c)
        self.assertFalse(same)
        self.assertEqual(calls, 3)
        self.assertEqual([(r["name"], r["changes"], r["agreed"]) for r in rows], [("Ahri", ["Q: 40 → 35"], True)])

    def test_three_different_numbers_keep_the_row_unagreed(self):
        (rows, _), _ = self.agree([row("Ahri", ["Q: 1"])], [row("Ahri", ["Q: 2"])], [row("Ahri", ["Q: 3"])])
        self.assertEqual([(r["changes"], r["agreed"]) for r in rows], [(["Q: 1"], False)])


class Hits(unittest.TestCase):
    ITEMS: ClassVar[dict] = {"6699": "Voltaic Cyclosword", "6692": "Eclipse", "3071": "Black Cleaver"}
    BUILD: ClassVar[dict] = {"items": {"6699": 70.0, "6692": 4.0}, "start": {"6692": 30.0}, "boots": {}, "runes": {}}

    def hits(self, rows):
        return preview.khazix_hits(rows, common.build_share(self.BUILD), self.ITEMS, {})

    def test_unagreed_numbers_stay_flagged_in_the_output(self):
        rows = [
            {**row("Cyclosword", ["Damage: [9% / 7%] → [8% / 6%]"], section="SYSTEM NERFS"), "agreed": False},
            {**row("Eclipse", ["AD: 60 → 65"], section="ITEM BUFFS"), "agreed": True},
            row("Black Cleaver", ["AD: 40 → 45"], section="ITEM BUFFS"),  # an old file without the flag
        ]
        hits = self.hits(rows)
        self.assertEqual([(h["name"], h["agreed"]) for h in hits], [("Voltaic Cyclosword", False), ("Eclipse", True)])

    def test_share_is_the_shared_max_rule(self):
        # Eclipse is an item (4%) and a starter (30%): the bigger share, as on the live patch (fetch.hits_of)
        hit = self.hits([row("Eclipse", ["AD: 60 → 65"], section="ITEM BUFFS")])
        self.assertEqual(hit[0]["share"], 30.0)

    def test_a_split_item_change_is_typed_by_its_melee_side(self):
        r = {**row("Cyclosword", ["Bonus AD: [15 / 12] → [18 / 10]"], section="ITEM NERFS"), "agreed": True}
        self.assertEqual(self.hits([r])[0]["type"], "buff")

    def test_unconfirmed_numbers_do_not_type_the_change(self):
        # The page hides these numbers, so the tag must come from the section both reads agreed on.
        r = {**row("Cyclosword", ["Bonus AD: [15 / 12] → [18 / 10]"], section="ITEM NERFS"), "agreed": False}
        self.assertEqual(self.hits([r])[0]["type"], "nerf")


ARTICLE = """
<p>Riot revealed Patch 26.23. Vi gets 10 more damage and Voltaic Cyclosword goes from 9%/7% to 8%/6%.</p>
<h2>In Brief</h2><ul><li>Mel is buffed: Q 5-25 to 6-26.</li></ul>
<h3>Vi Buffs</h3><ul><li>E base damage increased from 10-90 to 10-110.</li></ul>
<h3>Viego Nerfs</h3><ul><li>Q damage reduced from 25% to 20%.</li></ul>
<h3>Mel Buffs</h3><p><strong>Q</strong></p><ul><li>Subsequent bolt damage from 5-25 to 6-26.</li></ul>
<h3>Mel Is Getting Another Buff</h3><p>Her W shield goes from 50-170 to 50-210.</p>
<h2>Voltaic Cyclosword Is Getting Nerfed</h2><ul><li>Melee reduced from 9% to 8%.</li>
<li>Ranged reduced from 7% to 6%.</li></ul>
<p>Also, K&#8217;Sante W mana goes from 45-65 to 45.</p>
"""


class CrossCheck(unittest.TestCase):
    def check(self, rows, arts=None):
        arts = arts or [
            {"title": {"rendered": "Patch 26.23 Preview"}, "link": "https://x/p", "content": {"rendered": ARTICLE}}
        ]
        with mock.patch.object(preview, "get", return_value=json.dumps(arts)):
            return preview.cross_check("26.23", rows, {"6699": "Voltaic Cyclosword"})

    def test_numbers_must_sit_under_the_row_they_belong_to(self):
        rows = [
            row("Vi", ["E Damage: 10-90 → 10-110"]),
            row("Viego", ["Q: 25% → 20%"]),
            row("Vi", ["W: 25% → 20%"]),  # numbers in the article, but under Viego: a mismatch for Vi
        ]
        cc = self.check(rows)
        self.assertEqual([r["checked"] for r in rows], [[True], [True], [False]])
        self.assertEqual((cc["checked"], cc["matched"]), (3, 2))

    def test_every_heading_naming_the_row_counts_and_short_names_use_the_full_one(self):
        rows = [
            row("Mel", ["Q: 5-25 → 6-26", "W Shield: 50-170 → 50-210"]),
            row("Cyclosword", ["[9% / 7%] → [8% / 6%]"]),
        ]
        self.check(rows)
        self.assertEqual([r["checked"] for r in rows], [[True, True], [True]])

    def test_a_row_named_only_in_a_paragraph_and_a_row_never_named(self):
        rows = [row("K'Sante", ["W Mana: 45-65 → 45"]), row("Annie", ["R: 1150 → 1275"])]
        cc = self.check(rows)
        self.assertEqual(rows[0]["checked"], [True])
        self.assertNotIn("checked", rows[1])  # not a mismatch: GameRiv just doesn't cover it
        self.assertEqual(cc["rowsNotNamed"], 1)
        self.assertIsNone(preview.entry(rows[1], {}, {})["crossOk"])

    def test_the_preview_article_wins_over_the_patch_notes(self):
        notes = {"title": {"rendered": "Patch 26.23 Notes"}, "link": "https://x/n", "content": {"rendered": ""}}
        pv = {
            "title": {"rendered": "Patch 26.23 Full Preview"},
            "link": "https://x/p",
            "content": {"rendered": ARTICLE},
        }
        self.assertEqual(self.check([], [notes, pv])["article"], "https://x/p")


class Resolve(unittest.TestCase):
    ITEMS: ClassVar[dict] = {
        "6699": "Voltaic Cyclosword",
        "3071": "Black Cleaver",
        "3153": "Blade of The Ruined King",
        "6692": "Eclipse",
        "1": "Doran's Blade",
        "2": "Doran's Blade",
        "4": "Shadow Blade",
        "8": "Long Sword",
    }

    def test_exact_then_unique_tail(self):
        self.assertEqual(preview.resolve("Eclipse", self.ITEMS), ("6692", "Eclipse"))
        self.assertEqual(preview.resolve("Cyclosword", self.ITEMS), ("6699", "Voltaic Cyclosword"))
        self.assertEqual(preview.resolve("Ruined King", self.ITEMS), ("3153", "Blade of The Ruined King"))

    def test_ambiguous_short_or_unknown_names_resolve_to_nothing(self):
        self.assertEqual(preview.resolve("Blade", self.ITEMS), (None, None))  # Doran's Blade and Shadow Blade
        self.assertEqual(preview.resolve("word", self.ITEMS), (None, None))  # under 5 letters
        self.assertEqual(preview.resolve("Hubris", self.ITEMS), (None, None))

    def test_ids_sharing_one_name_count_as_one(self):
        same = {"1": "Doran's Blade", "2": "Doran's Blade"}
        self.assertEqual(preview.resolve("s Blade", same), ("2", "Doran's Blade"))


if __name__ == "__main__":
    unittest.main()
