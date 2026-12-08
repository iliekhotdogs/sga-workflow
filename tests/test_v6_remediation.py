"""Tests for v6 remediation PRD: restart recovery (RG-2..RG-7), D-1..D-4, approval binding, CI rulesets, and Windows helpers."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fakebin import write_fake_script
from test_pr3_review import pin_roles

KIT_ROOT = Path(__file__).resolve().parent.parent
ATLAS = [sys.executable, str(KIT_ROOT / "bin" / "atlas")]
LIVE_ATLAS = ATLAS


FAKE_ORCA_REMEDIATION = r"""
import json, os, sys
from pathlib import Path
from uuid import uuid4

args = sys.argv[1:]
subcmd = args[0]
verb = args[1] if len(args) > 1 else ""
log_dir = Path(os.environ["FAKE_ORCA_LOG"])
log_dir.mkdir(parents=True, exist_ok=True)

def record_call(call_args):
    (log_dir / f"{uuid4().hex}.json").write_text(json.dumps(call_args), encoding="utf-8")

def flag(name):
    return args[args.index(name) + 1] if name in args else None

def respond(**result):
    print(json.dumps({"ok": True, "result": result}))

if subcmd == "terminal" and verb == "list":
    respond(terminals=[], totalCount=0, truncated=False)
    sys.exit(0)

if subcmd == "worktree" and verb == "rm":
    record_call(args)
    respond(removed=flag("--worktree"))
    sys.exit(0)

if subcmd == "--version":
    print("orca 1.5.0")
    sys.exit(0)

if subcmd == "status":
    respond(runtime={"state": "running", "reachable": True, "appVersion": "1.5.0"})
    sys.exit(0)

run = os.environ.get("FAKE_BOUND_RUN", "run_live") or None
if verb == "run-current":
    respond(run={"id": run} if run else None)
    sys.exit(0)
if verb == "run-create":
    respond(run={"id": "run_created"})
    sys.exit(0)
if verb == "worker-start":
    title = flag("--task-title")
    job = title.split()[0] if title else flag("--task").removeprefix("task_").upper()
    record_call(args)
    wt_map = json.loads(os.environ.get("FAKE_WORKTREES", "{}"))
    extra = {}
    if job in wt_map:
        extra["worktreePath"] = wt_map[job]["path"]
        extra["worktreeId"] = "repo::" + wt_map[job]["path"]
        extra["branch"] = wt_map[job]["branch"]
    respond(
        state="ready",
        dispatchId="ctx_" + job.lower(),
        taskId="task_" + job.lower(),
        run={"id": flag("--run")},
        **extra,
    )
    sys.exit(0)

launches = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(log_dir.glob("*.json"))]
def find_flag(call, name):
    return call[call.index(name) + 1] if name in call else None

tasks = {}
for call in launches:
    if call[0] != "orchestration" or call[1] != "worker-start":
        continue
    title = find_flag(call, "--task-title")
    if title:
        job = title.split()[0].lower()
        tasks["task_" + job] = {
            "task_title": title,
            "dispatch_id": "ctx_" + job,
            "id": "task_" + job,
            "run_id": find_flag(call, "--run"),
            "spec": Path(find_flag(call, "--spec-file")).read_text(encoding="utf-8"),
        }

status_map = json.loads(os.environ.get("FAKE_JOB_STATUS", "{}"))
liveness_map = json.loads(os.environ.get("FAKE_JOB_LIVENESS", "{}"))

if verb == "request-show":
    respond(requestId=flag("--request"), state="absent")
elif verb == "task-list":
    rows = [row for row in tasks.values() if row["run_id"] == flag("--run")]
    respond(runId=flag("--run"), tasks=rows)
elif verb == "worker-list":
    run_id = flag("--run")
    rows = [dict(dispatchId=row["dispatch_id"], taskId=row["id"], runId=run_id)
            for row in tasks.values() if row["run_id"] == run_id]
    respond(scope={"run": run_id}, workers=rows, page={})
