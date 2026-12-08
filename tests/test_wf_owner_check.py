"""FB-06 / AC-07: owner checks stay out of the Gauge packet and need a candidate- and round-bound yes."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "bin"))
import atlas_owner_check as owner  # noqa: E402

OLD, NEW = "a" * 40, "b" * 40
ORDER = """# Review
## Required checks
- CHK-01: Browser: upload works
- CHK-02: Owner: Does the animation feel right?
- CHK-03: Tests pass [paths: src/]
- CHK-04:  Owner:  Is the tone friendly?  

## Notes
- CHK-09: Owner: outside the section, left alone
"""


def gate(candidate=NEW, round=2, resolution="yes"):
    return {"key": owner.gate_key("proj", candidate, round), "candidate": candidate, "round": round,
            "resolution": resolution}


class OwnerCheckTests(unittest.TestCase):
    def test_split_removes_only_owner_lines(self):
        packet, questions = owner.split_checks(ORDER)
        assert questions == [("CHK-02", "Does the animation feel right?"), ("CHK-04", "Is the tone friendly?")]
        assert [(q.id, q.question) for q in questions] == questions
        removed = {"- CHK-02: Owner: Does the animation feel right?", "- CHK-04:  Owner:  Is the tone friendly?  "}
        assert packet == "".join(line for line in ORDER.splitlines(True) if line.rstrip("\n") not in removed)

    def test_split_without_owner_lines_is_unchanged(self):
        text = "## Required checks\r\n- CHK-01: Tests pass\r\n"
        assert owner.split_checks(text) == (text, [])

    def test_split_rejects_an_empty_question(self):
        with self.assertRaisesRegex(ValueError, "CHK-01"):
            owner.split_checks("## Required checks\n- CHK-01: Owner:   \n- CHK-02: Tests pass\n")

    def test_gate_key_is_stable_and_bound(self):
        key = owner.gate_key("proj", NEW, 1)
        assert key == owner.gate_key("proj", NEW, 1)
        assert len({key, owner.gate_key("other", NEW, 1), owner.gate_key("proj", OLD, 1),
                    owner.gate_key("proj", NEW, 2)}) == 4

    def test_gate_body_lists_every_question_and_evidence_path(self):
        _, questions = owner.split_checks(ORDER)
        body = owner.gate_body(questions, ["artifacts/clip.mp4", "artifacts/shot.png"])
        for text in ("CHK-02", "Does the animation feel right?", "CHK-04", "Is the tone friendly?",
                     "artifacts/clip.mp4", "artifacts/shot.png"):
            assert text in body
        assert "none recorded" in owner.gate_body(questions, [])

    def test_approves_only_matching_gauge_and_owner_yes(self):
        assert owner.approval_decision("APPROVED", NEW, gate(), NEW, 2, True)[0] is True

    def test_no_owner_checks_needs_no_gate(self):
        assert owner.approval_decision("APPROVED", NEW, None, NEW, 1, False)[0] is True

    def test_does_not_approve(self):
        for verdict, gauge_candidate, vote, owner_checks in [
            ("APPROVED", NEW, None, True),
            ("APPROVED", NEW, gate(resolution=None), True),
            ("APPROVED", NEW, gate(resolution="no"), True),
            ("APPROVED", NEW, gate(candidate=OLD), True),
            ("APPROVED", NEW, gate(round=1), True),
            ("APPROVED", OLD, gate(), True),
            ("APPROVED", OLD, None, False),
            ("CHANGES_REQUIRED", NEW, gate(), True),
        ]:
            with self.subTest(verdict=verdict, gauge_candidate=gauge_candidate, vote=vote, owner_checks=owner_checks):
                approved, reason = owner.approval_decision(verdict, gauge_candidate, vote, NEW, 2, owner_checks)
                assert approved is False and reason


if __name__ == "__main__":
    unittest.main()
