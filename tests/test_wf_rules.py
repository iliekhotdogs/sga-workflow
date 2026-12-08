"""R-15 freeze rule and R-10 Owner-check text (workflow fixes C7, C8)."""
import re
import unittest
from pathlib import Path

RULES = (Path(__file__).resolve().parent.parent / "RULES.md").read_text(encoding="utf-8")


def rule(rule_id):
    match = re.search(rf"^- \*\*{rule_id} \(.*$", RULES, re.M)
    assert match, f"{rule_id} missing"
    return match.group(0)


class FreezeRule(unittest.TestCase):
    def test_r15_has_all_three_clauses(self):
        text = rule("R-15")
        self.assertIn("only after the same failure happens on 2 real jobs", text)
        self.assertIn("at most 1 change per week", text)
        self.assertIn("names the 2 failures it answers", text)


class OwnerChecks(unittest.TestCase):
    def test_r10_documents_syntax_evidence_and_dual_approval(self):
        text = rule("R-10")
        self.assertIn("`- CHK-NN: Owner: <question>`", text)
        self.assertIn("never go to Gauge", text)
        self.assertIn("exactly one owner gate", text)
        self.assertIn("clip or screenshot paths from job evidence", text)
        self.assertIn("Gauge APPROVED for the frozen candidate", text)
        self.assertIn("owner yes on that gate for the same candidate and round", text)
        self.assertIn("does not approve", text)


if __name__ == "__main__":
    unittest.main()
