"""C6: the resume summary module (bin/atlas_state.py)."""

import json
import sys
import tempfile
import unittest
from pathlib import Path

KIT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(KIT_ROOT / "bin"))

import atlas_fishbone as fishbone  # noqa: E402
import atlas_state  # noqa: E402

CANDIDATE = "a" * 40


class TestResumeSummary(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.project = Path(directory.name).resolve()
        self.write("BRIEF.md", "# Project\n\n- **Active Route:** `Big`\n\n## 1. Goal & Context\nShip the ranking\n"
                   "so readers can check it.\n\n## 3. Definition of Done\n- [ ] `AC-01:` Ordered\n\n"
                   "## 8. Current Status & Next Action\n- **Next Useful Action:** Start the board\n")
        jobs = [self.job("FB-01"), self.job("FB-02"), self.job("FB-03", {"FB-02": "Uses the guide"})]
        self.write("FISHBONE.json", json.dumps({"outcome": "Ranking works", "outcome_check": "Read it", "jobs": jobs}))
        self.write("artifacts/FB-01.md", "done")
        self.write("handoffs/HANDOFF-FB-01.md", "handoff")
        self.write("verification/evidence/FB-01.md", "Result: PASS")
        _, loaded, criteria, _ = fishbone.load_plan(self.project)
        proof = fishbone.fingerprint(self.project, loaded["FB-01"], criteria, {})
        self.write(".atlas-fishbone/FB-01.json", json.dumps(proof))
        self.write(".atlas/wave.json", json.dumps({
            "FB-02": {"state": "ready", "dispatch": "ctx_2", "outcome": "in_progress", "liveness": "live"},
            "REVIEW-1": {"state": "ready", "dispatch": "ctx_r", "round": 1, "candidate": CANDIDATE,
                         "report": "qa/attempts/x/REVIEW-round-1.md", "verdict": "CHANGES_REQUIRED"},
        }))
        self.write(".atlas/run.json", json.dumps({
            "reviewer_gate": {"gate_id": "gate_old", "question": "Reviewer?", "resolution": "accept"},
            "owner_gate": {"gate_id": "gate_1", "question": "Does it\nfeel right?"},
        }))

    @staticmethod
    def job(ident, needs=None):
        return {"id": ident, "title": ident, "owner": "Forge", "needs": needs or {}, "ac": ["AC-01"],
                "outputs": [f"artifacts/{ident}.md"], "check": "Read it"}

    def write(self, name, value):
        path = self.project / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(value, encoding="utf-8")

    def ledger(self, **changes):
        entries = json.loads((self.project / ".atlas/wave.json").read_text(encoding="utf-8"))
        entries["REVIEW-1"].update(changes)
        self.write(".atlas/wave.json", json.dumps(entries))

    def test_mid_review_project_fills_every_field(self):
        summary = atlas_state.build_summary(self.project)
        self.assertEqual(summary, {
            "goal": "Ship the ranking so readers can check it.",
            "wave": ["FB-02"],
            "jobs": [
                {"id": "FB-01", "state": "VERIFIED", "evidence": "verification/evidence/FB-01.md"},
                {"id": "FB-02", "state": "RUNNING", "evidence": None},
                {"id": "FB-03", "state": "BLOCKED", "evidence": None},
            ],
            "review": {"round": 1, "verdict": "CHANGES_REQUIRED", "candidate": CANDIDATE},
            "gates": [{"id": "gate_1", "question": "Does it feel right?"}],
            "next_action": "Wait for the owner to answer gate gate_1.",
        })

    def test_resume_judgment_sets_the_next_action(self):
        result = {"next": "Wait.", "judgment": {"kind": "review_done", "key": "review_done:REVIEW-1:ctx_r",
                                                "detail": "qa/r.md"}}
        self.assertEqual(atlas_state.build_summary(self.project, result)["next_action"],
                         "review_done: qa/r.md (acknowledge with --ack review_done:REVIEW-1:ctx_r)")
        idle = {"next": "Wait.", "judgment": None}
        self.assertIn("gate_1", atlas_state.build_summary(self.project, idle)["next_action"])
        (self.project / ".atlas/run.json").unlink()
        self.assertEqual(atlas_state.build_summary(self.project, idle)["next_action"], "Wait.")

    def test_uncollected_report_verdict_is_labelled_and_bound_to_the_candidate(self):
        self.ledger(verdict=None)
        self.assertIsNone(atlas_state.build_summary(self.project)["review"]["verdict"])
        report = "qa/attempts/x/REVIEW-round-1.md"
        self.write(report, f"- **Candidate:** `{CANDIDATE}`\n- **Verdict:** `APPROVED`\n")
        self.assertEqual(atlas_state.build_summary(self.project)["review"]["verdict"], "APPROVED (not collected)")
        self.write(report, f"- **Candidate:** `{'b' * 40}`\n- **Verdict:** `APPROVED`\n")
        self.assertIsNone(atlas_state.build_summary(self.project)["review"]["verdict"])

    def test_project_before_planning_has_empty_state(self):
        for name in ("FISHBONE.json", ".atlas/wave.json", ".atlas/run.json"):
            (self.project / name).unlink()
        summary = atlas_state.build_summary(self.project)
        self.assertEqual((summary["jobs"], summary["wave"], summary["gates"]), ([], [], []))
        self.assertEqual(summary["review"], {"round": None, "verdict": None, "candidate": None})
        self.assertEqual(summary["next_action"], "Start the board")
        self.assertIn("- none", atlas_state.render_state_md(summary))

    def test_state_md_is_deterministic_and_agrees_with_json(self):
        summary = atlas_state.build_summary(self.project)
        path = atlas_state.write_state_md(self.project, summary)
        self.assertEqual(path, self.project / atlas_state.STATE_FILE)
        text = path.read_text(encoding="utf-8")
        again = json.loads(json.dumps(atlas_state.build_summary(self.project), sort_keys=True))
        self.assertEqual(atlas_state.render_state_md(again), text)
        for value in (summary["goal"], "FB-01 | VERIFIED | verification/evidence/FB-01.md", "FB-02 | RUNNING | none",
                      "Round: 1", "Verdict: CHANGES_REQUIRED", CANDIDATE, "gate_1: Does it feel right?",
                      summary["next_action"]):
            self.assertIn(value, text)


if __name__ == "__main__":
    unittest.main()
