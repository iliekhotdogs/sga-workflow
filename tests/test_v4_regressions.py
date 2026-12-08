#!/usr/bin/env python3
"""Deterministic regression test suite for SGA Workflow v4.

Covers:
- V4-03: Slice handoff verification (worker finished != output verified)
- V4-05: Approval verifier regressions (added/removed/modified files, newer
         blocking verdict superseding older approval, numeric round 10 > 9,
         package isolation, Vex outside package, round cap, v3 backward compat)
- V4-06: Idempotent reconciliation (no duplicate dispatch, verified reuse)
- V4-07: Durable intake queue (dedup by source_id, distinct wording kept
         separate, cross-source merge, restart persistence, verified closure)
- V4-08: Candidate-bound CI gate (pending, failed, stale candidate, passing)
"""

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

KIT_ROOT = Path(__file__).resolve().parent.parent
ATLAS_BIN = KIT_ROOT / "bin" / "atlas"


def run_atlas(*args) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(ATLAS_BIN), *args],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def write_review(
    qa_dir: Path,
    round_num: int,
    verdict: str,
    digests: dict,
    package: str = "FINAL_DELIVERABLE",
    round_cap: int = 12,
) -> Path:
    qa_dir.mkdir(parents=True, exist_ok=True)
    rows = "\n".join(f"| `{h}` | `{p}` |" for p, h in sorted(digests.items()))
    pkg_line = f"- **Package:** `{package}`\n" if package is not None else ""
    txt = f"""# Independent QA Review (`qa/REVIEW-round-{round_num}.md`)

- **Reviewer:** Gauge
- **Coordinator:** Helm
{pkg_line}- **Round:** {round_num} of {round_cap}
- **Verdict:** {verdict}

## 1. Bound Artifact Digests
| SHA-256 Digest | Artifact Path (relative to project dir) |
| :--- | :--- |
{rows}
"""
    p = qa_dir / f"REVIEW-round-{round_num}.md"
    p.write_text(txt, encoding="utf-8")
    return p


