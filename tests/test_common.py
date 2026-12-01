"""Shared helpers of scripts/common.py. Run: python3 -m unittest discover tests"""

import json
import stat
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import common


class WriteJson(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.path = self.dir / "data" / "x.json"

    def test_writes_the_usual_format_readable_by_others(self):
        common.write_json(self.path, {"name": "Kha'Zix", "arrow": "→"})
        self.assertEqual(self.path.read_text(encoding="utf-8"), '{\n "name": "Kha\'Zix",\n "arrow": "→"\n}\n')
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o644)
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])

    def test_ascii_option(self):
        common.write_json(self.path, {"a": "→"}, ensure_ascii=True)
        self.assertEqual(json.loads(self.path.read_text()), {"a": "→"})
        self.assertIn("\\u2192", self.path.read_text())

    def test_a_failed_write_keeps_the_old_file_and_leaves_no_temp(self):
        common.write_json(self.path, {"v": 1})
        with self.assertRaises(TypeError):
            common.write_json(self.path, {"v": object()})
        self.assertEqual(json.loads(self.path.read_text()), {"v": 1})
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])


class BuildShare(unittest.TestCase):
    def test_max_over_item_lists_and_runes_kept_apart(self):
        build = {"items": {"1": 10.0, "2": 7.0}, "start": {"1": 60.0}, "boots": {"3": 40.0}, "runes": {"1": 55.0}}
        self.assertEqual(
            common.build_share(build),
            {("item", "1"): 60.0, ("item", "2"): 7.0, ("item", "3"): 40.0, ("rune", "1"): 55.0},
        )

    def test_no_build(self):
        self.assertEqual(common.build_share(None), {})
        self.assertEqual(common.build_share({"items": {"1": 5.0}}), {("item", "1"): 5.0})


class Names(unittest.TestCase):
    def test_to_label(self):
        self.assertEqual(common.to_label("16.23"), "26.23")
        self.assertEqual(common.to_label("15.1"), "25.1")
        self.assertEqual(common.to_label("14.24"), "14.24")
        self.assertEqual(common.to_label("26.23"), "26.23")

    def test_norm(self):
        self.assertEqual(common.norm("Kha'Zix"), "khazix")
        self.assertEqual(common.norm(None), "")


class Qwik(unittest.TestCase):
    def test_references_resolve_and_bookkeeping_keys_drop(self):
        objs = [{"popularItem": "1", "$$scope": "x"}, ["2", 7], "deep", {"self": "3"}]
        h = f'<script type="qwik/json">{json.dumps({"objs": objs})}</script>'
        got, r = common.qwik_objects(h)
        self.assertEqual(got, objs)
        self.assertEqual(r(objs[0]), {"popularItem": ["deep", 7]})
        self.assertIsNone(r("3", depth=common.QWIK_DEPTH))  # a reference loop stops at the depth cap
        self.assertIsNone(common.qwik_objects("<html></html>"))


if __name__ == "__main__":
    unittest.main()
