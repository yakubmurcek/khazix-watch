"""Verdict threshold and live-patch forecast of scripts/fetch.py on hand-made patches.

Run: python3 -m unittest discover tests"""

import datetime as dt
import io
import json
import random
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path
from typing import ClassVar
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import fetch as F

FIXTURES = Path(__file__).resolve().parent / "fixtures"
SCHED = {"26.21": "2026-10-21", "26.22": "2026-11-04", "26.23": "2026-11-18", "26.24": "2026-12-09"}
BIG = 10**9  # games: no sampling noise on the patches before the live one


def patch(n, wr, games=BIG, avg=50.0):
    return {
        "patch": f"16.{n}",
        "wr": wr,
        "avgWr": avg,
        "games": games,
        "pr": 5.0,
        "rank": 10,
        "build": None,
        "date": SCHED[f"26.{n}"],
    }


def three(wr_live, games, sigmas=None):
    """16.21 and 16.22 equal (drift 0), 16.23 live: its move is wr_live - 50, or `sigmas` x its own SE."""
    if sigmas is not None:
        se = 100 * (0.25 * (1 / BIG + 1 / games)) ** 0.5
        wr_live = 50 + sigmas * se
    return [patch(21, 50.0), patch(22, 50.0), patch(23, wr_live, games)]


def verdict(ps, today):
    ver, _ = F.verdicts(ps, {}, None, SCHED, today)
    return ver[-1]["measured"]


class Threshold(unittest.TestCase):
    """The z rule alone: drift held at 0 here (the patches carry no notes, so drift would be the pooled prior);
    drift has its own tests below."""

    LIVE, DONE = "2026-12-01", "2026-12-10"  # 26.24 goes live 2026-12-09

    def setUp(self):
        patcher = mock.patch.object(F, "DRIFT_POOLED", 0.0)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_live_patch_needs_the_stricter_threshold(self):
        m = verdict(three(None, 100000, sigmas=2.3), self.LIVE)
        self.assertEqual(m["verdict"], "unclear")
        self.assertAlmostEqual(m["band"] / m["se"], F.LIVE_Z, delta=0.1)
        self.assertEqual(verdict(three(None, 100000, sigmas=2.7), self.LIVE)["verdict"], "stronger")

    def test_finished_patch_keeps_two_sigma(self):
        m = verdict(three(None, 100000, sigmas=2.3), self.DONE)
        self.assertEqual(m["verdict"], "stronger")
        self.assertAlmostEqual(m["band"] / m["se"], F.DONE_Z, delta=0.1)
        self.assertEqual(verdict(three(None, 100000, sigmas=-1.8), self.DONE)["verdict"], "same")

    def test_older_patches_unchanged_while_one_is_live(self):
        ps = [
            patch(21, 50.0),
            patch(22, 50.0 + 2.3 * 100 * (0.25 * 2 / 100000) ** 0.5, 100000),
            patch(23, 50.0, 100000),
        ]
        ps[0]["games"] = 100000
        ver, drift = F.verdicts(ps, {}, None, SCHED, self.LIVE)
        m = ver[1]["measured"]
        self.assertAlmostEqual(m["band"] / (m["se"] ** 2 + drift**2) ** 0.5, F.DONE_Z, delta=0.05)

    def test_no_schedule_means_the_last_patch_is_live(self):
        ver, _ = F.verdicts(three(None, 100000, sigmas=2.3), {}, None, None, self.DONE)
        self.assertEqual(ver[-1]["measured"]["verdict"], "unclear")

    def test_synthetic_null_live_rule_keeps_false_calls_near_five_percent(self):
        """No real change, 21 days of 7.3k games a day, the verdict re-run every 6 h: the share of patches that
        ever get called stronger/weaker. At 2 sigma repeated looks inflate it to ~22%; LIVE_Z holds it at ~6% (no noise
        on the patch before here, so a bit above the doc's 4.55%)."""
        rnd, runs, per_look = random.Random(7), 600, 7300 / 4
        called = {F.LIVE_Z: 0, F.DONE_Z: 0}
        z_orig = F.LIVE_Z
        try:
            for z in called:
                F.LIVE_Z = z
                rnd.seed(7)
                for _ in range(runs):
                    wins = games = 0
                    for _look in range(84):
                        games += per_look
                        wins += rnd.gauss(per_look / 2, (per_look / 4) ** 0.5)
                        if games < F.EARLY_GAMES:
                            continue
                        if verdict(three(100 * wins / games, int(games)), self.LIVE)["verdict"] != "unclear":
                            called[z] += 1
                            break
        finally:
            F.LIVE_Z = z_orig
        live, two = called[F.LIVE_Z] / runs, called[F.DONE_Z] / runs
        self.assertLess(live, 0.08)
        self.assertGreater(two, 0.15)


