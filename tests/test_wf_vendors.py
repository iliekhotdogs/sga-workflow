import json
import sys
import tempfile
import unittest
from pathlib import Path

KIT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(KIT_ROOT / "bin"))
from atlas_vendors import load_fallback, next_review_agent  # noqa: E402

ORDER = ["codex", "claude", "gemini"]
VENDOR = {"codex": "openai", "claude": "anthropic", "gemini": "google"}.__getitem__


class NextReviewAgent(unittest.TestCase):
    def test_order_respected(self):
        self.assertEqual(next_review_agent(ORDER, set(), set(), VENDOR), "codex")
        self.assertEqual(next_review_agent(["gemini", "codex"], set(), set(), VENDOR), "gemini")

    def test_skips_author_vendors(self):
        self.assertEqual(next_review_agent(ORDER, {"openai"}, set(), VENDOR), "claude")
        # A Gemini (Antigravity) author is google, so gemini cannot review it.
        self.assertIsNone(next_review_agent(["gemini"], {"google"}, set(), VENDOR))

    def test_skips_unavailable_agents(self):
        self.assertEqual(next_review_agent(ORDER, {"openai"}, {"claude"}, VENDOR), "gemini")

    def test_exhaustion_returns_none(self):
        self.assertIsNone(next_review_agent(ORDER, {"openai", "google"}, {"claude"}, VENDOR))


class LoadFallback(unittest.TestCase):
    def test_default_when_key_or_file_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.assertEqual(load_fallback(root), ORDER)
            (root / "models.json").write_text(json.dumps({"tiers": {}}), encoding="utf-8")
            self.assertEqual(load_fallback(root), ORDER)

    def test_reads_configured_order(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "models.json").write_text('{"review_fallback": ["gemini"]}', encoding="utf-8")
            self.assertEqual(load_fallback(Path(tmp)), ["gemini"])

    def test_kit_models_json_lists_fallback(self):
        data = json.loads((KIT_ROOT / "models.json").read_text(encoding="utf-8"))
        self.assertEqual(data["review_fallback"], ORDER)


if __name__ == "__main__":
    unittest.main()