elif verb == "inbox":
    review = tasks["task_review-1"]
    report = next(line for line in review["spec"].splitlines() if "Write only " in line)
    report = report.split("Write only ", 1)[1].split(", starting", 1)[0]
    import time  # real Orca stamps every message
    respond(messages=[dict(id="msg-review", type="worker_done", run_id=review["run_id"],
                           created_at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                           from_handle="reviewer", payload=json.dumps(dict(
                               dispatchId=review["dispatch_id"], taskId=review["id"], outcome="succeeded",
                               reportPath=os.environ.get("FAKE_REPORT_PATH", report))))])
elif verb == "worker-show":
    disp = flag("--dispatch")
    row = next((r for r in tasks.values() if r["dispatch_id"] == disp), None)
    if row is None:
        print(json.dumps({"ok": False, "error": {"code": "dispatch_not_found"}}))
        sys.exit(1)
    job_key = row["task_title"].split()[0]
    state = status_map.get(job_key, "dispatched")
    default_live = "live" if state == "dispatched" else "exited"
    live = liveness_map.get(job_key, default_live)
    outcome = {"completed": "succeeded", "failed": "failed"}.get(state, "in_progress")
    wt_map = json.loads(os.environ.get("FAKE_WORKTREES", "{}"))
    extra = {"worktreeId": "repo::" + wt_map[job_key]["path"]} if job_key in wt_map else {}
    respond(
        **extra,
        dispatch={"id": row["dispatch_id"], "taskId": row["id"], "runId": row["run_id"], "status": state, "assigneeHandle": "reviewer"},
        projection={"outcome": outcome, "liveness": {"verdict": live},
                    "provider": {"model": os.environ.get("FAKE_REVIEW_MODEL")} if job_key.startswith("REVIEW-") else {}},
    )
else:
    sys.exit(f"Unexpected Orca command {args}")