NOTHING = {"champions": [], "items": [], "runes": [], "systems": []}  # a patch whose notes touch nobody


class Drift(unittest.TestCase):
    @staticmethod
    def move(delta, se=0.0):
        return {"delta": delta, "se": se}

    def test_only_untouched_patches_count_and_unreadable_notes_count_as_touched(self):
        k, pooled = F.DRIFT_PRIOR_PATCHES, F.DRIFT_POOLED
        quiet = [self.move(0.5, 0.3), self.move(-0.5, 0.3)]  # own estimate 0.25 - 0.09 = 0.16
        touched = [self.move(3.0), self.move(-2.0), self.move(4.0)]
        hits = [[], [], [{"kind": "champion"}], [{"kind": "item"}], None]
        got = F.drift_of(quiet + touched, hits)
        self.assertAlmostEqual(got, ((2 * 0.16 + k * pooled**2) / (2 + k)) ** 0.5, places=6)

    def test_no_untouched_patch_gives_the_pooled_value(self):
        self.assertAlmostEqual(F.drift_of([self.move(2.0)], [[{"kind": "jungle"}]]), F.DRIFT_POOLED)
        self.assertAlmostEqual(F.drift_of([], []), F.DRIFT_POOLED)

    def test_many_quiet_patches_win_over_the_prior_and_the_estimate_is_clipped_after_shrinking(self):
        many = F.drift_of([self.move(0.0, 0.0)] * 1000, [[]] * 1000)
        self.assertLess(many, 0.03)  # his own 0 dominates
        # own estimate below zero (moves smaller than their sampling error) pulls the prior down, not to 0
        neg = F.drift_of([self.move(0.0, 0.2)] * 4, [[]] * 4)
        k = F.DRIFT_PRIOR_PATCHES
        self.assertAlmostEqual(neg, ((4 * -0.04 + k * F.DRIFT_POOLED**2) / (4 + k)) ** 0.5, places=6)

    def test_verdicts_take_drift_from_the_untouched_patches(self):
        # 16.21 -> 16.22: big move, his own nerf; 16.22 -> 16.23: quiet, no move; 16.23 -> live 16.24.
        sched = {**SCHED, "26.24": "2026-12-09", "26.25": "2026-12-23"}
        ps = [patch(21, 50.0), patch(22, 47.0), patch(23, 47.0)]
        live = {**patch(23, 47.0), "patch": "16.24", "date": "2026-12-09"}
        notes = {
            "26.22": {**NOTHING, "champions": [{"slug": "khazix", "name": "Kha'Zix", "id": None}]},
            "26.23": NOTHING,
            "26.24": NOTHING,
        }
        _, drift = F.verdicts([*ps, live], notes, None, sched, "2026-12-10")
        k = F.DRIFT_PRIOR_PATCHES
        self.assertAlmostEqual(drift, round((k * F.DRIFT_POOLED**2 / (1 + k)) ** 0.5, 2))


NOW = dt.datetime(2026, 11, 20, 12, tzinfo=dt.UTC)  # 26.23 day 2.5 of 21


