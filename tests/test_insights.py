"""Math and parsing of scripts/insights.py on small hand-made inputs. Run: python3 -m unittest discover tests"""

import io
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import insights as I


class Imports(unittest.TestCase):
    def test_insights_does_not_import_fetch(self):
        # fetch imports insights at the top; insights must not import fetch back (it takes get/text_of from common)
        code = "import sys, insights; sys.exit('fetch' in sys.modules)"
        scripts = Path(I.__file__).resolve().parent
        done = subprocess.run([sys.executable, "-c", code], cwd=scripts, check=False)
        self.assertEqual(done.returncode, 0)


class Math(unittest.TestCase):
    def test_nerf_line_slides_with_ban_rate(self):
        f = I.FRAMEWORK["low"]  # 54 -> 52.5 as bans go 7 -> 35 %
        self.assertEqual(I.nerf_line(3, f), 54)
        self.assertEqual(I.nerf_line(40, f), 52.5)
        self.assertAlmostEqual(I.nerf_line(21, f), 53.25)
        self.assertEqual(I.nerf_line(0, I.FRAMEWORK["high"]), 53.5)

    def test_wilson_interval_contains_the_rate(self):
        lo, hi = I.wilson(5, 7)
        self.assertTrue(lo < 71 < hi)
        self.assertEqual(I.wilson(9, 299), (2, 6))

    def test_shrink_pulls_small_samples_harder(self):
        rows = [(5, 5000), (-5, 5000), (2, 4000), (-2, 4000), (3, 3000), (20, 100)]
        _, _, used, out = I.shrink(rows)
        self.assertEqual(used, 5)
        self.assertAlmostEqual(out[0], 5, delta=0.6)  # big sample barely moves
        self.assertLess(out[5], 10)  # 100-game +20 is mostly luck

    def test_shrink_refuses_too_few_rows(self):
        with self.assertRaises(ValueError):
            I.shrink([(5, 5000)])

    def test_counters_rank_by_matchup_effect_not_raw_win_rate(self):
        # [id, his wr, delta2, effect with strengths removed, meet %, games]
        enemy = [
            [1, 47, 0, -1, 20, 20000],  # strong champion, matchup itself normal
            [2, 49, 0, -4, 5, 20000],  # weak champion he still struggles into
            [3, 52, 0, 2, 10, 20000],
            [4, 50, 0, 0, 10, 20000],
            [5, 51, 0, 1, 10, 20000],
        ]
        r = I.counters(enemy, 50, {})
        self.assertEqual(r["hardest"][0]["id"], 2)
        self.assertEqual(r["bans"][0]["id"], 1)  # met most, lowest win rate: most given back by a ban

    def test_item_timing_removes_the_minute_trend(self):
        items = [[1, 50 + 0.5 * m, 10, 5000, m] for m in (10, 15, 20, 25, 30)]
        items.append([9, 65, 10, 5000, 20])  # 5 pts above its minute's line
        r = I.item_timing(items, {"9": "Odd"})
        self.assertEqual(r["items"][0]["name"], "Odd")
        self.assertGreater(r["items"][0]["vs"], 3)

    def test_benjamini_hochberg_on_a_known_example(self):
        # m = 5, q = 0.05: thresholds 0.01, 0.02, 0.03, 0.04, 0.05. The largest rank under its threshold is 3
        # (0.025 <= 0.03), so ranks 1-3 are discoveries even though 0.02 > 0.01 alone; 0.045 > 0.04 is not.
        p = [0.045, 0.001, 0.025, 0.02, 0.6]
        self.assertEqual(I.bh(p, 0.05), [False, True, True, True, False])
        self.assertEqual(I.bh([0.04, 0.03], 0.05), [True, True])  # step-up: both pass at rank 2
        self.assertEqual(I.bh([0.2, 0.3], 0.05), [False, False])
        self.assertEqual(I.bh([], 0.05), [])

    def test_item_claims_pass_a_multiple_testing_correction(self):
        # A flat line of 10 big items, one item 1.94 combined SEs off (p ~0.052, like Voltaic 16.23) and one far off.
        items = [[i, 50.0, 10, 10**7, m] for i, m in enumerate(range(10, 30, 2), 1)]
        items += [[98, 50.0 + 1.94 * 0.05, 10, 10**6, 19], [99, 50.0 - 10 * 0.05, 10, 10**6, 21]]
        r = I.item_timing(items, {})
        by = {i["id"]: i for i in r["items"]}
        self.assertAlmostEqual(by[98]["p"], 0.052, delta=0.005)
        self.assertFalse(by[98]["clear"])
        self.assertTrue(by[99]["clear"])
        self.assertEqual(r["fdr"], I.ITEM_FDR)

    def test_a_claim_beyond_its_own_interval_can_still_fall_to_bh(self):
        # Two items each just past 2 x SE (p ~0.04) among 20 tested: raw "beyond chance", not after BH.
        items = [[i, 50.0, 10, 10**7, 10 + i] for i in range(1, 19)]
        items += [[98, 50.0 + 2.05 * 0.05, 10, 10**6, 15], [99, 50.0 - 2.05 * 0.05, 10, 10**6, 20]]
        by = {i["id"]: i for i in I.item_timing(items, {})["items"]}
        self.assertLess(by[98]["p"], 0.05)
        self.assertFalse(by[98]["clear"] or by[99]["clear"])

    def test_counters_list_only_matchups_clear_of_zero(self):
        # spread: big rows +-4 (tau ~4); a +3 on 800 games stays near +3 but its sd (~1.6) keeps it from being clear
        enemy = [
            [1, 46, 0, -4, 20, 50000],
            [2, 54, 0, 4, 20, 50000],
            [3, 46, 0, -4, 20, 50000],
            [4, 54, 0, 4, 20, 50000],
            [5, 50, 0, 0, 10, 50000],
            [6, 50.5, 0, 3, 10, 800],
        ]
        r = I.counters(enemy, 50, {})
        self.assertEqual({o["id"] for o in r["hardest"]}, {1, 3})
        self.assertEqual({o["id"] for o in r["easiest"]}, {2, 4})
        # the +3 on 800 games: shrunk a little, but its 95% interval still reaches 0
        tau2, s2 = r["spread"] ** 2, 2500 / 800
        shrunk, sd = tau2 / (tau2 + s2) * 3, I.shrunk_sd(r["spread"], 800)
        self.assertAlmostEqual(sd, (tau2 * s2 / (tau2 + s2)) ** 0.5)
        self.assertLess(shrunk, I.Z95 * sd)
        self.assertTrue(all(o["clear"] for o in r["hardest"] + r["easiest"]))

    def test_no_clear_matchup_or_ban_gives_empty_lists(self):
        # all rows within noise of 0: nothing to list, no ban suggested
        enemy = [[i, 50 + (i % 2) * 0.5, 0, (i % 3 - 1) * 0.5, 10, 2000] for i in range(1, 11)]
        r = I.counters(enemy, 50, {})
        self.assertEqual((r["hardest"], r["easiest"], r["bans"]), ([], [], []))

    def test_groups_are_cut_by_subtraction(self):
        def tl(rows):  # rows: cid -> (wr, games, br); 1M games per bracket
            return {
                "rows": {c: {"wr": w, "games": g, "pr": g / 1e6 * 100, "br": b} for c, (w, g, b) in rows.items()},
                "avg": 50,
            }

        lists = {
            "all": tl({"a": (50, 300000, 10), "b": (50, 300000, 2)}),
            "platinum_plus": tl({"a": (52, 100000, 12), "b": (48, 100000, 2)}),
            "d2_plus": tl({"a": (54, 20000, 40), "b": (46, 20000, 1)}),
        }
        lists["platinum_plus"]["rows"] = {
            c: {**r, "pr": r["games"] / 4e5 * 100} for c, r in lists["platinum_plus"]["rows"].items()
        }
        lists["d2_plus"]["rows"] = {c: {**r, "pr": r["games"] / 1e5 * 100} for c, r in lists["d2_plus"]["rows"].items()}
        g = I.groups(lists)
        wr, br, _, n = g["low"]["rows"]["a"]
        self.assertEqual(n, 200000)
        self.assertAlmostEqual(wr, 49.0)  # (150k - 52k) / 200k wins, average 50
        self.assertAlmostEqual(br, (10 * 1e6 - 12 * 4e5) / 6e5)
        self.assertAlmostEqual(g["elite"]["rows"]["a"][0], 54)

    def test_framework_nearest_line_and_buff_checks(self):
        gr = {
            "low": {"rows": {"x": (47, 2, 6, 50000)}},
            "high": {"rows": {"x": (52.5, 3, 8, 50000)}},
            "elite": {"rows": {"x": (50, 5, 12, 20000)}},
            "irond3": {"rows": {"x": (48, 2.5, 7, 100000)}},
        }
        f = I.framework(gr, "x")
        self.assertEqual(f["near"]["group"], "high")
        self.assertAlmostEqual(f["near"]["gap"], 52.5 - (53.5 - 1.5 * 3 / 35), places=2)
        self.assertEqual([b["under"] for b in f["buff"]], [True, False])
        self.assertFalse(f["buffAll"])

    def test_elite_ban_rule_needs_two_patches(self):
        gr = {
            "low": {"rows": {}},
            "high": {"rows": {}},
            "elite": {"rows": {"x": (49, 60, 70, 20000)}},
            "irond3": {"rows": {}},
        }
        self.assertLess(I.framework(gr, "x", prev_elite_br=20)["near"]["gap"], 0)
        self.assertGreater(I.framework(gr, "x", prev_elite_br=55)["near"]["gap"], 0)

    def test_rank_curve_uses_the_page_average(self):
        r = I.rank_curve([("Iron", {"wr": 38, "avg": 43, "games": 10000})])
        self.assertEqual(r[0]["vs"], -5)