"""


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True, text=True, encoding="utf-8", errors="replace", check=True,
    ).stdout.strip()


def _fill_handoff(job: str, outputs: list) -> str:
    text = (KIT_ROOT / "templates" / "HANDOFF.md").read_text(encoding="utf-8")
    text = text.replace("`<FB-ID>`", f"`{job}`", 1).replace("`COMPLETE` | `BLOCKED`", "`COMPLETE`")
    text = text.replace("- `<artifacts/file>` — <one line>", "\n".join(f"- `{o}` — done" for o in outputs))
    text = text.replace("<PASS + the decisive line of output>", "PASS — ok")
    return text


def _write_job_artifacts(project: Path, job: str, outputs: list) -> None:
    for o in outputs:
        p = project / o
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(f"output for {job}\n", encoding="utf-8")
    (project / "handoffs").mkdir(exist_ok=True)
    (project / "handoffs" / f"HANDOFF-{job}.md").write_text(_fill_handoff(job, outputs), encoding="utf-8")
    ev = project / "verification" / "evidence" / f"{job}.md"
    ev.parent.mkdir(parents=True, exist_ok=True)
    jobs = json.loads((project / "FISHBONE.json").read_text())["jobs"]
    check = next(row["check"] for row in jobs if row["id"] == job)
    ev.write_text(f"Check: {check}\nObserved: 1 passed\nResult: PASS\n", encoding="utf-8")


class TestV6Remediation(unittest.TestCase):
    def setUp(self):
        pin_roles(self, sys.modules[__name__])
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.repo = self.root / "repo"
        self.repo.mkdir()
        _git(self.repo, "init", "-q")
        _git(self.repo, "config", "user.name", "tester")
        _git(self.repo, "config", "user.email", "tester@example.com")
        self.project = self.repo / "projects" / "2026-12-05-remed"
        (self.project / "orders").mkdir(parents=True)
        (self.project / "BRIEF.md").write_text(
            "# Brief\n\n- **Active Route:** `Focused`\n- **Risk:** `high`\n\n## 3. Definition of Done\n- [ ] `AC-01:` build\n",
            encoding="utf-8",
        )
        self.log = self.root / "orca.log"
        self.fake_orca = write_fake_script(self.root / "fakebin", "orca", FAKE_ORCA_REMEDIATION)
        self.env = {**os.environ, "ORCA_CLI_COMMAND": str(self.fake_orca), "FAKE_ORCA_LOG": str(self.log)}

    def tearDown(self):
        self.tmp.cleanup()

    def atlas(self, *args, env=None):
        return subprocess.run(
            ATLAS + list(args), capture_output=True, text=True,
            encoding="utf-8", errors="replace", env=env or self.env,
        )

    def _setup_board(self, board, extra_ac=False):
        if extra_ac:
            (self.project / "BRIEF.md").write_text(
                "# Brief\n\n- **Active Route:** `Focused`\n- **Risk:** `high`\n\n## 3. Definition of Done\n- [ ] `AC-01:` build\n- [ ] `AC-02:` gate\n",
                encoding="utf-8",
            )
        (self.project / "FISHBONE.json").write_text(json.dumps(board), encoding="utf-8")
        for job in board["jobs"]:
            (self.project / "orders" / f"{job['id']}.md").write_text(f"order {job['id']}\n", encoding="utf-8")
        _git(self.repo, "add", "-A")
        _git(self.repo, "commit", "-qm", "plan")

    def test_d1_stock_fishbone_template_passes_lint(self):
        """D-1: templates/FISHBONE.json paired with templates/BRIEF.md passes atlas fishbone lint."""
        proj = self.root / "tmpl-proj"
        proj.mkdir()
        (proj / "BRIEF.md").write_text((KIT_ROOT / "templates" / "BRIEF.md").read_text(encoding="utf-8"), encoding="utf-8")
        (proj / "FISHBONE.json").write_text((KIT_ROOT / "templates" / "FISHBONE.json").read_text(encoding="utf-8"), encoding="utf-8")
        res = self.atlas("fishbone", "lint", str(proj), "--json")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertTrue(json.loads(res.stdout)["valid"])

    def test_d4_installer_symlinks_and_doctor_parity(self):
        """D-4: install.py installs skill assets and atlas doctor detects parity OK vs DRIFT."""
        # Doctor compares its own kit with the install made from this checkout, so run the live CLI.
        live = mock.patch.object(sys.modules[__name__], "ATLAS", LIVE_ATLAS)
        live.start()
        self.addCleanup(live.stop)
        skill_dir = self.root / "skill"
        bin_dir = self.root / "bin"
        inst = subprocess.run(
            [sys.executable, str(KIT_ROOT / "install.py"), "--force",
             "--skill-dir", str(skill_dir), "--bin-dir", str(bin_dir), "--skip-doctor"],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
        )
        self.assertEqual(inst.returncode, 0, inst.stdout + inst.stderr)
        env = {**self.env, "ATLAS_SKILL_DIR": str(skill_dir)}
        doc_ok = self.atlas("doctor", env=env)
        self.assertEqual(doc_ok.returncode, 0, doc_ok.stdout + doc_ok.stderr)
        self.assertIn("PARITY: OK", doc_ok.stdout)

        # Simulate diverged copy -> doctor reports PARITY: DRIFT and returns 1
        rules_dst = skill_dir / "RULES.md"
        if rules_dst.is_symlink():
            rules_dst.unlink()
        rules_dst.write_text("# drifted rules\n", encoding="utf-8")
        doc_drift = self.atlas("doctor", env=env)
        self.assertEqual(doc_drift.returncode, 1)
        self.assertIn("PARITY: DRIFT", doc_drift.stdout)

    def test_preview_and_authorization(self):
        jobs = [
            {"id": "FB-01", "title": "Local", "owner": "Forge", "needs": {}, "ac": ["AC-01"],
             "outputs": ["artifacts/local.md"], "check": "pytest -q"},
            {"id": "FB-02", "title": "Release", "owner": "Forge", "needs": {}, "ac": ["AC-01"],
             "outputs": ["artifacts/release.md"], "check": "pytest -q", "requires": ["owner_authorization"]},
        ]
        self._setup_board({"outcome": "Local", "outcome_check": "pytest -q", "jobs": jobs})
        started = self.atlas("wave", str(self.project), "--json")
        self.assertEqual([s["job"] for s in json.loads(started.stdout)["starts"]], ["FB-01"])
        _write_job_artifacts(self.project, "FB-01", ["artifacts/local.md"])
        self.env["FAKE_JOB_STATUS"] = json.dumps({"FB-01": "completed"})
        ledger = self.project / ".atlas/wave.json"
        before = ledger.read_bytes()
        preview = self.atlas("resume", str(self.project), "--dry-run", "--json")
        self.assertEqual(preview.returncode, 0, preview.stdout + preview.stderr)
        self.assertEqual(ledger.read_bytes(), before)
        self.assertFalse((self.project / ".atlas-fishbone").exists())

    def test_rg2_crash_after_merge_before_receipt_save_replays_without_duplicate_merge(self):
        """RG-2: Crash after git merge but before receipts are saved -> integrate replays with 0 duplicate merges."""
        board = {
            "outcome": "Two parallel features merged.",
            "outcome_check": "pytest -q",
            "jobs": [
                {"id": "FB-01", "title": "Build module alpha", "owner": "Forge", "needs": {}, "ac": ["AC-01"],
                 "outputs": ["artifacts/FB-01.md"], "check": "pytest -q"},
                {"id": "FB-02", "title": "Build module beta", "owner": "Forge", "needs": {}, "ac": ["AC-02"],
                 "outputs": ["artifacts/FB-02.md"], "check": "pytest -q"},
            ],
        }
        self._setup_board(board, extra_ac=True)
        # Create a real worker branch descending from base_sha with FB-01's deliverables committed.
        base_sha = _git(self.repo, "rev-parse", "HEAD")
        wt1 = self.root / "wt-fb-01"
        _git(self.repo, "worktree", "add", "-qb", "fb-01", str(wt1), base_sha)
        _write_job_artifacts(wt1 / "projects" / self.project.name, "FB-01", ["artifacts/FB-01.md"])
        _git(wt1, "add", "-A")
        _git(wt1, "commit", "-qm", "fb-01 work")
        worker_sha = _git(wt1, "rev-parse", "HEAD")

        self.env["FAKE_WORKTREES"] = json.dumps({"FB-01": {"path": str(wt1.resolve()), "branch": "fb-01"}})
        w = self.atlas("wave", str(self.project), "--json")
        self.assertEqual(w.returncode, 0, w.stdout + w.stderr)

        self.env["FAKE_JOB_STATUS"] = json.dumps({"FB-01": "completed"})
        before = _git(self.repo, "rev-parse", "HEAD")
        index_before = _git(self.repo, "ls-files", "--stage")
        rejected = self.atlas("integrate", str(self.project), "FB-01", "--ref", base_sha)
        self.assertNotEqual(rejected.returncode, 0)
        self.assertEqual(_git(self.repo, "rev-parse", "HEAD"), before)
        self.assertEqual(_git(self.repo, "ls-files", "--stage"), index_before)

        # Simulate crash: git merge already happened locally, but neither integration receipt nor Fishbone close was saved.
        _git(self.repo, "merge", "--no-ff", "--no-edit", worker_sha)
        commits_before = _git(self.repo, "rev-list", "--count", "HEAD")

        self.env["FAKE_JOB_STATUS"] = json.dumps({"FB-01": "completed"})
        self.env["FAKE_JOB_LIVENESS"] = json.dumps({"FB-01": "live"})
        res = self.atlas("integrate", str(self.project), "FB-01", "--json")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        data = json.loads(res.stdout)
        self.assertFalse(data["merged"])
        self.assertTrue(data["closed"])
        self.assertEqual(_git(self.repo, "rev-list", "--count", "HEAD"), commits_before)

        # RG-5: Completed worker still live -> cleanup refuses until liveness == exited
        cln_live = self.atlas("cleanup", str(self.project), "--json")
        self.assertEqual(cln_live.returncode, 1)
        self.assertIn("not exited", json.loads(cln_live.stdout)["blockers"][0][1])

        self.env["FAKE_JOB_LIVENESS"] = json.dumps({"FB-01": "exited"})
        _git(wt1, "commit", "--allow-empty", "-qm", "different branch tip")
        rejected = self.atlas("cleanup", str(self.project), "--json")
        self.assertEqual(rejected.returncode, 1, rejected.stdout)
        self.assertEqual(len(list(self.log.glob("*.json"))), 2)
        _git(wt1, "reset", "--hard", worker_sha)
        cln_exit = self.atlas("cleanup", str(self.project), "--json")
        self.assertEqual(cln_exit.returncode, 0, cln_exit.stdout + cln_exit.stderr)
        self.assertEqual(len(json.loads(cln_exit.stdout)["removed"]), 1)

    def test_rg3_rg4_missed_wake_sweep_and_release_gate_isolation(self):
        """RG-3 & RG-4: One resume integrates two finished jobs, starts dependent job once, while waiting_on stays blocked."""
        board = {
            "outcome": "Local work advances while release gate waits.",
            "outcome_check": "pytest -q",
            "jobs": [
                {"id": "FB-01", "title": "Research sources", "owner": "Scout", "needs": {}, "ac": ["AC-01"],
                 "outputs": ["artifacts/s1.md"], "check": "Check links"},
                {"id": "FB-02", "title": "Draft summary", "owner": "Quill", "needs": {}, "ac": ["AC-01"],
                 "outputs": ["artifacts/s2.md"], "check": "Read summary"},
                {"id": "FB-03", "title": "Assemble local package", "owner": "Forge",
                 "needs": {"FB-01": "sources", "FB-02": "summary"}, "ac": ["AC-01"],
                 "outputs": ["artifacts/pkg.md"], "check": "pytest -q"},
                {"id": "FB-04", "title": "Publish release", "owner": "Forge", "needs": {},
                 "waiting_on": "Owner release gate", "ac": ["AC-02"],
                 "outputs": ["artifacts/rel.md"], "check": "Check tag"},
            ],
        }
        self._setup_board(board, extra_ac=True)
        self.assertEqual(self.atlas("wave", str(self.project)).returncode, 0)

        # Both FB-01 and FB-02 finish; Atlas missed FB-01's wake and runs one `atlas resume`.
        _write_job_artifacts(self.project, "FB-01", ["artifacts/s1.md"])
        _write_job_artifacts(self.project, "FB-02", ["artifacts/s2.md"])
        self.env["FAKE_JOB_STATUS"] = json.dumps({"FB-01": "completed", "FB-02": "completed"})

        res1 = self.atlas("resume", str(self.project), "--json")
        self.assertEqual(res1.returncode, 0, res1.stdout + res1.stderr)
        d1 = json.loads(res1.stdout)
        self.assertEqual({i["job"] for i in d1["integrated"]}, {"FB-01", "FB-02"})
        self.assertEqual([r["job"] for r in d1["wave"]["results"]], ["FB-03"])
        self.assertIn(("FB-04", "BLOCKED"), [tuple(x) for x in d1["wave"]["skipped"]])

        # Second resume is a complete no-op.
        res2 = self.atlas("resume", str(self.project), "--json")
        self.assertEqual(res2.returncode, 0, res2.stdout + res2.stderr)
        d2 = json.loads(res2.stdout)
        self.assertEqual(d2["integrated"], [])
        self.assertEqual(d2["wave"]["results"], [])

    def test_rg6_total_active_concurrency_limit(self):
        """RG-6: With 3 active attempts, a wave with 3 READY jobs starts exactly 1."""
        board = {
            "outcome": "Six independent research jobs.",
            "outcome_check": "Check outputs",
            "jobs": [
                {"id": f"FB-0{i}", "title": f"Research topic {i}", "owner": "Scout", "needs": {}, "ac": ["AC-01"],
                 "outputs": [f"artifacts/t{i}.md"], "check": "Check links"}
                for i in range(1, 7)
            ],
        }
        self._setup_board(board)
        # Start 3 jobs first.
        r1 = self.atlas("wave", str(self.project), "--job", "FB-01", "--job", "FB-02", "--job", "FB-03", "--json")
        self.assertEqual(r1.returncode, 0, r1.stdout + r1.stderr)
        self.assertEqual(len(json.loads(r1.stdout)["results"]), 3)

        # Now run full wave with 3 remaining READY jobs -> only 1 should start (3 + 1 = 4 max active).
        r2 = self.atlas("wave", str(self.project), "--json")
        self.assertEqual(r2.returncode, 0, r2.stdout + r2.stderr)
        d2 = json.loads(r2.stdout)
        self.assertEqual([s["job"] for s in d2["results"]], ["FB-04"])
        skipped_map = dict(d2["skipped"])
        self.assertIn("concurrency limit", skipped_map["FB-05"])
        self.assertIn("concurrency limit", skipped_map["FB-06"])

    def test_rg7_vendor_independent_gauge_and_mixed_authors(self):
        """RG-7: Mixed google + openai authors -> Gauge refuses same-vendor review when no 3rd vendor is mapped."""
        board = {
            "outcome": "Mixed vendor review check.",
            "outcome_check": "pytest -q",
            "jobs": [
                {"id": "FB-01", "title": "Build alpha", "owner": "Forge", "agent": "codex", "needs": {}, "ac": ["AC-01"],
                 "outputs": ["artifacts/a.md"], "check": "pytest -q"},
                {"id": "FB-02", "title": "Research beta", "owner": "Scout", "needs": {}, "ac": ["AC-01"],
                 "outputs": ["artifacts/b.md"], "check": "Check links"},
                {"id": "FB-03", "title": "Review mixed output", "owner": "Gauge",
                 "needs": {"FB-01": "code", "FB-02": "research"}, "ac": ["AC-01"],
                 "outputs": ["artifacts/rev.md"], "check": "Verify verdict"},
            ],
        }
        self._setup_board(board)
        self.assertEqual(self.atlas("wave", str(self.project)).returncode, 0)
        _write_job_artifacts(self.project, "FB-01", ["artifacts/a.md"])
        _write_job_artifacts(self.project, "FB-02", ["artifacts/b.md"])
        self.env["FAKE_JOB_STATUS"] = json.dumps({"FB-01": "completed", "FB-02": "completed"})
        res = self.atlas("resume", str(self.project), "--json")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        d = json.loads(res.stdout)
        # Authors are openai + google; models.json now maps claude, so the third vendor reviews (P3-R1).
        gauge, = d["wave"]["results"]
        self.assertEqual((gauge["job"], gauge["agent"]), ("FB-03", "claude"))
        self.assertEqual(gauge["model"], "claude-opus-5-5")

    def test_candidate_bound_approval_and_attempt_bound_receipt(self):
        """§5: Ordinary approval binds to exact HEAD + clean tree; Fishbone receipt binds to dispatch attempt."""
        board = {
            "outcome": "Candidate bound.",
            "outcome_check": "pytest -q",
            "jobs": [
                {"id": "FB-01", "title": "Write note", "owner": "Quill", "needs": {}, "ac": ["AC-01"],
                 "outputs": ["artifacts/n.md"], "check": "Check note"},
            ],
        }
        self._setup_board(board)
        self.assertEqual(self.atlas("wave", str(self.project)).returncode, 0)
        _write_job_artifacts(self.project, "FB-01", ["artifacts/n.md"])
        self.assertNotEqual(self.atlas("fishbone", "close", str(self.project), "FB-01").returncode, 0)
        self.env["FAKE_JOB_STATUS"] = json.dumps({"FB-01": "completed"})
        self.assertEqual(self.atlas("fishbone", "close", str(self.project), "FB-01").returncode, 0)

        ledger = self.project / ".atlas/wave.json"
        closed_ledger = ledger.read_bytes()
        data = json.loads(closed_ledger)
        data["FB-01"]["dispatch"] = "ctx_fb-01_retry"
        ledger.write_text(json.dumps(data), encoding="utf-8")
        shown = json.loads(self.atlas("fishbone", "show", str(self.project), "--json").stdout)
        self.assertEqual(shown["jobs"][0]["status"], "STALE")
        ledger.write_bytes(closed_ledger)

        (self.project / "orders/REVIEW-1.md").write_text(
            "Independent review of the note.\n\n## Required checks\n- CHK-01: The note reads correctly\n")
        self.assertNotEqual(self.atlas("review", str(self.project)).returncode, 0)
        (self.project / "FINAL_DELIVERABLE").mkdir()
        (self.project / "FINAL_DELIVERABLE/n.md").write_text("Delivered note")
        (self.project / "verification/evidence/FISHBONE-OUTCOME.md").write_text(
            "Check: pytest -q\nObserved: Tests passed\nResult: PASS\n")
        _git(self.repo, "add", "projects/" + self.project.name + "/FINAL_DELIVERABLE",
             "projects/" + self.project.name + "/verification",
             "projects/" + self.project.name + "/artifacts",
             "projects/" + self.project.name + "/handoffs",
             "projects/" + self.project.name + "/orders")
        _git(self.repo, "commit", "-qm", "deliver")
        head = _git(self.repo, "rev-parse", "HEAD")
        qa = self.project / "qa"
        qa.mkdir()
        text = (f"# QA Review\n- **Round:** `1 of 2`\n- **Candidate:** `{head}`\n- **Verdict:** `APPROVED`\n"
                "\n## Checks\n- CHK-01: PASS — read FINAL_DELIVERABLE/n.md\n")
        stray = qa / "REVIEW-round-1.md"
        stray.write_text(text, encoding="utf-8")
        self.assertEqual(json.loads(self.atlas("approval", str(self.project), "--json").stdout)["code"], "NO_REVIEW")
        stray.unlink()
        finish = self.atlas("fishbone", "finish", str(self.project))
        self.assertEqual(finish.returncode, 0, finish.stdout + finish.stderr)
        for _ in range(2):
            started = self.atlas("review", str(self.project))
            self.assertEqual(started.returncode, 0, started.stdout + started.stderr)
        self.assertEqual(len(list(self.log.glob("*.json"))), 2)
        review = json.loads(ledger.read_text())["REVIEW-1"]
        self.assertEqual(review["agent"], "codex")
        report = self.project / review["report"]
        report.parent.mkdir(parents=True)
        report.write_text(text, encoding="utf-8")
        self.assertNotEqual(self.atlas("approval", str(self.project)).returncode, 0)
        self.env["FAKE_JOB_STATUS"] = json.dumps({"FB-01": "completed", "REVIEW-1": "completed"})
        self.env["FAKE_REVIEW_MODEL"] = "gemini-test"
        self.assertNotEqual(self.atlas("approval", str(self.project)).returncode, 0)
        del self.env["FAKE_REVIEW_MODEL"]
        self.env["FAKE_REPORT_PATH"] = str(stray)
        self.assertNotEqual(self.atlas("approval", str(self.project)).returncode, 0)
        del self.env["FAKE_REPORT_PATH"]
        # That refusal is final for the attempt; replay its settlement with the real completion.
        data = json.loads(ledger.read_text())
        del data["REVIEW-1"]["report_settled"]
        ledger.write_text(json.dumps(data), encoding="utf-8")
        self.atlas("resume", str(self.project))
        ok = self.atlas("approval", str(self.project), "--json")
        self.assertEqual(ok.returncode, 0, ok.stdout + ok.stderr)
        self.assertEqual(json.loads(ok.stdout)["dispatch"], "ctx_review-1")
        report.write_text(text + "Changed after collection.\n")
        self.assertNotEqual(self.atlas("approval", str(self.project)).returncode, 0)
        self.assertNotEqual(self.atlas("review", str(self.project), "--round", "3").returncode, 0)
        _git(self.repo, "commit", "--allow-empty", "-qm", "post-review edit")
        stale = self.atlas("approval", str(self.project), "--json")
        self.assertEqual(json.loads(stale.stdout)["code"], "STALE_APPROVAL")

    def test_ci_rulesets_commit_statuses_and_auth_error_fail_closed(self):
        """§6: check-ci combines rulesets + commit statuses, enforces integration_id, and fails closed on 403."""
        fake_gh = write_fake_script(
            self.root / "ghbin",
            "gh",
            r"""