class Forecast(unittest.TestCase):
    def ps(self, live_wr=50.3, games=18000, last_wr=49.67):
        return [patch(21, 50.0, 150000, 51.7), patch(22, last_wr, 150000, 50.0), patch(23, live_wr, games, 50.0)]

    def test_untouched_patch_forecasts_from_day_one_between_prior_and_data(self):
        f = F.forecast(self.ps(games=9000), SCHED, "none", NOW)
        self.assertIsNotNone(f)
        prior = 0.014 + 0.968 * -0.33
        self.assertTrue(prior < f["gap"] < 0.3)  # shrunk from the raw +0.3 toward the prior
        self.assertLess(f["lo"], f["gap"])
        self.assertLess(f["gap"], f["hi"])
        self.assertAlmostEqual(f["delta"], f["gap"] - f["gapBefore"], places=1)
        self.assertEqual(f["label"], "26.23")

    def test_range_narrows_as_games_come_in(self):
        early = F.forecast(self.ps(games=20000), SCHED, "none", NOW)
        late = F.forecast(self.ps(games=140000), SCHED, "none", dt.datetime(2026, 12, 7, tzinfo=dt.UTC))
        self.assertLess(late["hi"] - late["lo"], early["hi"] - early["lo"])

    def test_direct_change_waits_for_early_games(self):
        self.assertIsNone(F.forecast(self.ps(games=EARLY - 1), SCHED, "nerf", NOW))
        f = F.forecast(self.ps(games=EARLY), SCHED, "nerf", NOW)
        g = F.forecast(self.ps(games=EARLY), SCHED, "buff", NOW)
        self.assertLess(f["gap"], g["gap"])  # same games: a nerf ends lower than a buff
        self.assertEqual(f["change"], "nerf")

    def test_fails_soft(self):
        self.assertIsNone(F.forecast(self.ps()[-1:], SCHED, "none", NOW))  # no patch before
        ps = self.ps()
        ps[-1]["avgWr"] = None
        self.assertIsNone(F.forecast(ps, SCHED, "none", NOW))  # no baseline
        self.assertIsNone(F.forecast(self.ps(), SCHED, "none", dt.datetime(2026, 12, 9, 1, tzinfo=dt.UTC)))  # over

    def test_final_band_uses_the_finished_patch_rule_with_drift(self):
        self.assertIsNone(F.forecast(self.ps(games=9000), SCHED, "none", NOW)["band"])  # no drift given
        f = F.forecast(self.ps(games=9000), SCHED, "none", NOW, drift=0.2)
        p = (49.67 + 50.3) / 200
        se = 100 * (p * (1 - p) * (1 / 150000 + 1 / f["gamesExpected"])) ** 0.5
        self.assertAlmostEqual(f["band"], F.DONE_Z * (se**2 + 0.04) ** 0.5, places=2)
        no_drift = F.forecast(self.ps(games=9000), SCHED, "none", NOW, drift=0.0)
        self.assertLess(no_drift["band"], f["band"])
        self.assertEqual(no_drift["lo"], f["lo"])  # the range itself never takes drift in

    def test_patch_length_falls_back_to_two_weeks(self):
        sched = {k: v for k, v in SCHED.items() if k != "26.24"}
        f = F.forecast(self.ps(games=100000), sched, "none", dt.datetime(2026, 11, 28, tzinfo=dt.UTC))
        self.assertEqual(f["gamesExpected"], 140000)  # 10k a day x 14 days

    def test_direct_label(self):
        v = {"label": "26.23", "hits": [{"kind": "item", "type": "nerf"}]}
        self.assertEqual(F.direct_label(v, []), "none")
        self.assertEqual(F.direct_label(v, [{"label": "26.23", "type": "buff"}]), "buff")
        self.assertEqual(
            F.direct_label({"label": "26.23", "hits": [{"kind": "champion", "type": "new"}]}, []), "change"
        )
        # looks-only and bug-fix entries are not a change he feels
        self.assertEqual(F.direct_label(v, [{"label": "26.23", "type": "cosmetic"}]), "none")
        fix = {
            "kind": "champion",
            "type": "adjust",
            "changes": [{"ability": "Q", "details": ["Bug fix: Q no longer plays the wrong sound"]}],
        }
        self.assertEqual(F.direct_label({"label": "26.23", "hits": [fix]}, []), "none")
        # notes not readable yet and nothing in his history: unknown
        self.assertIsNone(F.direct_label({"label": "26.23", "hits": None}, []))


class Names(unittest.TestCase):
    def test_prev_patch_crosses_the_year(self):
        self.assertEqual(F.prev_patch("16.5"), "16.4")
        self.assertEqual(F.prev_patch("16.1"), "15.24")

    def test_game_version_and_label_round_trip(self):
        self.assertEqual(F.game_version("26.23"), "16.23")
        self.assertEqual(F.game_version("14.9"), "14.9")
        self.assertEqual(F.to_label(F.game_version("25.S1.1")), "25.S1.1")
        for v in ("15.1", "16.23"):
            self.assertEqual(F.game_version(F.to_label(v)), v)