class Parsing(unittest.TestCase):
    def test_page_average_sentence(self):
        self.assertEqual(I.page_avg("<p>Average Emerald+ Win Rate: <b>51.68</b>%</p>"), 51.68)

    def test_opgg_summary_in_meta_description(self):
        h = (
            '<meta name="description" content="Kha&#x27;Zix Jungle build, patch 16.23, 141,619 games (Ranked Solo/Duo, '
            'Emerald+, All Servers): Win rate 49.41% (95% CI ±0.3 pp)."/><div>Patch 16.23 3 Tier Q W E R</div>'
        )
        self.assertEqual(
            I.opgg(h),
            {"wr": 49.41, "ci": 0.3, "games": 141619, "filter": "Emerald+", "tier": "Tier 3", "patchSeen": "16.23"},
        )

    def test_old_manual_readings_drop_after_their_patch(self):
        p = {"patch": "16.24", "wr": 51, "avg": 51.7, "tier": "B", "games": 100000}
        r = I.sites(p, p, p, None, [{"site": "X", "wr": 49, "fair": None, "patch": "16.23"}])
        self.assertEqual([x["site"] for x in r["rows"]], ["Lolalytics"] * 3)


PAGE = {"patch": "16.23", "wr": 51.0, "avg": 51.7, "tier": "B", "games": 30000, "enemy": [], "items": []}