class TestV4ApprovalRegressions(unittest.TestCase):
    """V4-05: Enforceable package-scoped delivery approval."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.proj = Path(self.tmp.name) / "proj"
        self.pkg = self.proj / "FINAL_DELIVERABLE"
        self.qa = self.proj / "qa"
        self.pkg.mkdir(parents=True)
        self.qa.mkdir(parents=True)
        (self.pkg / "app.py").write_text("print('v1')\n", encoding="utf-8")
        (self.pkg / "README.md").write_text("# App\n", encoding="utf-8")
        self.digests = {
            "FINAL_DELIVERABLE/app.py": sha256_bytes((self.pkg / "app.py").read_bytes()),
            "FINAL_DELIVERABLE/README.md": sha256_bytes((self.pkg / "README.md").read_bytes()),
        }

    def tearDown(self):
        self.tmp.cleanup()

    def test_complete_approved_package_passes(self):
        write_review(self.qa, 1, "APPROVED", self.digests)
        res = run_atlas("verify-approval", str(self.proj), "--json")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        data = json.loads(res.stdout)
        self.assertTrue(data["valid"])
        self.assertEqual(data["checked_files"], 2)

    def test_added_unreviewed_file_fails(self):
        """v3 Bug 1 regression: unreviewed file added to FINAL_DELIVERABLE/ must fail."""
        write_review(self.qa, 1, "APPROVED", self.digests)
        (self.pkg / "sneaky_extra.py").write_text("print('unreviewed')\n", encoding="utf-8")
        res = run_atlas("verify-approval", str(self.proj), "--json")
        self.assertEqual(res.returncode, 2)
        data = json.loads(res.stdout)
        self.assertFalse(data["valid"])
        reasons = {(m["file"], m["reason"]) for m in data["mismatches"]}
        self.assertIn(("FINAL_DELIVERABLE/sneaky_extra.py", "ADDED_UNREVIEWED"), reasons)

    def test_removed_file_fails(self):
        write_review(self.qa, 1, "APPROVED", self.digests)
        (self.pkg / "README.md").unlink()
        res = run_atlas("verify-approval", str(self.proj), "--json")
        self.assertEqual(res.returncode, 2)
        data = json.loads(res.stdout)
        self.assertFalse(data["valid"])
        reasons = {(m["file"], m["reason"]) for m in data["mismatches"]}
        self.assertIn(("FINAL_DELIVERABLE/README.md", "MISSING"), reasons)

    def test_modified_file_fails(self):
        write_review(self.qa, 1, "APPROVED", self.digests)
        (self.pkg / "app.py").write_text("print('v2')\n", encoding="utf-8")
        res = run_atlas("verify-approval", str(self.proj), "--json")
        self.assertEqual(res.returncode, 2)
        data = json.loads(res.stdout)
        self.assertFalse(data["valid"])
        reasons = {(m["file"], m["reason"]) for m in data["mismatches"]}
        self.assertIn(("FINAL_DELIVERABLE/app.py", "MODIFIED"), reasons)

    def test_newer_blocking_verdict_supersedes_older_approval(self):
        """v3 Bug 2 regression: round 2 CHANGES_REQUIRED must supersede round 1 APPROVED."""
        write_review(self.qa, 1, "APPROVED", self.digests)
        write_review(self.qa, 2, "CHANGES_REQUIRED", self.digests)
        res = run_atlas("verify-approval", str(self.proj), "--json")
        self.assertEqual(res.returncode, 2)
        data = json.loads(res.stdout)
        self.assertFalse(data["valid"])
        self.assertEqual(data["code"], "SUPERSEDED_OR_NOT_APPROVED")
        self.assertEqual(data["round"], 2)

    def test_numeric_round_10_sorts_after_round_9(self):
        """Round 10 must sort numerically after round 9 (not lexicographically before round 2)."""
        write_review(self.qa, 9, "APPROVED", self.digests)
        write_review(self.qa, 10, "CHANGES_REQUIRED", self.digests)
        res = run_atlas("verify-approval", str(self.proj), "--json")
        self.assertEqual(res.returncode, 2)
        data = json.loads(res.stdout)
        self.assertEqual(data["round"], 10)
        self.assertEqual(data["verdict"], "CHANGES_REQUIRED")

        # Now approve in round 11 -> must pass
        write_review(self.qa, 11, "APPROVED", self.digests)
        res2 = run_atlas("verify-approval", str(self.proj), "--json")
        self.assertEqual(res2.returncode, 0, res2.stdout)
        data2 = json.loads(res2.stdout)
        self.assertTrue(data2["valid"])
        self.assertEqual(data2["round"], 11)

    def test_separate_package_report_does_not_supersede(self):
        write_review(self.qa, 1, "APPROVED", self.digests, package="FINAL_DELIVERABLE")
        other_dir = self.proj / "OTHER_PKG"
        other_dir.mkdir()
        (other_dir / "note.txt").write_text("hi\n", encoding="utf-8")
        other_digests = {"OTHER_PKG/note.txt": sha256_bytes(b"hi\n")}
        write_review(self.qa, 2, "CHANGES_REQUIRED", other_digests, package="OTHER_PKG")

        res = run_atlas("verify-approval", str(self.proj), "--package", "FINAL_DELIVERABLE", "--json")
        self.assertEqual(res.returncode, 0, res.stdout)
        data = json.loads(res.stdout)
        self.assertTrue(data["valid"])
        self.assertEqual(data["round"], 1)

    def test_vex_supplement_outside_package_does_not_invalidate(self):
        write_review(self.qa, 1, "APPROVED", self.digests)
        (self.qa / "REDTEAM-vex.md").write_text("# Vex Red-Team Notes\nPASS_WITH_NOTES\n", encoding="utf-8")
        res = run_atlas("verify-approval", str(self.proj), "--json")
        self.assertEqual(res.returncode, 0, res.stdout)

    def test_round_cap_exceeded_prevents_approval(self):
        write_review(self.qa, 5, "APPROVED", self.digests, round_cap=4)
        res = run_atlas("verify-approval", str(self.proj), "--json")
        self.assertEqual(res.returncode, 2)
        data = json.loads(res.stdout)
        self.assertEqual(data["code"], "ROUND_CAP_EXCEEDED")

    def test_historical_v3_acceptance_report_remains_readable(self):
        v3_proj = KIT_ROOT / "release-evidence" / "v3-live-acceptance" / "projects" / "2026-12-02-idea-scorer"
        if v3_proj.is_dir():
            res = run_atlas("verify-approval", str(v3_proj), "--json")
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            data = json.loads(res.stdout)
            self.assertTrue(data["valid"])


class TestV4HandoffVerification(unittest.TestCase):
    """V4-03: Distinguish worker finished from output verified."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.proj = Path(self.tmp.name) / "proj"
        (self.proj / "artifacts").mkdir(parents=True)
        (self.proj / "handoffs").mkdir(parents=True)

    def tearDown(self):
        self.tmp.cleanup()

    def test_complete_verified_handoff_passes(self):
        (self.proj / "artifacts" / "out.py").write_text("x = 1\n", encoding="utf-8")
        hf = self.proj / "handoffs" / "HANDOFF-01-forge.md"
        hf.write_text(
            "# Handoff\n- **Workstream / Task ID:** `T-1`\n- **Status:** `COMPLETE`\n\n"
            "## 1. Output Files Produced\n- `artifacts/out.py` — impl\n\n"
            "## 3. Verification Performed\n- `python3 -m py_compile artifacts/out.py` -> PASS\n",
            encoding="utf-8",
        )
        res = run_atlas("verify-handoff", str(self.proj), "handoffs/HANDOFF-01-forge.md", "--json")
        self.assertEqual(res.returncode, 0, res.stdout)
        self.assertTrue(json.loads(res.stdout)["verified"])

    def test_incomplete_handoff_blocks_integration(self):
        """Worker exited 0, wrote handoff, but missing output file & TBD verification -> INCOMPLETE."""
        hf = self.proj / "handoffs" / "HANDOFF-02-forge.md"
        hf.write_text(
            "# Handoff\n- **Workstream / Task ID:** `T-2`\n- **Status:** `COMPLETE`\n\n"
            "## 1. Output Files Produced\n- `artifacts/missing.py` — not created\n\n"
            "## 3. Verification Performed\n- TBD\n",
            encoding="utf-8",
        )
        res = run_atlas("verify-handoff", str(self.proj), "handoffs/HANDOFF-02-forge.md", "--json")
        self.assertEqual(res.returncode, 2)
        data = json.loads(res.stdout)
        self.assertFalse(data["verified"])
        self.assertGreaterEqual(len(data["issues"]), 2)


