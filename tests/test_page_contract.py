"""The page (app.js) and the data scripts share a few numbers: a change on one side must not break the other."""

import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import common  # noqa: E402
import insights  # noqa: E402

APP = (ROOT / "app.js").read_text()


def js_const(name: str) -> int:
    m = re.search(rf"^const {name} = (\d+);", APP, re.M)
    if not m:
        raise AssertionError(f"app.js has no `const {name} = <number>;`")
    return int(m.group(1))


class PageContract(unittest.TestCase):
    def test_insights_version_matches(self):
        # A bump in insights.VERSION without the page would hide every insight card.
        self.assertEqual(js_const("INSIGHTS_VERSION"), insights.VERSION)

    def test_early_patch_threshold_matches(self):
        self.assertEqual(js_const("EARLY_GAMES"), common.EARLY_GAMES)


if __name__ == "__main__":
    unittest.main()