class Build(unittest.TestCase):
    """build() never raises: each part keeps its own error."""

    def run_build(self, readings_text=None, fetched=None, old=None):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "site-readings.json"
            if readings_text is not None:
                path.write_text(readings_text)
            fetch_all = mock.Mock(
                return_value=fetched or (PAGE, [], PAGE, PAGE, {}, None, None),
                side_effect=None if fetched is not False else ConnectionError("down"),
            )
            with (
                mock.patch.object(I, "READINGS", path),
                mock.patch.object(I, "fetch_all", fetch_all),
                mock.patch("sys.stderr", io.StringIO()),
            ):
                return I.build(old or {}, {}, {}, "2026-12-01")

    def test_unreadable_site_readings_keep_the_live_rows(self):
        out = self.run_build("{not json")
        self.assertEqual(out["errors"]["siteReadings"].split(":")[0], "JSONDecodeError")
        self.assertEqual(len(out["sites"]["rows"]), 3)
        self.assertEqual((out["date"], out["sites"]["date"]), ("2026-12-01", "2026-12-01"))
        self.assertIn("nerf", out["errors"])  # no tier lists: that part fails on its own

    def test_readings_of_the_wrong_shape_are_an_error_too(self):
        self.assertTrue(self.run_build('{"site": "X"}')["errors"]["siteReadings"].startswith("ValueError"))

    def test_missing_readings_are_no_error(self):
        out = self.run_build()
        self.assertNotIn("siteReadings", out.get("errors", {}))
        self.assertTrue(out["early"] is False)

    def test_a_failed_fetch_keeps_the_old_card_and_names_the_error(self):
        self.assertEqual(
            self.run_build(fetched=False, old={"patch": "16.23"}), {"patch": "16.23", "error": "ConnectionError: down"}
        )
        self.assertEqual(self.run_build(fetched=False), {"error": "ConnectionError: down"})


if __name__ == "__main__":
    unittest.main()