class TestV4IdempotentReconciliation(unittest.TestCase):
    """V4-06: Interrupted work, verified reuse, and idempotent second reconciliation."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.proj = Path(self.tmp.name) / "proj"
        (self.proj / "artifacts").mkdir(parents=True)
        (self.proj / "handoffs").mkdir(parents=True)
        (self.proj / "BRIEF.md").write_text(
            "# Project Record\n- **Project ID:** `2026-12-02-demo`\n- **Orca Run ID:** `run_demo`\n",
            encoding="utf-8",
        )
        # Task A finished & verified
        (self.proj / "artifacts" / "a.txt").write_text("done A\n", encoding="utf-8")
        (self.proj / "handoffs" / "HANDOFF-01-a.md").write_text(
            "- **Workstream / Task ID:** `task_A`\n- **Status:** `COMPLETE`\n"
            "## 1. Output Files Produced\n- `artifacts/a.txt` — ok\n"
            "## 3. Verification Performed\n- Checked: PASS\n",
            encoding="utf-8",
        )
        # Orca snapshot: task_A completed, task_B stopped
        self.snap = self.proj / "orca_snap.json"
        self.snap.write_text(
            json.dumps({
                "tasks": [
                    {"taskId": "task_A", "title": "Slice A", "state": "completed"},
                    {"taskId": "task_B", "title": "Slice B", "state": "stopped"},
                ],
                "workers": [
                    {"taskId": "task_A", "dispatchId": "ctx_A", "state": "completed", "liveness": "exited"},
                    {"taskId": "task_B", "dispatchId": "ctx_B", "state": "stopped", "liveness": "exited"},
                ],
            }),
            encoding="utf-8",
        )

    def tearDown(self):
        self.tmp.cleanup()

    def test_reconcile_reuses_verified_and_prevents_duplicate_dispatch(self):
        # First reconcile: A reused, B retry-eligible
        r1 = run_atlas("reconcile", str(self.proj), "--orca-json", str(self.snap), "--json")
        self.assertEqual(r1.returncode, 0, r1.stderr)
        d1 = json.loads(r1.stdout)
        by_id = {t["task_id"]: t["decision"] for t in d1["tasks"]}
        self.assertEqual(by_id["task_A"], "REUSE_VERIFIED_OUTPUT")
        self.assertEqual(by_id["task_B"], "RETRY_ELIGIBLE")
        self.assertEqual(len(d1["actions_needed"]), 1)

        # Record retry dispatch for task_B, then run reconciliation a second time -> zero duplicate actions
        r2 = run_atlas(
            "reconcile", str(self.proj), "--orca-json", str(self.snap),
            "--mark-dispatched", "task_B", "--json",
        )
        self.assertEqual(r2.returncode, 0, r2.stderr)
        d2 = json.loads(r2.stdout)
        by_id2 = {t["task_id"]: t["decision"] for t in d2["tasks"]}
        self.assertEqual(by_id2["task_A"], "REUSE_VERIFIED_OUTPUT")
        self.assertEqual(by_id2["task_B"], "ALREADY_SCHEDULED_NO_DUPLICATE")
        self.assertEqual(len(d2["actions_needed"]), 0)


class TestV4DurableIntake(unittest.TestCase):
    """V4-07: Grok Bot-style durable intake queue."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.ws = Path(self.tmp.name)
        self._prev_intake = os.environ.get("ATLAS_INTAKE_ENABLED")
        os.environ["ATLAS_INTAKE_ENABLED"] = "1"

    def tearDown(self):
        if self._prev_intake is None:
            os.environ.pop("ATLAS_INTAKE_ENABLED", None)
        else:
            os.environ["ATLAS_INTAKE_ENABLED"] = self._prev_intake
        self.tmp.cleanup()

    def test_dedup_separate_defects_restart_and_verified_closure(self):
        # 1. Submit same report twice with same source_id -> 1 canonical item with 2 submissions
        r1 = run_atlas(
            "intake", "submit", "--workspace", str(self.ws), "--project", "demo",
            "--source", "slack", "--source-ref", "slack://msg/1", "--source-id", "SRC-42",
            "--symptom", "Score tie-breaker sorts alphabetically reversed",
            "--evidence", "logs/e1.txt", "--json",
        )
        self.assertEqual(r1.returncode, 0)
        d1 = json.loads(r1.stdout)
        self.assertEqual(d1["action"], "created")
        rpt_id = d1["item"]["report_id"]

        r2 = run_atlas(
            "intake", "submit", "--workspace", str(self.ws), "--project", "demo",
            "--source", "slack", "--source-ref", "slack://msg/1-repost", "--source-id", "SRC-42",
            "--symptom", "Score tie-breaker sorts alphabetically reversed",
            "--evidence", "logs/e2.txt", "--json",
        )
        self.assertEqual(r2.returncode, 0)
        d2 = json.loads(r2.stdout)
        self.assertEqual(d2["action"], "deduplicated")
        self.assertEqual(d2["item"]["report_id"], rpt_id)
        self.assertEqual(len(d2["item"]["sources"]), 2)
        self.assertEqual(len(d2["item"]["evidence_links"]), 2)

        # 2. Distinct defect with similar wording stays separate
        r3 = run_atlas(
            "intake", "submit", "--workspace", str(self.ws), "--project", "demo",
            "--source", "user-cli", "--source-ref", "cli://2", "--source-id", "SRC-99",
            "--symptom", "Score tie-breaker crashes on null weight", "--json",
        )
        self.assertEqual(r3.returncode, 0)
        d3 = json.loads(r3.stdout)
        self.assertEqual(d3["action"], "created")
        self.assertNotEqual(d3["item"]["report_id"], rpt_id)

        # 3. Triage and link task ID, then verify persistence ("restart" = fresh subprocess list)
        rt = run_atlas(
            "intake", "triage", rpt_id, "--workspace", str(self.ws),
            "--status", "ready", "--route", "small", "--owner", "Atlas", "--task-id", "T-INTAKE-1", "--json",
        )
        self.assertEqual(rt.returncode, 0)

        rl = run_atlas("intake", "list", "--workspace", str(self.ws), "--json")
        items = json.loads(rl.stdout)["items"]
        self.assertEqual(len(items), 2)
        canon = next(i for i in items if i["report_id"] == rpt_id)
        self.assertEqual(canon["linked_task_id"], "T-INTAKE-1")
        self.assertEqual(len(canon["sources"]), 2)

        # 4. Closing with missing evidence file is refused
        rc_fail = run_atlas(
            "intake", "close", rpt_id, "--workspace", str(self.ws),
            "--evidence", "does_not_exist.txt", "--checks", "pytest PASS",
        )
        self.assertEqual(rc_fail.returncode, 2)

        # 5. Closing with real verified evidence succeeds
        ev = self.ws / "verified_check.txt"
        ev.write_text("pytest: 3 passed\n", encoding="utf-8")
        rc_ok = run_atlas(
            "intake", "close", rpt_id, "--workspace", str(self.ws),
            "--evidence", str(ev), "--checks", "pytest: 3 passed", "--json",
        )
        self.assertEqual(rc_ok.returncode, 0)
        closed_item = json.loads(rc_ok.stdout)["item"]
        self.assertEqual(closed_item["state"], "closed")
        self.assertTrue(closed_item["resolution"]["verified"])


