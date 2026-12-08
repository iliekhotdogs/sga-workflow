"""Review efficiency: realistic-trigger blocking, reused test evidence, and review depth by risk (R-04, R-10)."""

import json
import re
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from harness import KIT_ROOT, board, forge
from test_pr0_plan_review import JOBS, brief
from test_pr3_review import load_cli, report
from test_wf_cli import GAUGE, OWNER, Base, CliRig

sys.path.insert(0, str(KIT_ROOT / "bin"))
import atlas_fishbone as fishbone  # noqa: E402

RULES = (KIT_ROOT / "RULES.md").read_text(encoding="utf-8")


def rule(rule_id):
    return re.search(rf"^- \*\*{rule_id} \(.*$", RULES, re.M).group(0)


class RiskLevelTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.project = Path(self.tmp.name)
        board_data = {"outcome": "Import works.", "outcome_check": "Upload the sample.", "jobs": JOBS}
        (self.project / "FISHBONE.json").write_text(json.dumps(board_data), encoding="utf-8")

    def write(self, risk=None):
        text = brief("Focused")
        if risk is not None:
            text = text.replace("## 2.", f"- **Risk:** `{risk}`\n\n## 2.", 1)
        (self.project / "BRIEF.md").write_text(text, encoding="utf-8")

    def test_lint_parses_each_level_and_defaults_to_normal(self):
        for level in ("high", "normal", "low"):
            with self.subTest(level=level):
                self.write(level)
                result = fishbone.lint_plan(self.project)
                self.assertTrue(result["valid"], result["errors"])
                self.assertEqual(result["risk"]["level"], level)
                self.assertEqual(result["risk"]["review"], fishbone.RISK_REVIEW[level])
        self.write()
        self.assertEqual(fishbone.lint_plan(self.project)["risk"]["level"], "normal")
        self.write("extreme")
        result = fishbone.lint_plan(self.project)
        self.assertFalse(result["valid"])
        self.assertIn("Risk must be high, normal or low", result["errors"][0])

    def test_template_brief_defaults_to_normal(self):
        (self.project / "BRIEF.md").write_text((KIT_ROOT / "templates" / "BRIEF.md").read_text(encoding="utf-8"),
                                               encoding="utf-8")
        self.assertEqual(fishbone.brief_risk(self.project), "normal")


class BlockingBarTests(unittest.TestCase):
    def test_rules_template_and_prompt_name_the_bar(self):
        r10 = rule("R-10")
        self.assertIn("only when it names a realistic trigger in normal single-owner use", r10)
        self.assertIn("`## Known limits`", r10)
        self.assertIn("does not block", r10)
        self.assertIn("`- **Risk:** high|normal|low`", r10)
        self.assertIn("## Known limits", (KIT_ROOT / "templates" / "QA-REVIEW.md").read_text(encoding="utf-8"))
        prompt = json.loads((KIT_ROOT / "bots" / "gauge.json").read_text(encoding="utf-8"))["prompt"]
        for text in ("realistic trigger", "## Known limits", "do not rerun the full suite"):
            self.assertIn(text, prompt)

    def test_r04_allows_a_second_plan_check_only_on_a_new_shape(self):
        self.assertIn("No second plan review unless the board changes shape", rule("R-04"))

    def test_known_limits_only_report_parses_as_approved(self):
        atlas = load_cli()
        text = ("- **Round:** `1 of 2`\n- **Candidate:** `" + "a" * 40 + "`\n- **Verdict:** `APPROVED`\n\n"
                "## Checks\n- CHK-01: PASS — read result.md\n\n## Blocking findings\n- None\n\n"
                "## Known limits\n- A filename with a newline breaks the trailer parser.\n")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "REVIEW-round-1.md"
            path.write_text(text, encoding="utf-8")
            self.assertEqual(atlas.parse_review_report(path)["verdict"], "APPROVED")
        self.assertIsNone(atlas.review_evidence_problem(text, ["CHK-01"]))


class RiskFlowTests(Base):
    def make(self, risk):
        self.rig = rig = CliRig(board(forge("FB-01")), risk=risk)
        self.addCleanup(rig.close)
        return rig

    def test_review_order_lists_test_evidence(self):
        rig = self.make("high")
        candidate = rig.ready(checks=GAUGE)
        result = rig.atlas("review", rig.project, "--ci-run", "https://ci.example/runs/7")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        spec = (rig.project / rig.ledger()["REVIEW-1"]["spec_path"]).read_text(encoding="utf-8")
        section = spec.split("## Test evidence", 1)[1].split("\n## ", 1)[0]
        self.assertIn("FB-01 evidence: verification/evidence/FB-01.md", section)
        self.assertIn(f"CI run for {candidate}: https://ci.example/runs/7", section)
        self.assertIn("do not rerun the full suite", section)

    def test_low_risk_approves_and_delivers_without_gauge(self):
        rig = self.make("low")
        rig.ready(checks=GAUGE)
        code, data = rig.approval()
        self.assertEqual((code, data["code"]), (0, "APPROVED"), data)
        review = rig.atlas("review", rig.project)
        self.assertEqual(review.returncode, 0, review.stdout + review.stderr)
        self.assertIn("REVIEW NOT REQUIRED: risk low", review.stdout)
        delivered = rig.atlas("deliver", rig.project)
        self.assertEqual(delivered.returncode, 0, delivered.stdout + delivered.stderr)
        self.assertEqual(rig.review_starts(), [])

    def test_low_risk_still_needs_closed_jobs(self):
        rig = self.make("low")
        rig.atlas("wave", rig.project)
        self.assertEqual(rig.approval()[0], 2)
        self.assertEqual(rig.atlas("deliver", rig.project).returncode, 2)

    def test_high_risk_still_needs_gauge_approved(self):
        rig = self.make("high")
        candidate = rig.ready(checks=GAUGE)
        self.assertEqual(rig.approval()[1]["code"], "NO_REVIEW")
        self.assertEqual(rig.atlas("deliver", rig.project).returncode, 2)
        rig.atlas("review", rig.project)
        rig.complete("REVIEW-1", report(candidate))
        delivered = rig.atlas("deliver", rig.project)
        self.assertEqual(delivered.returncode, 0, delivered.stdout + delivered.stderr)

    def test_normal_risk_with_owner_check_needs_the_owner_gate(self):
        rig = self.make("normal")
        rig.ready(checks=OWNER)
        self.assertEqual(rig.approval()[1]["code"], "OWNER_PENDING")
        self.assertEqual(rig.atlas("deliver", rig.project, "--no-review").returncode, 2)
        review = rig.atlas("review", rig.project)
        self.assertEqual(review.returncode, 0, review.stdout + review.stderr)
        self.assertEqual(rig.review_starts(), [])
        self.assertEqual(len(rig.calls("gate-create")), 1)
        self.assertEqual(rig.atlas("deliver", rig.project).returncode, 2)
        rig.answer("gate_1", "yes")
        code, data = rig.approval()
        self.assertEqual((code, data["code"]), (0, "APPROVED"), data)
        delivered = rig.atlas("deliver", rig.project)
        self.assertEqual(delivered.returncode, 0, delivered.stdout + delivered.stderr)


if __name__ == "__main__":
    unittest.main()