def rsc_page(stream):
    """A Next.js page that pushes `stream` as one RSC chunk."""
    return f'<script>self.__next_f.push([1,"{json.dumps(stream)[1:-1]}"])</script>'


class RscInline(unittest.TestCase):
    def test_a_row_streamed_apart_goes_back_under_the_patch_that_points_at_it(self):
        # 4.9's W lines came as their own row "c0" and ended under the last block (the release)
        s = (
            '0:["$","div",null,{"data-patch":"4.9","children":"$Lc0"}]\n'
            '1:["$","div",null,{"data-patch":"1.0","children":"release"}]\n'
            'c0:["$","li",null,{"children":"W buff"}]\n'
        )
        out = F.rsc_inline(s)
        a, b = out.index('"data-patch":"4.9"'), out.index('"data-patch":"1.0"')
        self.assertTrue(a < out.index("W buff") < b)
        self.assertEqual(out.count("W buff"), 1)
        self.assertNotIn("$Lc0", out)

    def test_a_patch_row_pointed_at_by_another_is_not_repeated(self):
        s = (
            '0:["$","div",null,{"data-patch":"2.0","children":"$1"}]\n'
            '1:["$","div",null,{"data-patch":"1.0","children":"x"}]\n'
        )
        self.assertEqual(F.rsc_inline(s).count('"data-patch":"1.0"'), 1)

    def test_reference_loops_and_streams_without_rows(self):
        s = '0:["$","div",null,{"data-patch":"2.0","children":"$L1"}]\n1:["$L0"]\n'
        self.assertIn('"data-patch":"2.0"', F.rsc_inline(s))
        flat = '"data-patch":"2.0" no rows here'
        self.assertEqual(F.rsc_inline(flat), flat)


class Changes(unittest.TestCase):
    STREAM = (
        '"currentGamePatches":[{"version":"26.23","date":"2026-11-17"},{"version":"26.22","date":"2026-11-03"}],'
        '"data-patch":"26.23","className":"capitalize bg-nerf/10","dateTime":"2026-11-17",'
        '"className":"italic","children":["He wins \\"too\\" much."],'
        '"data-ability":"Q - Taste Their Fear","data-ability-ids":"Q|Q2",'
        '"li","0",{"className":"x","children":"Damage: 80 → 70"},'
        '"li","1",{"className":"x","children":"Cooldown: 4 → 4.5"},'
        '"data-patch":"26.22","className":"capitalize bg-adjust/10",'
        '"data-ability":"General","data-ability-ids":"GEN",'
        '"li","0",{"className":"x","children":"Base AD: 63 → 62"}'
    )

    def test_blocks_parse_into_changes(self):
        with mock.patch.object(F, "get", return_value=rsc_page(self.STREAM)):
            out, dates = F.changes()
        self.assertEqual(dates, {"16.23": "2026-11-17", "16.22": "2026-11-03"})
        self.assertEqual(
            out[0],
            {
                "patch": "16.23",
                "label": "26.23",
                "date": "2026-11-17",
                "type": "nerf",
                "note": 'He wins "too" much.',
                "abilities": [
                    {
                        "name": "Q - Taste Their Fear",
                        "ids": ["Q", "Q2"],
                        "lines": ["Damage: 80 → 70", "Cooldown: 4 → 4.5"],
                    }
                ],
            },
        )
        self.assertEqual((out[1]["type"], out[1]["date"], out[1]["note"]), ("change", None, None))
        self.assertEqual(out[1]["abilities"][0]["lines"], ["Base AD: 63 → 62"])

    def test_a_layout_change_raises_parse_error_not_attribute_error(self):
        no_dates = self.STREAM.split('"data-patch"', 1)[1]
        no_ids = self.STREAM.replace('"data-ability-ids":"GEN"', '"ids":"GEN"')
        for stream, said in ((no_dates, "currentGamePatches"), (no_ids, "26.22: an ability block")):
            with mock.patch.object(F, "get", return_value=rsc_page(stream)), self.assertRaises(F.ParseError) as ex:
                F.changes()
            self.assertIn(said, str(ex.exception))

    def test_a_parse_miss_fails_the_run_and_keeps_the_old_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "khazix.json"
            out.write_text('{"old": true}\n')
            with (
                mock.patch.object(F, "OUT", out),
                mock.patch.object(F, "lola_history", return_value=[patch(22, 51.0)]),
                mock.patch.object(F, "get", return_value="<p>new layout</p>"),
                self.assertRaises(SystemExit) as ex,
            ):
                F.main()
            self.assertIn("currentGamePatches", str(ex.exception.code))
            self.assertIn("keeping old data", str(ex.exception.code))
            self.assertEqual(out.read_text(), '{"old": true}\n')