class TestV4CIGate(unittest.TestCase):
    """V4-08: Candidate-bound CI gate."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.ws = Path(self.tmp.name)
        self._prev_intake = os.environ.get("ATLAS_INTAKE_ENABLED")
        os.environ["ATLAS_INTAKE_ENABLED"] = "1"

    def tearDown(self):
        if self._prev_intake is None:
            os.environ.pop("ATLAS_INTAKE_ENABLED", None)
        else:
            os.environ["ATLAS_INTAKE_ENABLED"] = self._prev_intake
        self.tmp.cleanup()

    def _write_ci(self, candidate: str, checks: list) -> Path:
        p = self.ws / "ci.json"
        p.write_text(json.dumps({"candidate": candidate, "checks": checks}), encoding="utf-8")
        return p

    def test_pending_check_blocks_ready_to_merge(self):
        ci = self._write_ci("abc123", [{"name": "tests", "status": "in_progress", "conclusion": "", "required": True}])
        res = run_atlas("check-ci", "--ci-status-file", str(ci), "--candidate", "abc123", "--json")
        self.assertEqual(res.returncode, 2)
        data = json.loads(res.stdout)
        self.assertEqual(data["status"], "CI_PENDING")
        self.assertFalse(data["ready_to_merge"])

    def test_failed_check_blocks_ready_to_merge(self):
        ci = self._write_ci("abc123", [{"name": "tests", "status": "completed", "conclusion": "failure", "required": True}])
        res = run_atlas("check-ci", "--ci-status-file", str(ci), "--candidate", "abc123", "--json")
        self.assertEqual(res.returncode, 2)
        data = json.loads(res.stdout)
        self.assertEqual(data["status"], "CI_FAILED")
        self.assertFalse(data["ready_to_merge"])

    def test_passing_checks_on_older_candidate_do_not_satisfy_current(self):
        ci = self._write_ci("old_sha_111", [{"name": "tests", "status": "completed", "conclusion": "success", "required": True}])
        res = run_atlas("check-ci", "--ci-status-file", str(ci), "--candidate", "new_sha_222", "--json")
        self.assertEqual(res.returncode, 2)
        data = json.loads(res.stdout)
        self.assertEqual(data["status"], "STALE_CI_CANDIDATE")
        self.assertFalse(data["ready_to_merge"])

    def test_passing_checks_on_current_candidate_succeeds_without_auto_merge(self):
        ci = self._write_ci("cur_sha_999", [{"name": "tests", "status": "completed", "conclusion": "success", "required": True}])
        res = run_atlas("check-ci", "--ci-status-file", str(ci), "--candidate", "cur_sha_999", "--json")
        self.assertEqual(res.returncode, 0)
        data = json.loads(res.stdout)
        self.assertEqual(data["status"], "CI_PASSED")
        self.assertTrue(data["ready_to_merge"])
        self.assertFalse(data["merge_authorized"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
