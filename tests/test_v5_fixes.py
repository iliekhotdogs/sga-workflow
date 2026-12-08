"""Regression tests for SGA Workflow v5 correctness fixes (F-1..F-9).

All fixtures are written independently (not generated via bin/atlas helpers).
"""

import hashlib
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fakebin import write_fake_script

KIT_ROOT = Path(__file__).resolve().parent.parent
ATLAS_BIN = str(KIT_ROOT / "bin" / "atlas")


def run_atlas(args, *, env=None):
    merged_env = os.environ.copy()
    if env is not None:
        merged_env.update(env)
    return subprocess.run(
        [sys.executable, ATLAS_BIN] + args,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=merged_env,
    )


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class TestV5GateFixes(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def _make_review(self, proj: Path, round_num: int, verdict: str, package: str, manifest_lines: str) -> Path:
        qa = proj / "qa"
        qa.mkdir(parents=True, exist_ok=True)
        rev = qa / f"REVIEW-round-{round_num}.md"
        rev.write_text(
            f"# Independent QA Review\n\n"
            f"- **Round:** `{round_num} of 4`\n"
            f"- **Package Identity:** `{package}`\n"
            f"- **Verdict:** `{verdict}`\n\n"
            f"## Artifact Manifest\n"
            f"| SHA-256 | Path |\n"
            f"| :--- | :--- |\n"
            f"{manifest_lines}\n",
            encoding="utf-8",
        )
        return rev

    def test_f1_verdict_not_approved_blocks_approval(self):
        """F-1: 'NOT APPROVED' must NOT match 'APPROVED' by substring."""
        proj = self.root / "proj-f1"
        pkg = proj / "FINAL_DELIVERABLE"
        pkg.mkdir(parents=True)
        payload = b"hello world\n"
        (pkg / "app.py").write_bytes(payload)
        digest = sha256_bytes(payload)
        self._make_review(proj, 1, "NOT APPROVED", "FINAL_DELIVERABLE", f"| `{digest}` | `FINAL_DELIVERABLE/app.py` |")

        res = run_atlas(["verify-approval", str(proj), "--json"])
        self.assertEqual(res.returncode, 2, res.stdout + res.stderr)
        data = json.loads(res.stdout)
        self.assertFalse(data["valid"])
        self.assertEqual(data["verdict"], "UNKNOWN")

    def test_f2_git_and_ds_store_hashed_and_symlinks_skipped_and_reported(self):
        """F-2: .git and .DS_Store inside package are hashed (not skipped); symlinks are skipped and reported."""
        proj = self.root / "proj-f2"
        pkg = proj / "FINAL_DELIVERABLE"
        (pkg / ".git").mkdir(parents=True)
        app_bytes = b"print('ok')\n"
        (pkg / "app.py").write_bytes(app_bytes)
        (pkg / ".git" / "config").write_bytes(b"[core]\n")
        (pkg / ".DS_Store").write_bytes(b"mac-meta\n")
        (pkg / "link.py").symlink_to(pkg / "app.py")

        digest_app = sha256_bytes(app_bytes)
        # Review only records app.py — .git/config and .DS_Store must be flagged as ADDED_UNREVIEWED
        self._make_review(proj, 1, "APPROVED", "FINAL_DELIVERABLE", f"| `{digest_app}` | `FINAL_DELIVERABLE/app.py` |")

        res = run_atlas(["verify-approval", str(proj), "--json"])
        self.assertEqual(res.returncode, 2)
        data = json.loads(res.stdout)
        self.assertFalse(data["valid"])
        added_files = {m["file"] for m in data["mismatches"] if m["reason"] == "ADDED_UNREVIEWED"}
        self.assertIn("FINAL_DELIVERABLE/.git/config", added_files)
        self.assertIn("FINAL_DELIVERABLE/.DS_Store", added_files)
        self.assertIn("FINAL_DELIVERABLE/link.py", data.get("skipped_symlinks", []))

    def test_f3_added_file_checked_for_dot_package_excluding_qa(self):
        """F-3: Added-file check runs even when --package is '.', excluding qa/."""
        proj = self.root / "proj-f3"
        proj.mkdir(parents=True)
        main_bytes = b"main = 1\n"
        (proj / "main.py").write_bytes(main_bytes)
        (proj / "sneaky.py").write_bytes(b"evil = True\n")
        digest_main = sha256_bytes(main_bytes)
        self._make_review(proj, 1, "APPROVED", ".", f"| `{digest_main}` | `main.py` |")

        res = run_atlas(["verify-approval", str(proj), "--package", ".", "--json"])
        self.assertEqual(res.returncode, 2)
        data = json.loads(res.stdout)
        self.assertFalse(data["valid"])
        added_files = {m["file"] for m in data["mismatches"] if m["reason"] == "ADDED_UNREVIEWED"}
        self.assertIn("sneaky.py", added_files)
        # qa/REVIEW-round-1.md must NOT be flagged
        self.assertFalse(any(f.startswith("qa/") for f in added_files))

        # Removing sneaky.py makes '.' package valid
        (proj / "sneaky.py").unlink()
        res2 = run_atlas(["verify-approval", str(proj), "--package", ".", "--json"])
        self.assertEqual(res2.returncode, 0, res2.stdout + res2.stderr)
        self.assertTrue(json.loads(res2.stdout)["valid"])

    def test_f4_reconcile_exact_id_no_t1_t10_collision_and_status_exact(self):
        """F-4: Reconcile must not match verified T-1 to task T-10; status --project must be exact."""
        ws = self.root / "ws-f4"
        proj = ws / "projects" / "2026-12-02-alpha"
        (proj / "handoffs").mkdir(parents=True)
        (proj / "artifacts").mkdir(parents=True)
        (proj / "artifacts" / "t1.txt").write_text("done\n", encoding="utf-8")
        (proj / "BRIEF.md").write_text(
            "# Project Record\n- **Project ID:** `2026-12-02-alpha`\n- **Project:** SharedName\n",
            encoding="utf-8",
        )
        # Second project with same human name to test ambiguity
        proj2 = ws / "projects" / "2026-12-02-alpha-two"
        proj2.mkdir(parents=True)
        (proj2 / "BRIEF.md").write_text(
            "# Project Record\n- **Project ID:** `2026-12-02-alpha-two`\n- **Project:** SharedName\n",
            encoding="utf-8",
        )

        # Write verified handoff for T-1 only
        (proj / "handoffs" / "HANDOFF-T-1.md").write_text(
            "# Worker Handoff\n"
            "- **Workstream / Task ID:** `T-1`\n"
            "- **Status:** `COMPLETE`\n\n"
            "## 1. Output Files Produced\n"
            "- `artifacts/t1.txt` — completed output\n\n"
            "## 3. Verification Performed\n"
            "- Ran `test -s artifacts/t1.txt`: PASS\n",
            encoding="utf-8",
        )
        orca_snap = proj / "orca.json"
        orca_snap.write_text(
            json.dumps({
                "tasks": [
                    {"taskId": "task_1", "title": "T-1", "state": "completed"},
                    {"taskId": "task_10", "title": "T-10", "state": "failed"},
                ],
                "workers": [
                    {"taskId": "task_1", "dispatchId": "ctx_1", "state": "completed", "liveness": "exited"},
                    {"taskId": "task_10", "dispatchId": "ctx_10", "state": "failed", "liveness": "exited"},
                ],
            }),
            encoding="utf-8",
        )
        res = run_atlas(["reconcile", str(proj), "--orca-json", str(orca_snap), "--json"])
        self.assertEqual(res.returncode, 0, res.stderr)
        data = json.loads(res.stdout)
        decisions = {t["title"]: t["decision"] for t in data["tasks"]}
        self.assertEqual(decisions["T-1"], "REUSE_VERIFIED_OUTPUT")
        self.assertEqual(decisions["T-10"], "RETRY_ELIGIBLE")

        # status --project with substring 'alpha' must NOT silently match
        st_sub = run_atlas(["status", "--workspace", str(ws), "--project", "alpha"])
        self.assertEqual(st_sub.returncode, 1)
        # status --project with ambiguous name 'SharedName' must exit 2
        st_amb = run_atlas(["status", "--workspace", str(ws), "--project", "SharedName"])
        self.assertEqual(st_amb.returncode, 2)
        # status --project with exact ID succeeds
        st_ok = run_atlas(["status", "--workspace", str(ws), "--project", "2026-12-02-alpha", "--json"])
        self.assertEqual(st_ok.returncode, 0)
        self.assertEqual(json.loads(st_ok.stdout)["id"], "2026-12-02-alpha")

    def test_f5_concurrent_intake_submit_preserves_both_items(self):
        """F-5: 2 concurrent intake submit processes must not lose items or corrupt queue.json."""
        ws = self.root / "ws-f5"
        ws.mkdir()
        env = os.environ.copy()
        env["ATLAS_INTAKE_ENABLED"] = "1"
        p1 = subprocess.Popen(
            [
                sys.executable, ATLAS_BIN, "intake", "submit",
                "--workspace", str(ws), "--project", "demo",
                "--source-id", "SRC-A", "--symptom", "Bug A", "--json",
            ],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env,
        )
        p2 = subprocess.Popen(
            [
                sys.executable, ATLAS_BIN, "intake", "submit",
                "--workspace", str(ws), "--project", "demo",
                "--source-id", "SRC-B", "--symptom", "Bug B", "--json",
            ],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env,
        )
        out1, err1 = p1.communicate(timeout=10)
        out2, err2 = p2.communicate(timeout=10)
        self.assertEqual(p1.returncode, 0, err1)
        self.assertEqual(p2.returncode, 0, err2)

        q = json.loads((ws / ".atlas-intake" / "queue.json").read_text(encoding="utf-8"))
        self.assertEqual(len(q["items"]), 2)
        ids = {item["report_id"] for item in q["items"]}
        self.assertEqual(ids, {"RPT-0001", "RPT-0002"})

    def test_f6_confine_paths_and_directory_in_manifest_exits_2(self):
        """F-6: Escaping project_dir or listing a directory in manifest exits 2 without traceback."""
        proj = self.root / "proj-f6"
        pkg = proj / "FINAL_DELIVERABLE"
        (pkg / "subdir").mkdir(parents=True)
        outside = self.root / "outside.txt"
        outside.write_text("secret\n", encoding="utf-8")
        digest_out = sha256_bytes(b"secret\n")

        # 1. Directory in manifest -> exit 2, IS_DIRECTORY (no IsADirectoryError traceback)
        self._make_review(
            proj, 1, "APPROVED", "FINAL_DELIVERABLE",
            f"| `{digest_out}` | `FINAL_DELIVERABLE/subdir` |",
        )
        res_dir = run_atlas(["verify-approval", str(proj), "--json"])
        self.assertEqual(res_dir.returncode, 2)
        self.assertNotIn("Traceback", res_dir.stderr)
        data_dir = json.loads(res_dir.stdout)
        self.assertTrue(any(m["reason"] == "IS_DIRECTORY" for m in data_dir["mismatches"]))

        # 2. Manifest path escaping project_dir -> exit 2, PATH_OUTSIDE_PROJECT
        self._make_review(
            proj, 2, "APPROVED", "FINAL_DELIVERABLE",
            f"| `{digest_out}` | `../outside.txt` |",
        )
        res_esc = run_atlas(["verify-approval", str(proj), "--json"])
        self.assertEqual(res_esc.returncode, 2)
        data_esc = json.loads(res_esc.stdout)
        self.assertTrue(any(m["reason"] == "PATH_OUTSIDE_PROJECT" for m in data_esc["mismatches"]))

        # 3. --package escaping project_dir -> exit 2, PATH_OUTSIDE_PROJECT
        self._make_review(
            proj, 3, "APPROVED", "../outside.txt",
            f"| `{digest_out}` | `../outside.txt` |",
        )
        res_pkg = run_atlas(["verify-approval", str(proj), "--package", "../outside.txt", "--json"])
        self.assertEqual(res_pkg.returncode, 2)
        self.assertEqual(json.loads(res_pkg.stdout)["code"], "PATH_OUTSIDE_PROJECT")

    def test_f7_mark_dispatched_cleared_when_retry_fails(self):
        """F-7: --mark-dispatched is keyed by dispatch ID and cleared when the retry settles as failed."""
        proj = self.root / "proj-f7"
        proj.mkdir()
        snap1 = proj / "snap1.json"
        snap1.write_text(
            json.dumps({
                "tasks": [{"taskId": "task_x", "title": "FB-01", "state": "failed"}],
                "workers": [{"taskId": "task_x", "dispatchId": "ctx_1", "state": "failed", "liveness": "exited"}],
            }),
            encoding="utf-8",
        )
        # Mark retry dispatched for ctx_1
        r1 = run_atlas(["reconcile", str(proj), "--orca-json", str(snap1), "--mark-dispatched", "task_x", "--retry-of", "ctx_1", "--json"])
        self.assertEqual(r1.returncode, 0)
        d1 = json.loads(r1.stdout)
        self.assertEqual(d1["tasks"][0]["decision"], "ALREADY_SCHEDULED_NO_DUPLICATE")

        # Second reconcile with same ctx_1 still does not duplicate
        r2 = run_atlas(["reconcile", str(proj), "--orca-json", str(snap1), "--json"])
        self.assertEqual(json.loads(r2.stdout)["tasks"][0]["decision"], "ALREADY_SCHEDULED_NO_DUPLICATE")

        # Now the retry attempt ctx_2 ran and also failed -> mark must clear and become RETRY_ELIGIBLE again
        snap2 = proj / "snap2.json"
        snap2.write_text(
            json.dumps({
                "tasks": [{"taskId": "task_x", "title": "FB-01", "state": "failed"}],
                "workers": [
                    {"taskId": "task_x", "dispatchId": "ctx_1", "state": "failed", "liveness": "exited"},
                    {"taskId": "task_x", "dispatchId": "ctx_2", "state": "failed", "liveness": "exited"},
                ],
            }),
            encoding="utf-8",
        )
        r3 = run_atlas(["reconcile", str(proj), "--orca-json", str(snap2), "--json"])
        d3 = json.loads(r3.stdout)
        self.assertEqual(d3["tasks"][0]["decision"], "RETRY_ELIGIBLE")
        self.assertEqual(d3["retry_dispatched_attempts"], {})

    def test_f8_check_ci_requires_candidate_and_uses_paginate_and_branch_protection(self):
        """F-8: check-ci requires --candidate, uses --paginate, and reads required checks from branch protection."""
        ci_file = self.root / "ci.json"
        ci_file.write_text(json.dumps({"candidate": "abc123", "checks": []}), encoding="utf-8")

        # Missing --candidate -> exit 2
        res_no_cand = run_atlas(["check-ci", "--ci-status-file", str(ci_file), "--json"])
        self.assertEqual(res_no_cand.returncode, 2)

        # Fake gh binary to verify --paginate and branch protection required_status_checks
        fake_bin = self.root / "fake_bin"
        gh_log = self.root / "gh_calls.log"
        write_fake_script(
            fake_bin,
            "gh",
            "import json, sys\n"
            f"with open({str(gh_log)!r}, 'a', encoding='utf-8') as f:\n"
            "    f.write(' '.join(sys.argv[1:]) + '\\n')\n"
            "args = sys.argv[1:]\n"
            "if any('check-runs' in a for a in args):\n"
            "    print(json.dumps({'check_runs': [{'name': 'unit-tests', 'status': 'completed', 'conclusion': 'success'}]}))\n"
            "    print(json.dumps({'check_runs': [{'name': 'lint', 'status': 'completed', 'conclusion': 'success'}]}))\n"
            "elif any('required_status_checks' in a for a in args):\n"
            "    print(json.dumps({'contexts': ['unit-tests', 'missing-required-check']}))\n",
        )

        res_gh = run_atlas(
            ["check-ci", "--repo", "o/r", "--commit", "deadbeef", "--candidate", "deadbeef", "--json"],
            env={"PATH": f"{fake_bin}{os.pathsep}{os.environ.get('PATH', '')}"},
        )
        # Should fail because 'missing-required-check' from branch protection is missing!
        self.assertEqual(res_gh.returncode, 2)
        calls = gh_log.read_text(encoding="utf-8")
        self.assertIn("--paginate", calls)
        self.assertIn("required_status_checks", calls)

    def test_f9_missing_orca_or_gh_exits_3(self):
        """F-9: Missing orca or gh binary gives clean error and exit 3."""
        empty_bin = self.root / "empty_bin"
        empty_bin.mkdir()

        res_doc = run_atlas(["doctor"], env={"PATH": str(empty_bin), "ORCA_CLI_COMMAND": "nonexistent-orca-bin"})
        self.assertEqual(res_doc.returncode, 3)
        self.assertNotIn("Traceback", res_doc.stderr)

        res_gh = run_atlas(
            ["check-ci", "--repo", "o/r", "--commit", "abc", "--candidate", "abc"],
            env={"PATH": str(empty_bin)},
        )
        self.assertEqual(res_gh.returncode, 3)
        self.assertNotIn("Traceback", res_gh.stderr)
        self.assertIn("gh", res_gh.stderr)


if __name__ == "__main__":
    unittest.main()