def entry(name, kind_id=None, changes=None, typ="change", slug=None):
    return {
        "name": name,
        "slug": slug or name.lower().replace(" ", "-"),
        "id": kind_id,
        "type": typ,
        "summary": None,
        "changes": changes or [{"ability": None, "details": ["Damage: 10 → 20"]}],
    }


class Hits(unittest.TestCase):
    BUILD: ClassVar[dict] = {
        "items": {"6692": 40.0, "3071": 3.0},
        "start": {"1103": 60.0},
        "boots": {},
        "runes": {"8010": 55.0},
    }

    def notes(self):
        return {
            "champions": [entry("Kha'Zix", slug="khazix", typ="nerf"), entry("Ahri")],
            "items": [
                entry("Eclipse", "6692", typ="nerf"),
                entry("Black Cleaver", "3071"),  # under MIN_SHARE
                entry("Scorchclaw Pup", None),  # no icon: resolved by name
                entry("Bastion Breaker", "6699"),
            ],  # he doesn't build it
            "runes": [entry("Conqueror", "8010", [{"ability": None, "details": ["Bug fix: icon fixed"]}])],
            "systems": [
                entry("Jungle", typ="buff"),
                entry(
                    "Flash",
                    changes=[
                        {"ability": "Summoner Spells", "details": ["Smite damage up"]},
                        {"ability": None, "details": ["Ward cost down"]},
                    ],
                ),
                entry("Towers"),
            ],
        }

    def test_what_reaches_him(self):
        ids = {"item": {"scorchclawpup": "1103"}, "rune": {}}
        hits = F.hits_of(self.notes(), self.BUILD, ids)
        got = [(h["kind"], h["name"], h["share"]) for h in hits]
        self.assertEqual(
            got,
            [
                ("champion", "Kha'Zix", 100),
                ("item", "Scorchclaw Pup", 60.0),
                ("item", "Eclipse", 40.0),
                ("jungle", "Jungle", 100),
                ("jungle", "Flash", 100),
            ],
        )
        self.assertEqual(hits[1]["id"], "1103")
        flash = hits[-1]
        self.assertEqual([c["details"] for c in flash["changes"]], [["Smite damage up"]])  # only the jungle part

    def test_no_notes_and_no_build(self):
        self.assertIsNone(F.hits_of(None, self.BUILD))
        kinds = {h["kind"] for h in F.hits_of(self.notes(), None)}
        self.assertEqual(kinds, {"champion", "jungle"})

    def test_melee_side_decides_a_split_change(self):
        up = entry("Hubris", typ="nerf", changes=[{"ability": None, "details": ["Melee: 18 (ranged: 12) from 15"]}])
        down = entry("Hubris", typ="buff", changes=[{"ability": None, "details": ["Melee: 12 from 15"]}])
        both = ["Melee: 12 from 15", "Melee: 9 from 8"]
        mixed = entry("X", typ="change", changes=[{"ability": None, "details": both}])
        plain = entry("Y", typ="nerf")
        self.assertEqual([F.melee_type(e) for e in (up, down, mixed, plain)], ["buff", "nerf", "change", "nerf"])

    def test_melee_side_of_a_preview_style_split(self):
        # The preview image writes "[melee / ranged] → [melee / ranged]"; Hubris-shaped: ranged down, melee up.
        hubris = entry(
            "Hubris", typ="nerf", changes=[{"ability": None, "details": ["Bonus AD: [15 / 12] → [18 / 10]"]}]
        )
        cyclo = entry(
            "Cyclosword", typ="nerf", changes=[{"ability": None, "details": ["Damage: [9% / 7%] HP → [8% / 6%] HP"]}]
        )
        page = entry(
            "Z", typ="buff", changes=[{"ability": None, "details": ["Melee: 9% / Ranged: 7% → Melee: 8% / Ranged: 8%"]}]
        )
        unsplit = entry("W", typ="buff", changes=[{"ability": None, "details": ["Damage: 10 → 8"]}])
        self.assertEqual([F.melee_type(e) for e in (hubris, cyclo, page, unsplit)], ["buff", "nerf", "nerf", "buff"])

    def test_an_item_listed_twice_keeps_its_bigger_share(self):
        build = {"items": {"1": 30.0}, "start": {"1": 50.0}, "boots": {}, "runes": {}}
        notes = {**NOTHING, "items": [entry("Thing", "1", typ="nerf")]}
        self.assertEqual(F.hits_of(notes, build)[0]["share"], 50.0)


