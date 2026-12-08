"""CLI integration regressions for Atlas's persistent Fishbone coordinator."""

import json
import os
import stat
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fakebin import write_fake_script
from test_v5_acceptance import pinned_kit

KIT_ROOT = Path(__file__).resolve().parent.parent
ATLAS_BIN = KIT_ROOT / "bin" / "atlas"


def setUpModule():
    """Run every CLI call here against fixture roles, not the owner's live settings."""
    global ATLAS_BIN
    temp = tempfile.TemporaryDirectory()
    unittest.addModuleCleanup(temp.cleanup)
    ATLAS_BIN = pinned_kit(temp.name)


def run_atlas(*args, env=None):
    merged = os.environ.copy()
    if env:
        merged.update(env)
    return subprocess.run(
        [sys.executable, str(ATLAS_BIN), *map(str, args)],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=merged,
    )


class TestAtlasCoordinator(unittest.TestCase):
    """Exercise coordinator state through separate CLI processes and real project files."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        fixture = Path(self.temp.name)
        self.workspace = fixture / "workspace"
        self.project = self.workspace / "projects" / "coord-fixture"
        self.project.mkdir(parents=True)
        git = ["git", "-C", str(self.workspace)]
        subprocess.run([*git, "init", "-q"], check=True)
        subprocess.run([
            *git, "-c", "user.name=Atlas Fixture", "-c", "user.email=atlas@example.test",
            "-c", "commit.gpgsign=false", "commit", "-q", "--allow-empty", "-m", "Fixture candidate",
        ], check=True)
        self.candidate = subprocess.check_output([*git, "rev-parse", "HEAD"], text=True).strip()
        (self.project / "BRIEF.md").write_text(
            "# Project Record\n- **Project ID:** `coord-fixture`\n"
            "## 3. Definition of Done (Acceptance Criteria)\n"
            "- [ ] `AC-01:` Source material exists\n- [ ] `AC-02:` Report is complete\n",
            encoding="utf-8",
        )
        self.jobs = [
            self.job("FB-01", "artifacts/source.md", "AC-01"),
            self.job("FB-02", "FINAL_DELIVERABLE/report.md", "AC-02", {"FB-01": "Use source"}),
        ]
        self.save_board()
        self.task_ids = {"FB-01": "native_01", "FB-02": "native_02"}
        (self.project / "COORDINATOR.json").write_text(json.dumps({
            "run_id": "run_fixture", "candidate": self.candidate,
            "tasks": self.task_ids,
        }, indent=2), encoding="utf-8")
        self.fake_bin = fixture / "fake-bin"
        self.fake_bin.mkdir()
        self.orca = self.fake_bin / "orca"
        self.calls = fixture / "orca-calls.jsonl"
        self.worker_state = fixture / "workers.json"
        self.worker_state.write_text("[]", encoding="utf-8")
        self.task_state = fixture / "tasks.json"
        self.task_state.write_text(json.dumps([
            {"id": "native_01", "run_id": "run_fixture", "status": "ready", "result": None},
            {"id": "native_02", "run_id": "run_fixture", "status": "ready", "result": None},
        ]), encoding="utf-8")
        self._write_fake_orca()
        self.env = {
            "PATH": f"{self.fake_bin}{os.pathsep}{os.environ.get('PATH', '')}",
            "ORCA_CLI_COMMAND": str(self.orca),
            "ATLAS_TEST_ORCA_CALLS": str(self.calls),
            "ATLAS_TEST_WORKERS": str(self.worker_state),
            "ATLAS_TEST_TASKS": str(self.task_state),
        }

    @staticmethod
    def job(ident, output, ac, needs=None, requires=None):
        row = {
            "id": ident, "title": f"Produce {output}", "owner": "forge",
            "needs": needs or {}, "ac": [ac], "outputs": [output],
            "inputs": ["BRIEF.md"], "tools_needed": ["Edit"],
            "check": "grep -q . " + output, "est_minutes": 10,
        }
        if requires is not None:
            row["requires"] = requires
        return row

    def save_board(self):
        (self.project / "FISHBONE.json").write_text(json.dumps({
            "outcome": "The report is usable", "outcome_check": "Read it",
            "jobs": self.jobs,
        }, indent=2), encoding="utf-8")

    def _write_fake_orca(self):
        # Stable native task/worker responses. Calls are logged so tests assert
        # no duplicate dispatch and no room-message side effects.
        self.orca = write_fake_script(
            self.fake_bin,
            "orca",
            "import json, os, sys\n"
            "from pathlib import Path\n"
            "a=sys.argv[1:]\n"
            "p=Path(os.environ['ATLAS_TEST_ORCA_CALLS'])\n"
            "wp=Path(os.environ['ATLAS_TEST_WORKERS'])\n"
            "tp=Path(os.environ['ATLAS_TEST_TASKS'])\n"
            "with p.open('a', encoding='utf-8') as f: f.write(json.dumps(a)+'\\n')\n"
            "if a[:2] == ['orchestration','task-list']:\n"
            "  print(json.dumps({'ok':True,'result':{'tasks':json.loads(tp.read_text(encoding='utf-8'))}}))\n"
            "elif a[:2] == ['orchestration','worker-list']:\n"
            "  ws=json.loads(wp.read_text(encoding='utf-8'))\n"
            "  print(json.dumps({'ok':True,'result':{'workers':ws,'page':{'hasMore':False,'nextCursor':None}}}))\n"
            "elif a[:2] == ['terminal','create']:\n"
            "  print(json.dumps({'ok':True,'result':{'handle':'term_fixture'}}))\n"
            "elif a[:2] == ['terminal','wait']:\n"
            "  blocked=os.environ.get('ATLAS_TEST_TRUST_REQUIRED') == '1'\n"
            "  print(json.dumps({'ok':True,'result':{'wait':{'satisfied':not blocked,'blockedReason':'agent-trust-workspace' if blocked else None}}}))\n"
            "elif a[:2] == ['orchestration','worker-start']:\n"
            "  get=lambda k: a[a.index(k)+1] if k in a else ''\n"
            "  ws=json.loads(wp.read_text(encoding='utf-8')); ws.append({'dispatchId':'attempt_fixture','taskId':get('--task'),'runId':get('--run'),'workerState':'running','agentTerminalHandle':get('--terminal'),'projection':{'outcome':'unknown','evidence':{'durable':False},'liveness':{'verdict':'running'}}}); wp.write_text(json.dumps(ws), encoding='utf-8')\n"
            "  print(json.dumps({'ok':True,'result':{'dispatchId':'attempt_fixture'}}))\n"
            "  if os.environ.get('ATLAS_TEST_LOST_RESPONSE') == '1': sys.exit(1)\n"
            "elif a[:2] == ['orchestration','worker-stop']:\n"
            "  dispatch=a[a.index('--dispatch')+1]; ws=json.loads(wp.read_text(encoding='utf-8'))\n"
            "  for w in ws:\n"
            "    if w['dispatchId']==dispatch:\n"
            "      w['workerState']='stopped'\n"
            "      w['projection']['liveness']['verdict']='exited'\n"
            "  wp.write_text(json.dumps(ws), encoding='utf-8'); print(json.dumps({'ok':True,'result':{'status':'stopped'}}))\n"
            "else:\n"
            "  print(json.dumps({'ok':True,'result':{}}))\n",
        )

    def command(self, action, *args, code=0):
        result = run_atlas("coordinate", action, self.project, *args, "--json", env=self.env)
        self.assertEqual(result.returncode, code, result.stdout + result.stderr)
        return json.loads(result.stdout) if result.stdout.strip() else {}

    def calls_log(self):
        if not self.calls.exists():
            return []
        return [json.loads(line) for line in self.calls.read_text(encoding="utf-8").splitlines()]

    def complete_first_attempt_on_disk(self):
        output = self.project / "artifacts" / "source.md"
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text("Source findings\n", encoding="utf-8")
        handoff = self.project / "handoffs" / "HANDOFF-FB-01.md"
        handoff.parent.mkdir(parents=True, exist_ok=True)
        handoff.write_text(
            "- **Workstream / Task ID:** `FB-01`\n- **Status:** `COMPLETE`\n"
            "## 1. Output Files Produced\n- `artifacts/source.md`\n"
            "## 3. Verification Performed\n- Replay: PASS\n", encoding="utf-8",
        )
        evidence = self.project / "verification" / "evidence" / "FB-01.md"
        evidence.parent.mkdir(parents=True, exist_ok=True)
        evidence.write_text("Check: grep -q . artifacts/source.md\nObserved: source has content\nResult: PASS\n", encoding="utf-8")
        tasks = json.loads(self.task_state.read_text(encoding="utf-8"))
        tasks[0].update(status="completed", result={"outcome": "succeeded"}, completed_at="2026-12-03T12:00:00Z")
        self.task_state.write_text(json.dumps(tasks), encoding="utf-8")
        workers = json.loads(self.worker_state.read_text(encoding="utf-8"))
        if workers:
            workers[0].update(
                workerState="succeeded", dispatchStatus="completed",
                projection={"outcome": "succeeded", "evidence": {"durable": True}, "liveness": {"verdict": "exited"}},
            )
        self.worker_state.write_text(json.dumps(workers), encoding="utf-8")

    def test_coordinate_command_is_registered_and_reports_json(self):
        """Regression baseline: coordinator CLI must exist and expose a machine-readable state."""
        result = run_atlas("coordinate", "status", self.project, "--json", env=self.env)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        status = json.loads(result.stdout)
        self.assertIn("execution", status)
        self.assertIn("jobs", status)

    def test_coordinate_rejects_every_unscoped_role_before_dispatch(self):
        unsupported = {"FB-01": "scout", "FB-03": "quill", "FB-04": "gauge", "FB-05": "vex"}
        self.jobs[0].update(owner="scout", tools_needed=["Read"])
        for job_id in ("FB-03", "FB-04", "FB-05"):
            owner = unsupported[job_id]
            job = self.job(job_id, f"artifacts/{owner}.md", "AC-01", {"FB-01": "Use source"})
            job.update(owner=owner, tools_needed=["Read"])
            self.jobs.append(job)
            self.task_ids[job_id] = f"native_{job_id}"
        self.save_board()
        binding = self.project / "COORDINATOR.json"
        config = json.loads(binding.read_text(encoding="utf-8"))
        config["tasks"] = self.task_ids
        binding.write_text(json.dumps(config), encoding="utf-8")
        self.task_state.write_text(json.dumps([
            {"id": task_id, "run_id": "run_fixture", "status": "ready", "result": None}
            for task_id in self.task_ids.values()
        ]), encoding="utf-8")

        lint = run_atlas("fishbone", "lint", self.project, env=self.env)
        self.assertEqual(lint.returncode, 0, lint.stdout + lint.stderr)
        for action in ("tick", "status"):
            with self.subTest(action=action):
                result = run_atlas("coordinate", action, self.project, "--json", env=self.env)
                self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
                for job_id, owner in unsupported.items():
                    self.assertIn(f"{job_id}: {owner} (antigravity)", result.stderr)
                self.assertIn("requires enforced tool and MCP scope", result.stderr)
                self.assertNotIn("reconcil", result.stderr.lower())
        self.assertFalse((self.project / ".atlas" / "coordinator.json").exists())
        self.assertFalse((self.workspace / ".atlas" / "gen").exists())
        self.assertEqual(self.calls_log(), [])

    def test_tick_persists_run_candidate_and_every_native_task_mapping(self):
        result = self.command("tick")
        state = json.loads((self.project / "COORDINATOR.json").read_text(encoding="utf-8"))
        self.assertEqual(state["run_id"], "run_fixture")
        self.assertEqual(state["candidate"], self.candidate)
        self.assertEqual(state["tasks"], self.task_ids)
        self.assertEqual(result["execution"], "running")
        self.assertTrue(any(c[:2] == ["terminal", "create"] for c in self.calls_log()))
        self.assertFalse(any("message" in c for c in self.calls_log()))

    def test_watch_ticks_until_interval_or_active_work_without_room_messages(self):
        self.command("cancel")
        result = run_atlas("coordinate", "watch", self.project, "--interval", "1", "--json", env=self.env)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(json.loads(result.stdout)["execution"], "canceled")
        self.assertFalse(any(c[:2] == ["room", "message"] for c in self.calls_log()))

    def test_attestation_binds_digest_to_exact_candidate_and_stale_candidate_does_not_unblock(self):
        self.jobs[0]["requires"] = ["independent_approval"]
        self.save_board()
        self.command("tick")
        coord = json.loads((self.project / "COORDINATOR.json").read_text(encoding="utf-8"))
        evidence = self.project / "verification" / "approval.md"
        evidence.parent.mkdir(parents=True)
        evidence.write_text("Independent approval: PASS\n", encoding="utf-8")
        stale = "0" * 40 if coord["candidate"] != "0" * 40 else "1" * 40
        self.command("attest", "independent_approval", "--candidate", stale,
                     "--evidence", "verification/approval.md", code=2)
        self.command("attest", "independent_approval", "--candidate", coord["candidate"],
                     "--evidence", "verification/approval.md")
        updated = json.loads((self.project / ".atlas" / "coordinator.json").read_text(encoding="utf-8"))
        attestation = updated["gates"]["independent_approval"]
        self.assertEqual(attestation["candidate"], coord["candidate"])
        self.assertEqual(len(attestation["sha256"]), 64)

    def test_valid_local_approval_cannot_satisfy_live_acceptance_gate(self):
        self.jobs[0]["requires"] = ["live_acceptance"]
        self.save_board()
        self.command("tick")
        coord = json.loads((self.project / "COORDINATOR.json").read_text(encoding="utf-8"))
        evidence = self.project / "verification" / "local.md"
        evidence.parent.mkdir(parents=True)
        evidence.write_text("Local check PASS\n", encoding="utf-8")
        self.command("attest", "local_checks", "--candidate", coord["candidate"],
                     "--evidence", "verification/local.md")
        state = self.command("status")
        row = next(row for row in state["jobs"] if row["id"] == "FB-01")
        self.assertEqual(row["status"], "waiting")

    def test_cancel_stops_only_owned_attempts_and_prevents_more_dispatch(self):
        self.command("tick")
        before = len(self.calls_log())
        self.assertEqual(self.command("cancel")["execution"], "cancel_pending")
        self.assertEqual(self.command("tick")["execution"], "canceled")
        calls = self.calls_log()
        self.assertTrue(any(c[:2] == ["orchestration", "worker-stop"] for c in calls))
        starts_before_cancel = sum(c[:2] == ["orchestration", "worker-start"] for c in calls[:before])
        starts_after_cancel = sum(c[:2] == ["orchestration", "worker-start"] for c in calls[before:])
        self.assertEqual(starts_after_cancel, 0)
        stopped = next(c for c in calls if c[:2] == ["orchestration", "worker-stop"])
        self.assertEqual(stopped[stopped.index("--dispatch") + 1], "attempt_fixture")
        self.assertFalse(any(c[:2] == ["room", "message"] for c in calls))

    def test_status_reports_active_state_from_persisted_coordinator_record(self):
        self.command("tick")
        state = self.command("status")
        self.assertEqual(state["execution"], "running")
        self.assertEqual({row["id"] for row in state["jobs"]}, {"FB-01", "FB-02"})

    def test_concurrent_ticks_do_not_create_duplicate_owned_attempts(self):
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(
                lambda _: run_atlas("coordinate", "tick", self.project, "--json", env=self.env),
                range(4),
            ))
        self.assertTrue(all(result.returncode == 0 for result in results), "\n".join(r.stderr for r in results))
        starts = [c for c in self.calls_log() if c[:2] == ["orchestration", "worker-start"]]
        self.assertEqual(len(starts), 1)

    def test_fresh_tick_verifies_disk_handoff_and_native_success_then_dispatches_successor_once(self):
        self.command("tick")
        self.complete_first_attempt_on_disk()
        # A new process has no notification from worker-start; it must reconcile
        # exact task/worker state and fresh Fishbone files from disk.
        state = self.command("tick")
        rows = {row["id"]: row for row in state["jobs"]}
        self.assertEqual(rows["FB-01"]["status"], "verified")
        self.assertEqual(rows["FB-02"]["status"], "active", json.dumps(state, indent=2))
        starts = [c for c in self.calls_log() if c[:2] == ["orchestration", "worker-start"]]
        self.assertEqual(len(starts), 2)
        second = starts[1]
        self.assertEqual(second[second.index("--task") + 1], "native_02")
        self.assertFalse(any(c[:2] == ["room", "message"] for c in self.calls_log()))

    def test_lost_worker_start_response_adopts_exact_completed_external_effect(self):
        self.env["ATLAS_TEST_LOST_RESPONSE"] = "1"
        first = self.command("tick")
        self.assertEqual(first["jobs"][0]["status"], "blocked")
        self.complete_first_attempt_on_disk()
        self.env["ATLAS_TEST_LOST_RESPONSE"] = "0"
        state = self.command("tick")
        rows = {row["id"]: row for row in state["jobs"]}
        self.assertEqual(rows["FB-01"]["status"], "verified")
        self.assertEqual(rows["FB-02"]["status"], "active", json.dumps(state, indent=2))
        starts = [c for c in self.calls_log() if c[:2] == ["orchestration", "worker-start"]]
        self.assertEqual(len(starts), 2)
        self.assertEqual(starts[1][starts[1].index("--task") + 1], "native_02")

    def test_mutated_attestation_is_stale_and_cannot_unblock_launch(self):
        self.jobs[0]["requires"] = ["independent_approval"]
        self.save_board()
        self.command("tick")
        evidence = self.project / "verification" / "approval.md"
        evidence.parent.mkdir(parents=True)
        evidence.write_text("Approval PASS\n", encoding="utf-8")
        self.command("attest", "independent_approval", "--candidate", self.candidate,
                     "--evidence", "verification/approval.md")
        evidence.write_text("Approval changed\n", encoding="utf-8")
        row = next(row for row in self.command("status")["jobs"] if row["id"] == "FB-01")
        self.assertEqual(row["gates"]["independent_approval"], "stale")
        self.assertEqual(row["status"], "waiting")
        self.assertFalse(any(c[:2] == ["terminal", "create"] for c in self.calls_log()))

    def test_preexisting_verified_fishbone_evidence_without_owned_attempt_is_not_credited(self):
        self.complete_first_attempt_on_disk()
        close = run_atlas("fishbone", "close", self.project, "FB-01", "--json", env=self.env)
        self.assertEqual(close.returncode, 2, close.stdout + close.stderr)
        status = self.command("status")
        row = next(row for row in status["jobs"] if row["id"] == "FB-01")
        self.assertEqual(row["status"], "ready")
        self.assertFalse(any(c[:2] == ["terminal", "create"] for c in self.calls_log()))

    def test_nested_trust_prompt_closes_owned_terminal_without_attaching(self):
        self.env["ATLAS_TEST_TRUST_REQUIRED"] = "1"
        state = self.command("tick")
        self.assertEqual(state["jobs"][0]["status"], "blocked")
        calls = self.calls_log()
        self.assertFalse(any(c[:2] == ["orchestration", "worker-start"] for c in calls))
        closes = [c for c in calls if c[:2] == ["terminal", "close"]]
        self.assertEqual(len(closes), 1)
        self.assertEqual(closes[0][closes[0].index("--terminal") + 1], "term_fixture")

    def test_dirty_workspace_outside_project_never_dispatches(self):
        (self.workspace / "foreign.py").write_text("# contaminates candidate\n", encoding="utf-8")
        state = self.command("tick")
        self.assertEqual(state["execution"], "blocked")
        self.assertIn("Workspace must be clean", state["runtime_error"])
        self.assertFalse(self.calls_log())

    def test_independent_approval_unblocks_local_job_without_live_acceptance(self):
        self.jobs[0]["requires"] = ["independent_approval"]
        self.jobs[1]["requires"] = ["live_acceptance"]
        self.save_board()
        evidence = self.project / "approval.md"
        evidence.write_text("Independent approval PASS\n", encoding="utf-8")
        self.command("attest", "independent_approval", "--candidate", self.candidate, "--evidence", evidence.name)
        started = self.command("tick")
        self.assertEqual(started["jobs"][0]["status"], "active")
        self.assertEqual(started["jobs"][1]["gates"], {"live_acceptance": "missing"})
        self.complete_first_attempt_on_disk()
        settled = self.command("tick")
        self.assertEqual(settled["jobs"][0]["status"], "verified")
        self.assertIn("live_acceptance (missing)", settled["jobs"][1]["reason"])
        starts = [c for c in self.calls_log() if c[:2] == ["orchestration", "worker-start"]]
        self.assertEqual(len(starts), 1)


if __name__ == "__main__":
    unittest.main()
