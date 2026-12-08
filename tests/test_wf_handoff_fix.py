"""C1 (AC-01): handoff/evidence format slips are repaired; protected lines are never touched."""

import re
import sys
import unittest
from pathlib import Path

KIT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(KIT_ROOT / "bin"))
from atlas_fishbone import _evidence_lines  # noqa: E402
from atlas_handoff_fix import append_autofixes, normalize  # noqa: E402

PID = "2026-12-07-demo"
SHA = "a" * 40
CHECK = "python3 -m pytest -q  tests/test_x.py -k 'a and b'"
EVIDENCE = f"Check: {CHECK}\nObserved: 3 passed\nResult: PASS\nCommit: {SHA}\n"


def handoff(*entries, extra=""):
    return (f"- **Commit:** `{SHA}`\n\n## 1. Output Files Produced\n"
            + "".join(f"- `{path}` — done\n" for path in entries)
            + f"\n## 2. Result and revision\nprojects/{PID}/artifacts/a.md stays in prose\n" + extra)


def section(text, title):
    match = re.search(rf"^## {title}\n(.*?)(?=^## |\Z)", text, re.M | re.S)
    return re.findall(r"^- `([^`]+)`", match[1], re.M) if match else []


class TestNormalize(unittest.TestCase):
    def test_clean_input_is_unchanged(self):
        result = normalize(handoff("repo:bin/x.py"), EVIDENCE, ["repo:bin/x.py"], PID)
        self.assertEqual((result.handoff, result.evidence), (handoff("repo:bin/x.py"), EVIDENCE))
        self.assertEqual((result.fixes, result.rejects), ([], []))

    def test_doubled_project_path(self):
        text = handoff(f"projects/{PID}/artifacts/a.md", f"./projects/{PID}/artifacts/b.md",
                       "projects/other/artifacts/c.md")
        result = normalize(text, EVIDENCE, ["artifacts/a.md"], PID)
        self.assertEqual(section(result.handoff, "1. Output Files Produced"),
                         ["artifacts/a.md", "artifacts/b.md", "projects/other/artifacts/c.md"])
        self.assertEqual(len(result.fixes), 2)
        self.assertIn(f"projects/{PID}/artifacts/a.md stays in prose", result.handoff)

    def test_screenshot_moves_to_supporting_evidence(self):
        text = handoff("artifacts/a.md", "verification/evidence/shot.PNG", f"projects/{PID}/artifacts/clip.mov")
        result = normalize(text, EVIDENCE, ["artifacts/a.md"], PID)
        self.assertEqual(section(result.handoff, "1. Output Files Produced"), ["artifacts/a.md"])
        self.assertEqual(section(result.handoff, "Supporting evidence"),
                         ["verification/evidence/shot.PNG", "artifacts/clip.mov"])
        again = normalize(result.handoff, EVIDENCE, ["artifacts/a.md"], PID)
        self.assertEqual((again.handoff, again.fixes), (result.handoff, []))

    def test_moves_into_existing_supporting_section(self):
        text = handoff("a.gif", extra="\n## Supporting evidence\n- `old.jpg` — x\n\n## 4. Open risks\n- none\n")
        result = normalize(text, EVIDENCE, [], PID)
        self.assertEqual(section(result.handoff, "Supporting evidence"), ["old.jpg", "a.gif"])
        self.assertEqual(result.handoff.count("## Supporting evidence"), 1)
        self.assertIn("## 4. Open risks\n- none\n", result.handoff)

    def test_board_declared_image_stays(self):
        declared = ["repo:docs/logo.png", "artifacts/chart.webp"]
        text = handoff("repo:docs/logo.png", "artifacts/chart.webp")
        result = normalize(text, EVIDENCE, declared, PID)
        self.assertEqual((result.handoff, result.fixes), (text, []))

    def test_split_check_and_observed(self):
        for label_check, label_observed in (("Check:", "Observed:"), ("- **Check:**", "- **Observed:**")):
            split = f"{label_check}\n{CHECK}\n{label_observed}\n\n  3 passed\nResult: PASS\nCommit: {SHA}\n"
            result = normalize(handoff(), split, [], PID)
            self.assertEqual(result.evidence,
                             f"{label_check} {CHECK}\n{label_observed} 3 passed\nResult: PASS\nCommit: {SHA}\n")
            self.assertIn(f"Check: {CHECK}\n", _evidence_lines(result.evidence) + "\n")
            self.assertEqual((len(result.fixes), result.rejects), (2, []))

    def test_crlf_input_is_repaired_as_lf(self):
        split = f"Check: {CHECK}\r\nObserved:\r\n3 passed\r\nResult: PASS\r\n"
        result = normalize(handoff().replace("\n", "\r\n"), split, [], PID)
        self.assertEqual((result.handoff, result.evidence), (handoff(), f"Check: {CHECK}\nObserved: 3 passed\nResult: PASS\n"))
        self.assertEqual((len(result.fixes), result.rejects), (1, []))

    def test_split_label_never_swallows_protected_lines(self):
        for following in ("Result: PASS", f"Commit: {SHA}", f"- **Commit:** `{SHA}`", SHA,
                          "Observed: x", "## Notes", "```"):
            text = f"Check:\n{following}\nResult: PASS\n"
            self.assertEqual(normalize(handoff(), text, [], PID).evidence, text, following)

    def test_no_pass_rejects(self):
        for text in ("Check: x\nObserved: y\n", "Result: FAIL\n", "Result:\nPASS\n",
                     "Result: PASS\nResult: FAIL\n"):
            result = normalize(handoff(), text, [], PID)
            self.assertEqual(len(result.rejects), 1, text)
            self.assertEqual(result.evidence, text)
        self.assertEqual(normalize(handoff(), "- **Result:** `PASS`\n", [], PID).rejects, [])


class TestAppendAutofixes(unittest.TestCase):
    def test_idempotent_and_replaces(self):
        once = append_autofixes(EVIDENCE, ["joined split `Check:` label"])
        self.assertTrue(once.startswith(EVIDENCE))
        self.assertIn("## Auto-fixes\n- joined split `Check:` label\n", once)
        self.assertEqual(append_autofixes(once, ["joined split `Check:` label"]), once)
        replaced = append_autofixes(once + "\n## Notes\nkeep\n", ["other"])
        self.assertEqual(replaced.count("## Auto-fixes"), 1)
        self.assertNotIn("joined", replaced)
        self.assertIn("## Notes\nkeep\n", replaced)

    def test_no_fixes_keeps_the_log(self):
        logged = append_autofixes(EVIDENCE, ["a"])
        self.assertEqual(append_autofixes(logged, []), logged)
        self.assertEqual(append_autofixes(EVIDENCE, []), EVIDENCE)


class TestTemplate(unittest.TestCase):
    def test_examples_are_invisible_to_the_parsers(self):
        text = (KIT_ROOT / "templates" / "HANDOFF.md").read_text(encoding="utf-8")
        for field in ("Workstream / Task ID", "From", "Commit", "Applicable AC IDs", "Status",
                      "Output file", "Result and revision", "Check", "Result", "Evidence",
                      "Supporting evidence", "Open risks"):
            self.assertIn(f"<!-- e.g. {field}: ", text)
        self.assertEqual(section(text, "1. Output Files Produced"), ["<artifacts/file>"])
        self.assertLessEqual(len(text.splitlines()), 40)


if __name__ == "__main__":
    unittest.main()
