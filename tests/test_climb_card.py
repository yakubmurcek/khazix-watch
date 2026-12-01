"""Row selection of scripts/climb_card.py on hand-made rows, plus the picks on the real research file.
Run: python3 -m unittest discover tests"""

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import climb_card as C

REP = {"effect": 0.1, "se": 0.01, "games": 1000, "ok": True}
CTRL = {"ctrlMean": -1.0}


def row(
    family,
    lever,
    effect,
    per_game=None,
    specific=False,
    leaning=False,
    rep=True,
    lever_=True,
    fdr=True,
    note="",
    controls=True,
    grade=None,
    applies=1.0,
):
    return {
        "family": family,
        "lever": lever,
        "effect": effect,
        "ci_low": effect - 0.5,
        "ci_high": effect + 0.5,
        "applies": applies,
        "per_game": effect if per_game is None else per_game,
        "note": note,
        "survives_fdr": fdr,
        "kha_specific": specific,
        "kha_leaning": leaning,
        "is_lever": lever_,
        "replication_16_13_20": REP if rep else None,
        "vsControls": CTRL if controls else None,
        "grade": grade
        or (
            "kha-specific"
            if specific
            else "kha-leaning (most extreme of 9 junglers)"
            if leaning
            else "within the jungler range"
        ),
    }


class Selection(unittest.TestCase):
    def test_ban_takes_the_best_kha_row_not_a_shared_one(self):
        rows = [
            row("ban", "Ban Thresh (support)", 0.22, 0.216),  # shared with the controls
            row("ban", "Ban Kai'Sa (bot)", 0.21, 0.21, leaning=True, note="his WR vs Kai'Sa -3.10 +- 0.70 vs"),
            row("ban", "Ban Naafiri (jungle)", 0.30, 0.30, leaning=True, rep=False),  # doesn't replicate
            row("ban", "Ban Zed (jungle)", -0.06, -0.06, leaning=True, lever_=False),  # easy matchup
            row("ban", "Ban Yuumi (support)", 0.08, 0.08, leaning=True, fdr=False),
        ]
        b = C.pick_ban(rows)
        self.assertEqual((b["name"], b["img"], b["lane"]), ("Kai'Sa", "Kaisa", "bot"))
        self.assertEqual(b["vs"], -3.1)
        self.assertEqual(b["next"], [])

    def test_no_skill_row_means_the_default_without_a_number(self):
        s = C.pick_skills([row("ban", "Ban Malzahar (mid)", 0.13, leaning=True)])
        self.assertEqual((s["order"], s["edge"]), ("QWE", None))
        s = C.pick_skills([row("skill order", "QEW instead of QWE", 1.45, leaning=True, note="likely win-more")])
        self.assertEqual((s["order"], s["default"], s["edge"], s["winMore"]), ("QEW", "QWE", 1.45, True))

    def test_watch_prefers_the_kha_only_matchup_and_reads_it_from_the_note(self):
        rows = [
            row(
                "ban",
                "Ban Yuumi (support)",
                0.08,
                specific=True,
                applies=0.0224,
                note="meet 2.2% of games; his WR vs Yuumi -3.81 +- 0.82 vs his other games",
            ),
            row("draft", "enemy engage support (Alistar, Leona)", -4.5, leaning=True),
        ]
        w = C.pick_watch(rows)
        self.assertEqual(
            (w["what"], w["effect"], w["grade"], w["checked"]), ("Enemy Yuumi", -3.81, "kha-specific", True)
        )
        self.assertEqual(w["ci"], [-5.4, -2.2])  # 1.96 x SE, as in the doc
        self.assertEqual(w["share"], 2.2)

    def test_watch_falls_back_to_unchecked_teammate_rows_and_says_so(self):
        unchecked = dict(controls=False, rep=False, grade="real, specificity unchecked")
        rows = [
            row("draft", "enemy engage support (Alistar, Leona)", -2.6),  # shared: not shown
            row("draft", "ally engage support", -0.77, per_game=-0.123, **unchecked),  # no faces to show
            row("draft", "ally Zed or Yasuo mid", -1.78, per_game=-0.119, **unchecked),
            row("draft", "ally support Nautilus", -1.2, **unchecked),
        ]
        w = C.pick_watch(rows)
        self.assertEqual(w["what"], "Ally Zed or Yasuo mid")  # by effect, not per game
        self.assertEqual([c["name"] for c in w["champs"]], ["Zed", "Yasuo"])
        self.assertFalse(w["checked"])
        self.assertIsNone(w["others"])

    def test_window_labels(self):
        self.assertEqual(C.window_labels("16.13-16.20"), ("26.13", "26.20"))
        self.assertEqual(C.window_labels("16.24-17.2"), ("26.24", "27.2"))
        with self.assertRaises(ValueError):
            C.window_labels("last ten patches")

    def test_faces_and_ddragon_ids(self):
        self.assertEqual(
            [c["img"] for c in C.faces("enemy engage support (Alistar, Leona, Nautilus, Rell, Rakan)")],
            ["Alistar", "Leona", "Nautilus", "Rell", "Rakan"],
        )
        self.assertEqual([c["name"] for c in C.faces("ally support Nautilus")], ["Nautilus"])
        self.assertEqual(C.faces("ally AP mage bot lane"), [])
        self.assertEqual(
            [C.ddragon_id(n) for n in ["Cho'Gath", "Dr. Mundo", "Twisted Fate", "Kog'Maw", "Wukong"]],
            ["Chogath", "DrMundo", "TwistedFate", "KogMaw", "MonkeyKing"],
        )


class RealResearch(unittest.TestCase):
    """The picks the card shows today; a change in the research JSON should be looked at, not slip through."""

    def test_picks_per_rank(self):
        src = Path(__file__).resolve().parent.parent / "docs" / "research" / "climb-levers-2026-12-01.json"
        out = C.build(json.loads(src.read_text()))
        got = {
            k: (r["ban"]["name"], r["skills"]["order"], r["skills"]["edge"], r["watch"]["what"], r["watch"]["checked"])
            for k, r in out["ranks"].items()
        }
        self.assertEqual(
            got,
            {
                "Iron-Silver": ("Malzahar", "QWE", None, "Ally Zed or Yasuo mid", False),
                "Gold-Plat": ("Naafiri", "QEW", 0.6, "Enemy Yuumi", True),
                "Emerald": ("Kai'Sa", "QEW", 1.45, "Ally Zed or Yasuo mid", False),
                "Diamond": ("Thresh", "QEW", 1.28, "Ally Nautilus (support)", False),
                "Master+": ("Nautilus", "QEW", 1.15, "Enemy engage support", True),
            },
        )
        self.assertEqual(out["ranks"]["Master+"]["watch"]["others"], -2.08)
        self.assertEqual(out["stamp"], "Patches 26.21–26.23 · jungle, per rank · Lolalytics")


if __name__ == "__main__":
    unittest.main()