class Schedule(unittest.TestCase):
    PAGE = (
        "<table><tr><th>Patch</th><th>Date</th></tr>"
        "<tr><td>26.24</td><td>December 9, 2026 (Wednesday)</td></tr>"
        "<tr><td>27.01</td><td><b>January 8, 2027</b></td></tr>"
        "<tr><td>27.02</td><td>TBD</td></tr></table>"
    )
    OLD: ClassVar[dict] = {"26.20": "2026-10-07", "26.25": "2026-12-23"}

    def test_rows_parse_and_only_past_old_dates_stay(self):
        with mock.patch.object(F, "get", return_value=self.PAGE), mock.patch("sys.stderr", io.StringIO()) as err:
            got = F.schedule(self.OLD, "2026-12-01")
        self.assertEqual(got, {"26.20": "2026-10-07", "26.24": "2026-12-09", "27.1": "2027-01-08"})
        self.assertIn("27.02", err.getvalue())

    def test_page_down_or_empty_keeps_the_old_dates(self):
        boom = urllib.error.URLError("down")
        with mock.patch.object(F, "get", side_effect=boom), mock.patch("sys.stderr", io.StringIO()):
            self.assertEqual(F.schedule(self.OLD, "2026-12-01"), self.OLD)
        with mock.patch.object(F, "get", return_value="<p>moved</p>"), mock.patch("sys.stderr", io.StringIO()):
            self.assertEqual(F.schedule(self.OLD, "2026-12-01"), self.OLD)


def lola_page(patch="16.22", avg=True, games=True):
    return (
        f"<p>Kha'Zix has a 51.38% win rate in Emerald+ on Patch {patch} coming in at rank 22 of 78 and graded"
        f" A- Tier.</p><div>51.38 % Win Rate</div><div>6.0 % Pick Rate</div><div>3.95 % Ban Rate</div>"
        + ("<div>168,639 Games</div>" if games else "")
        + ("<p>Average Emerald+ Win Rate: 51.71%</p>" if avg else "")
    )


def http_404(url):
    raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)


class LolaPatch(unittest.TestCase):
    def test_a_good_page(self):
        with mock.patch.object(F, "get", return_value=lola_page()):
            row = F.lola_patch("16.22")
        keys = ("patch", "wr", "pr", "br", "games", "rank", "of", "tier", "avgWr", "elo")
        self.assertEqual(
            {k: row[k] for k in keys},
            {
                "patch": "16.22",
                "wr": 51.38,
                "pr": 6.0,
                "br": 3.95,
                "games": 168639,
                "rank": 22,
                "of": 78,
                "tier": "A-",
                "avgWr": 51.71,
                "elo": "Emerald+",
            },
        )
        self.assertIsNone(row["build"])

    def test_only_a_404_means_no_data(self):
        with mock.patch.object(F, "get", side_effect=http_404):
            self.assertIsNone(F.lola_patch("16.1"))

    def test_a_page_that_stopped_parsing_raises(self):
        for page in ("<p>new layout</p>", lola_page(avg=False), lola_page(games=False)):
            with mock.patch.object(F, "get", return_value=page), self.assertRaises(F.ParseError):
                F.lola_patch("16.20")

    def test_a_parse_miss_in_history_fails_the_run_and_keeps_the_old_json(self):
        pages = {"": lola_page("16.23"), "16.22": lola_page("16.22"), "16.21": "<p>new layout</p>"}

        def get(url):
            return pages[url.partition("&patch=")[2]]

        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "khazix.json"
            out.write_text('{"old": true}\n')
            with (
                mock.patch.object(F, "OUT", out),
                mock.patch.object(F, "get", side_effect=get),
                mock.patch.object(F.time, "sleep"),
                self.assertRaises(SystemExit) as ex,
            ):
                F.main()
            self.assertIn("16.21", str(ex.exception.code))
            self.assertEqual(out.read_text(), '{"old": true}\n')

    def test_history_ends_at_the_first_404(self):
        pages = {"": lola_page("16.23"), "16.22": lola_page("16.22")}

        def get(url):
            p = url.partition("&patch=")[2]
            return pages[p] if p in pages else http_404(url)

        with mock.patch.object(F, "get", side_effect=get), mock.patch.object(F.time, "sleep"):
            self.assertEqual([r["patch"] for r in F.lola_history()], ["16.22", "16.23"])