import json, os, sys
args = sys.argv[1:]
mode = os.environ.get("FAKE_GH_MODE", "ok")
if any("check-runs" in a for a in args):
    print(json.dumps({"check_runs": [
        {"name": "ci-build", "status": "completed", "conclusion": "success", "app": {"id": 15368}, "completed_at": "2026-12-05T10:00:00Z"}
    ]}))
elif any("/status" in a for a in args):
    print(json.dumps({"statuses": [
        {"context": "vercel/preview", "state": "success", "updated_at": "2026-12-05T10:01:00Z"}
    ]}))
elif any("rules/branches/" in a for a in args):
    if mode == "auth_error":
        print("gh: Resource not accessible by integration (HTTP 403)", file=sys.stderr)
        sys.exit(1)
    if mode == "wrong_app":
        print(json.dumps([{"type": "required_status_checks", "parameters": {"required_status_checks": [
            {"context": "ci-build", "integration_id": 99999}
        ]}}]))
    else:
        print(json.dumps([{"type": "required_status_checks", "parameters": {"required_status_checks": [
            {"context": "ci-build", "integration_id": 15368}
        ]}}]))
elif any("required_status_checks" in a for a in args):
    print(json.dumps({"contexts": ["vercel/preview"]}))
""",
        )
        gh_env = {**os.environ, "PATH": f"{fake_gh.parent}{os.pathsep}{os.environ.get('PATH', '')}"}

        # 1. Ruleset (check_run with matching integration_id) + legacy protection (commit_status) -> PASS
        ok = self.atlas("check-ci", "--repo", "o/r", "--commit", "deadbeef", "--candidate", "deadbeef", "--json", env=gh_env)
        self.assertEqual(ok.returncode, 0, ok.stdout + ok.stderr)
        d_ok = json.loads(ok.stdout)
        self.assertTrue(d_ok["ready_to_merge"])
        self.assertFalse(d_ok["merge_authorized"])

        # 2. Wrong integration_id -> missing required check -> exit 2
        wrong = self.atlas(
            "check-ci", "--repo", "o/r", "--commit", "deadbeef", "--candidate", "deadbeef", "--json",
            env={**gh_env, "FAKE_GH_MODE": "wrong_app"},
        )
        self.assertEqual(wrong.returncode, 2)

        # 3. 403 Forbidden -> UNKNOWN_REQUIRED_CHECKS even with --allow-unprotected
        auth = self.atlas(
            "check-ci", "--repo", "o/r", "--commit", "deadbeef", "--candidate", "deadbeef",
            "--allow-unprotected", "--json",
            env={**gh_env, "FAKE_GH_MODE": "auth_error"},
        )
        self.assertEqual(auth.returncode, 2)
        self.assertEqual(json.loads(auth.stdout)["status"], "UNKNOWN_REQUIRED_CHECKS")

    def test_live_orca_worktree_id_extraction(self):
        """Live Orca worker-show encodes worktree path as '<repo-uuid>::<abs-path>'."""
        sys.path.insert(0, str(KIT_ROOT / "bin"))
        import atlas_wave
        payload = {
            "worker": {"worktreeId": "e9a6130c-e0f1-4780-b5ad-b2919d5255c3::/tmp/wt/fb-01"},
            "projection": {"workspace": {"id": "e9a6130c-e0f1-4780-b5ad-b2919d5255c3::/tmp/wt/fb-01"}},
        }
        self.assertEqual(atlas_wave._extract_worktree_path(payload), "/tmp/wt/fb-01")
        # Workspace selector without path is ignored
        self.assertIsNone(atlas_wave._extract_worktree_path({"worktreeId": "uuid::workspace:abc"}))


if __name__ == "__main__":
    unittest.main()