class Fixtures(unittest.TestCase):
    """Trimmed real pages captured 2026-12-01 (tests/fixtures): the parsers against each source's actual markup."""

    def page(self, name):
        return (FIXTURES / name).read_text(encoding="utf-8")

    def test_lolalytics_build_page(self):
        with mock.patch.object(F, "get", return_value=self.page("lolalytics-build-16.22.html")):
            row = F.lola_patch("16.22")
        build = row.pop("build")
        self.assertEqual(
            row,
            {
                "patch": "16.22",
                "wr": 51.38,
                "pr": 6.0,
                "br": 3.95,
                "games": 168639,
                "rank": 22,
                "of": 78,
                "tier": "A-",
                "avgWr": 51.71,
                "elo": "Emerald+",
            },
        )
        self.assertEqual(build["items"]["6699"], 77.86)  # Voltaic Cyclosword, his core item
        self.assertEqual(build["start"], {"3340": 65.31, "1102": 57.51})
        self.assertEqual(build["itemWr"]["3158"], [52.15, 94752])
        # Stat shards (5xxx) and runes under 1% stay out; a rune's share is primary + secondary tree.
        self.assertEqual(build["runes"], {"8112": 1.2, "8135": 70.7, "8143": 79.0, "8210": 10.8})

    def test_riftpatchnotes_champion_page(self):
        with mock.patch.object(F, "get", return_value=self.page("riftpatchnotes-khazix.html")):
            out, dates = F.changes()
        self.assertEqual(dates, {"16.23": "2026-11-17", "16.19": "2026-09-22", "16.5": "2026-03-03"})
        self.assertEqual(
            [(c["label"], c["type"], c["date"]) for c in out],
            [
                ("26.19", "buff", "2026-09-22"),
                ("26.5", "nerf", "2026-03-03"),
                ("4.9", "nerf", "2014-06-04"),
                ("4.2", "change", "2014-02-10"),
            ],
        )
        self.assertEqual(
            out[0]["abilities"][2],
            {"name": "Evolved Wings", "ids": ["E"], "lines": ["Bonus range increased to 300 from 200."]},
        )
        self.assertTrue(out[0]["note"].startswith("Kha'Zix has been on the fringe of the meta"))
        # 26.5's date, label, note and abilities are rows of their own ("$L79".."$L7d"), put back by rsc_inline
        self.assertEqual(
            [(a["name"], a["ids"]) for a in out[1]["abilities"]], [("Stats", ["GEN"]), ("Taste Their Fear", ["Q"])]
        )
        self.assertIsNotNone(out[1]["note"])
        # 4.9's last W lines are rows of their own ("$Lc7".."$Lcb") streamed after 4.2: they must stay under 4.9
        w = next(a for a in out[2]["abilities"] if a["name"] == "Evolved Spike Racks")
        self.assertEqual(len(w["lines"]), 3)
        self.assertEqual(out[3]["abilities"], [])
        self.assertNotIn("$L", json.dumps(out))

    def test_riot_patch_schedule(self):
        with mock.patch.object(F, "get", return_value=self.page("riot-patch-schedule.html")):
            got = F.schedule({}, "2026-12-01")
        self.assertEqual(len(got), 24)
        self.assertEqual(
            {k: got[k] for k in ("26.1", "26.4", "26.23", "26.24")},
            {"26.1": "2026-01-08", "26.4": "2026-02-19", "26.23": "2026-11-18", "26.24": "2026-12-09"},
        )


EARLY = F.EARLY_GAMES

if __name__ == "__main__":
    unittest.main()
