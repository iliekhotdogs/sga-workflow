"""v6 end-to-end offline loop: plan -> atlas wave (fake orca) -> worker handoff from template -> fishbone close -> next wave."""

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fakebin import write_fake_script
from test_pr3_review import pin_roles

KIT_ROOT = Path(__file__).resolve().parent.parent
ATLAS = [sys.executable, str(KIT_ROOT / "bin" / "atlas")]

BOARD = {
    "outcome": "Greeting page shows the user's name.",
    "outcome_check": "Open the page and read the greeting.",
    "jobs": [
        {"id": "FB-01", "title": "Build the greeting logic", "owner": "Forge", "needs": {}, "ac": ["AC-01"],
         "outputs": ["artifacts/FB-01.md"], "check": "pytest -q"},
        {"id": "FB-02", "title": "Build the greeting page", "owner": "Forge", "needs": {}, "ac": ["AC-01"],
         "outputs": ["artifacts/FB-02.md"], "check": "npm test"},
        {"id": "FB-03", "title": "Write the release note", "owner": "Quill", "needs": {}, "ac": ["AC-02"],
         "outputs": ["artifacts/notes.md"], "check": "Read it against AC-02"},
        {"id": "FB-04", "title": "Assemble the deliverable", "owner": "Forge",
         "needs": {"FB-01": "logic", "FB-02": "page", "FB-03": "note"}, "ac": ["AC-01", "AC-02"],
         "outputs": ["artifacts/FB-04.md"], "check": "pytest -q"},
    ],
}

FAKE_ORCA = r"""#!/usr/bin/env python3
import json, os, sys, time
from pathlib import Path
from uuid import uuid4
args = sys.argv[1:]
verb = args[1]
log_dir = Path(os.environ["FAKE_ORCA_LOG"])
log_dir.mkdir(parents=True, exist_ok=True)

def record_call(call_args):
    (log_dir / f"{time.time_ns()}-{uuid4().hex}.json").write_text(json.dumps(call_args), encoding="utf-8")

def flag(name):
    return args[args.index(name) + 1] if name in args else None

def respond(**result):
    print(json.dumps({"ok": True, "result": result}))

run = os.environ.get("FAKE_BOUND_RUN", "run_live") or None
if verb == "run-current":
    respond(run={"id": run} if run else None)
    sys.exit()
if verb == "run-create":
    respond(run={"id": "run_created"})
    sys.exit()
if verb == "worker-start":
    title = flag("--task-title")
    if "--retry-request" not in args:
        record_call(args)
        respond(state="ready")
        sys.exit()
    job = title.split()[0] if title else flag("--task").removeprefix("task_").upper()
    intent = log_dir.parent / "projects" / "2026-12-03-greet" / ".atlas" / "wave.json"
    assert json.loads(intent.read_text(encoding="utf-8"))[job]["request_id"] == flag("--retry-request")
    record_call(args)
    time.sleep(float(os.environ.get("FAKE_DELAY", "0")))
    if os.environ.get("FAKE_LOST") == job:
        sys.exit(1)
    paths = json.loads(os.environ.get("FAKE_WORKTREES", "{}"))
    extra = dict(worktreePath=paths[job], branch=job.lower()) if job in paths else {}
    respond(**extra, state="ready", dispatchId="ctx_" + job.lower() + ("_retry" if not title else ""),
            taskId="task_" + job.lower(), run={"id": flag("--run")})
    sys.exit()

launches = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(log_dir.glob("*.json"))]

def find_flag(call, name):
    return call[call.index(name) + 1] if name in call else None

tasks = {}
for call in launches:
    title = find_flag(call, "--task-title")
    if title:
        job = title.split()[0].lower()
        tasks["task_" + job] = {"task_title": title, "dispatch_id": "ctx_" + job,
                                "id": "task_" + job, "run_id": find_flag(call, "--run"),
                                "spec": Path(find_flag(call, "--spec-file")).read_text()}
    elif find_flag(call, "--task") in tasks:
        tasks[find_flag(call, "--task")]["dispatch_id"] += "_retry"
if verb == "request-show":
    respond(requestId=flag("--request"), state="absent")
elif verb == "task-list":
    rows = [row for row in tasks.values() if row["run_id"] == flag("--run")]
    if os.environ.get("FAKE_STATUS") in {"completed", "failed"}:
        rows = [dict(row, dispatch_id=None) for row in rows]
    if os.environ.get("FAKE_HIDE_TASK"):
        rows = []
    if os.environ.get("FAKE_AMBIGUOUS") and rows:
        rows.append(dict(rows[0], id="task_conflict", dispatch_id="ctx_conflict"))
    respond(runId=flag("--run"), tasks=rows)
elif verb == "worker-list":
    run = flag("--run")
    rows = [dict(dispatchId=row["dispatch_id"], taskId=row["id"], runId=run)
            for row in tasks.values() if row["run_id"] == run]
    if os.environ.get("FAKE_PAGED") and flag("--cursor") is None:
        respond(scope={"run": run}, workers=[], page={"nextCursor": "more"})
    else:
        respond(scope={"run": run}, workers=rows, page={})
elif verb == "worker-show":
    row = next((row for row in tasks.values() if row["dispatch_id"] == flag("--dispatch")), None)
    if row is None:
        print(json.dumps({"ok": False, "error": {"code": "dispatch_not_found"}}))
        sys.exit(1)
    state = os.environ.get("FAKE_STATUS", "dispatched")
    respond(dispatch={"id": row["dispatch_id"], "taskId": row["id"], "runId": row["run_id"], "status": state},
            projection={"outcome": {"completed": "succeeded", "failed": "failed"}.get(state, "in_progress"),
                        "liveness": {"verdict": "live" if state == "dispatched" else "exited"}})
else:
    sys.exit(f"Unexpected Orca command {args}")
"""

def fill_handoff(job, outputs):
    text = (KIT_ROOT / "templates" / "HANDOFF.md").read_text(encoding="utf-8")
    text = text.replace("`<FB-ID>`", f"`{job}`", 1).replace("`COMPLETE` | `BLOCKED`", "`COMPLETE`")
    text = text.replace("- `<artifacts/file>` — <one line>", "\n".join(f"- `{o}` — done" for o in outputs))
    text = text.replace("<PASS + the decisive line of output>", "PASS — 3 passed")
    return text


class TestV6Wave(unittest.TestCase):
    def setUp(self):
        pin_roles(self, sys.modules[__name__])
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        subprocess.run(["git", "init", "-q", str(root)], check=True)
        self.repo = root.resolve()
        subprocess.run(["git", "-C", str(root), "config", "user.name", "tester"], check=True)
        subprocess.run(["git", "-C", str(root), "config", "user.email", "test@example.invalid"], check=True)
        self.project = root / "projects" / "2026-12-03-greet"
        (self.project / "orders").mkdir(parents=True)
        (self.project / "BRIEF.md").write_text("# Brief\n\n- **Active Route:** `Focused`\n\n## 3. Definition of Done\n- [ ] `AC-01:` greet\n- [ ] `AC-02:` note\n", encoding="utf-8")
        (self.project / "FISHBONE.json").write_text(json.dumps(BOARD), encoding="utf-8")
        for job in BOARD["jobs"]:
            (self.project / "orders" / f"{job['id']}.md").write_text("order", encoding="utf-8")
        fake = write_fake_script(root / "fakebin", "orca", FAKE_ORCA)
        self.log = root / "orca.log"
        self.env = {**os.environ, "ORCA_CLI_COMMAND": str(fake), "FAKE_ORCA_LOG": str(self.log)}

    def tearDown(self):
        self.tmp.cleanup()

    def atlas(self, *args):
        return subprocess.run(ATLAS + list(args), capture_output=True, text=True, env=self.env)

    def calls(self):
        return [json.loads(p.read_text(encoding="utf-8")) for p in sorted(self.log.glob("*.json"))] if self.log.is_dir() else []

    def commit_plan(self):
        subprocess.run(["git", "-C", str(self.repo), "add", "-A"], check=True)
        subprocess.run(["git", "-C", str(self.repo), "-c", "user.name=t", "-c", "user.email=t@t",
                        "commit", "-qm", "plan"], check=True)

    def test_uncommitted_plan_blocks_parallel_worktrees(self):
        r = self.atlas("wave", str(self.project))
        self.assertEqual(r.returncode, 2)
        self.assertIn("Commit the project folder first", r.stderr)
        self.assertEqual(self.calls(), [])

    def test_full_loop_parallel_then_dependent_wave(self):
        self._parallel_loop(("FB-02", "FB-01"))

    def test_full_loop_parallel_then_dependent_wave_other_order(self):
        self._parallel_loop(("FB-01", "FB-02"))

    def _parallel_loop(self, forge_order):
        (self.repo / ".gitignore").write_text("orca.log/\n")
        self.assertEqual(self.atlas("fishbone", "lint", str(self.project)).returncode, 0)
        self.commit_plan()
        worktrees = {}
        for job in ("FB-01", "FB-02", "FB-03"):
            wt = self.repo / ".git" / job
            subprocess.run(["git", "-C", str(self.repo), "worktree", "add", "-qb", job.lower(), str(wt)], check=True)
            worktrees[job] = str(wt)
        self.env["FAKE_WORKTREES"] = json.dumps(worktrees)

        r = self.atlas("wave", str(self.project), "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        res = json.loads(r.stdout)
        started = {s["job"]: s for s in res["results"]}
        self.assertEqual(set(started), {"FB-01", "FB-02", "FB-03"})  # FB-04 waits on its needs
        # All writers in the parallel integration wave use separate worktrees.
        self.assertEqual(started["FB-01"]["worktree"][:4], ["--worktree", "new-top-level", "--repo", f"path:{self.repo}"])
        self.assertEqual(started["FB-01"]["agent"], "codex")
        self.assertEqual(started["FB-03"]["worktree"][:4], ["--worktree", "new-top-level", "--repo", f"path:{self.repo}"])
        self.assertEqual(started["FB-03"]["agent"], "antigravity")
        self.assertEqual(started["FB-03"]["model"], "gemini-4-carbon-medium")
        self.assertEqual(started["FB-01"]["dispatch"], "ctx_fb-01")
        self.assertEqual(len(self.calls()), 3)
        quill = next(call for call in self.calls() if call[call.index("--task-title") + 1].split()[0] == "FB-03")
        self.assertEqual(quill[quill.index("--model") + 1], "gemini-4-carbon-medium")
        self.assertNotIn("--effort", quill)

        # Re-running the wave starts nothing new (idempotent; no double spend).
        r = self.atlas("wave", str(self.project), "--json")
        self.assertEqual(json.loads(r.stdout)["results"], [])
        self.assertEqual(len(self.calls()), 3)

        # Orca clears the current task dispatch pointer when a worker settles.
        self.env.update(FAKE_STATUS="completed", FAKE_PAGED="1")
        settled = self.atlas("wave", str(self.project), "--job", "FB-03", "--json")
        self.assertEqual(settled.returncode, 0, settled.stdout + settled.stderr)
        self.assertEqual(json.loads(settled.stdout)["observed"][0]["outcome"], "succeeded")
        # Workers finish: handoff from the template + evidence, then mechanical close.
        for job in ("FB-03", *forge_order):
            outs = next(row["outputs"] for row in BOARD["jobs"] if row["id"] == job)
            wt = Path(worktrees[job])
            project = wt / self.project.resolve().relative_to(self.repo)
            for o in outs:
                (project / o).parent.mkdir(parents=True, exist_ok=True)
                (project / o).write_text("branch fb, commit abc", encoding="utf-8")
            (project / "handoffs").mkdir(exist_ok=True)
            (project / "handoffs" / f"HANDOFF-{job}.md").write_text(fill_handoff(job, outs), encoding="utf-8")
            ev = project / "verification" / "evidence" / f"{job}.md"
            ev.parent.mkdir(parents=True, exist_ok=True)
            check = next(row["check"] for row in BOARD["jobs"] if row["id"] == job)
            ev.write_text(f"Check: {check}\nObserved: 3 passed\nResult: PASS\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(wt), "add", "-A"], check=True)
            subprocess.run(["git", "-C", str(wt), "-c", "user.name=t", "-c", "user.email=t@t",
                            "commit", "-qm", job], check=True)
            if job == "FB-03":
                owner_file = self.repo / "owner-notes.txt"
                owner_file.write_text("Uncommitted owner notes")
            c = self.atlas("fishbone", "close", str(self.project), job)
            self.assertEqual(c.returncode, 0, c.stdout + c.stderr)
            if job == "FB-03":
                # P2-R1: an unrelated edit does not overlap the merge, so it neither blocks nor gets staged.
                self.assertEqual(owner_file.read_text(), "Uncommitted owner notes")
                status = subprocess.run(["git", "-C", str(self.repo), "status", "--porcelain", "--", "owner-notes.txt"],
                                        capture_output=True, text=True, check=True).stdout
                self.assertEqual(status, "?? owner-notes.txt\n")
                owner_file.rename(self.repo / ".git" / "preserved-owner-notes")

        # Dependent job is now READY and starts alone, in place.
        r = self.atlas("wave", str(self.project), "--json")
        res = json.loads(r.stdout)
        self.assertEqual([s["job"] for s in res["results"]], ["FB-04"])
        self.assertEqual(res["results"][0]["worktree"], ["--worktree", f"path:{self.repo}"])

        # Replay the same completion. Fishbone preserves the verification receipt and wave stays idle.
        closed = self.project / ".atlas-fishbone" / "FB-03.json"
        self.assertTrue(closed.is_file())
        proof = closed.read_bytes()
        self.assertEqual(self.atlas("fishbone", "close", str(self.project), "FB-03").returncode, 0)
        replay = self.atlas("wave", str(self.project), "--json")
        self.assertEqual(replay.returncode, 0, replay.stdout + replay.stderr)
        self.assertEqual(json.loads(replay.stdout)["results"], [])
        self.assertEqual(closed.read_bytes(), proof)
        self.assertEqual(len(self.calls()), 4)

    def test_lost_response_recovers_unique_native_task_after_coordinator_change(self):
        self.env["FAKE_LOST"] = "FB-03"
        self.assertEqual(self.atlas("wave", str(self.project), "--job", "FB-03").returncode, 1)
        self.env.pop("FAKE_LOST")
        self.env["FAKE_BOUND_RUN"] = "run_other"
        blocked = self.atlas("wave", str(self.project), "--job", "FB-03", "--json")
        self.assertEqual(blocked.returncode, 1, blocked.stdout + blocked.stderr)
        self.assertIn("run-use", blocked.stdout)
        self.env["FAKE_BOUND_RUN"] = "run_live"
        resumed = self.atlas("wave", str(self.project), "--job", "FB-03", "--json")
        self.assertEqual(resumed.returncode, 0, resumed.stdout + resumed.stderr)
        self.assertEqual(json.loads(resumed.stdout)["observed"][0]["dispatch"], "ctx_fb-03")
        self.assertEqual(len(self.calls()), 1)

    def test_process_crash_after_native_acceptance_keeps_durable_claim(self):
        args = ["wave", str(self.project), "--job", "FB-03", "--json"]
        with subprocess.Popen(ATLAS + args, env={**self.env, "FAKE_DELAY": "2"},
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as old:
            try:
                deadline = time.monotonic() + 5
                while not self.calls() and old.poll() is None and time.monotonic() < deadline:
                    time.sleep(0.01)
                self.assertEqual(len(self.calls()), 1)
                self.assertIsNone(old.poll())
            finally:
                if old.poll() is None:
                    old.kill()
        result = self.atlas(*args)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(json.loads(result.stdout)["observed"][0]["dispatch"], "ctx_fb-03")
        self.assertEqual(len(self.calls()), 1)

    def test_ambiguous_recovery_blocks_even_with_retry(self):
        self.env["FAKE_LOST"] = "FB-03"
        self.atlas("wave", str(self.project), "--job", "FB-03")
        self.env["FAKE_AMBIGUOUS"] = "1"
        result = self.atlas("wave", str(self.project), "--job", "FB-03", "--retry", "--json")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("ambiguous", json.loads(result.stdout)["blockers"][0][1])
        self.assertEqual(len(self.calls()), 1)

    def test_absent_request_and_missing_task_do_not_prove_no_effect(self):
        self.env["FAKE_LOST"] = "FB-03"
        self.atlas("wave", str(self.project), "--job", "FB-03")
        self.env["FAKE_HIDE_TASK"] = "1"
        result = self.atlas("wave", str(self.project), "--job", "FB-03", "--retry", "--json")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("request absent", json.loads(result.stdout)["blockers"][0][1])
        self.assertEqual(len(self.calls()), 1)

    def test_stale_legacy_dispatch_blocks_even_with_retry(self):
        ledger = self.project / ".atlas" / "wave.json"
        ledger.parent.mkdir()
        ledger.write_text(json.dumps({"FB-03": {"dispatch": "ctx_stale", "agent": "antigravity", "exit": 0}}))
        result = self.atlas("wave", str(self.project), "--job", "FB-03", "--retry", "--json")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("ctx_stale", json.loads(result.stdout)["blockers"][0][1])
        self.assertEqual(self.calls(), [])

    def test_concurrent_waves_claim_job_once_and_pass_item(self):
        self.env["FAKE_DELAY"] = "0.25"
        args = ATLAS + ["wave", str(self.project), "--job", "FB-03", "--item", "7", "--json"]
        with subprocess.Popen(args, env=self.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as first:
            second = subprocess.run(args, env=self.env, capture_output=True, text=True)
            out, err = first.communicate()
        self.assertEqual(first.returncode, 0, out + err)
        self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
        call, = self.calls()
        self.assertEqual(call[call.index("--item") + 1], "7")

    def test_linked_checkout_uses_registered_repo_and_current_base(self):
        self.commit_plan()
        linked = self.repo / "linked checkout"
        subprocess.run(["git", "-C", str(self.repo), "worktree", "add", "-qb", "feature/live-base",
                        str(linked)], check=True)
        result = self.atlas("wave", str(linked / "projects" / self.project.name), "--dry-run", "--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        forge, _, quill = json.loads(result.stdout)["commands"]
        self.assertEqual(forge[forge.index("--repo") + 1], f"path:{self.repo}")
        # P2-R1: the base is pinned to the exact commit, not the branch name.
        self.assertEqual(forge[forge.index("--base-branch") + 1],
                         subprocess.run(["git", "-C", str(linked), "rev-parse", "feature/live-base"],
                                        capture_output=True, text=True, check=True).stdout.strip())
        self.assertEqual(quill[quill.index("--worktree") + 1], "new-top-level")

    def test_retry_requires_a_proven_failure_and_reuses_the_same_task(self):
        self.assertEqual(self.atlas("wave", str(self.project), "--job", "FB-03").returncode, 0)
        self.assertEqual(self.atlas("wave", str(self.project), "--job", "FB-03", "--retry").returncode, 0)
        self.assertEqual(len(self.calls()), 1)
        self.env["FAKE_STATUS"] = "failed"
        result = self.atlas("wave", str(self.project), "--job", "FB-03", "--retry", "--json")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        first, second = self.calls()
        self.assertEqual(second[second.index("--task") + 1], "task_fb-03")
        self.assertEqual(second[second.index("--retry-of") + 1], "ctx_fb-03")
        self.assertNotEqual(first[first.index("--retry-request") + 1], second[second.index("--retry-request") + 1])

    def test_project_outside_git_repo_fails_clearly(self):
        with tempfile.TemporaryDirectory() as bare:
            proj = Path(bare) / "p"
            proj.mkdir()
            for name in ("BRIEF.md", "FISHBONE.json"):
                (proj / name).write_text((self.project / name).read_text(), encoding="utf-8")
            r = self.atlas("wave", str(proj))
            self.assertEqual(r.returncode, 2)
            self.assertIn("git init", r.stderr)

    def test_missing_order_is_reported_not_started(self):
        (self.project / "orders" / "FB-02.md").unlink()
        self.commit_plan()
        res = json.loads(self.atlas("wave", str(self.project), "--json").stdout)
        self.assertIn("FB-02", dict(res["skipped"]))
        self.assertNotIn("FB-02", {s["job"] for s in res["results"]})

    def test_wave_resolves_models_from_roles_and_forge_override(self):
        board = json.loads((self.project / "FISHBONE.json").read_text())
        board["jobs"][0]["agent"] = "antigravity"
        board["jobs"][1]["owner"] = "Scout"
        board["jobs"][2]["owner"] = "Gauge"
        (self.project / "FISHBONE.json").write_text(json.dumps(board))

        result = self.atlas("wave", str(self.project), "--dry-run", "--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        commands = json.loads(result.stdout)["commands"]
        self.assertEqual(
            {cmd[cmd.index("--task-title") + 1].split()[0]: (
                cmd[cmd.index("--agent") + 1], cmd[cmd.index("--model") + 1]
            ) for cmd in commands},
            {
                "FB-01": ("antigravity", "gemini-4-carbon-medium"),
                "FB-02": ("antigravity", "gemini-4-hydrogen-medium"),
                "FB-03": ("antigravity", "gemini-4-neon-high"),
            },
        )
        self.assertEqual(self.calls(), [])

    def test_atlas_worker_defaults_to_opus_medium(self):
        result = self.atlas("run", "Coordinate this job", "--workspace", str(self.repo),
                            "--worktree", f"path:{self.repo}", "--mode", "worker")
        self.assertEqual(result.returncode, 0, result.stderr)
        worker, = self.calls()
        self.assertEqual(worker[worker.index("--agent") + 1], "claude")
        self.assertEqual(worker[worker.index("--model") + 1], "claude-opus-5-5")
        self.assertEqual(worker[worker.index("--effort") + 1], "medium")

    def test_wave_gauge_review_of_gemini_override_uses_codex(self):
        board_path = self.project / "FISHBONE.json"
        board = json.loads(board_path.read_text())
        forge = board["jobs"][0]
        forge["agent"] = "antigravity"
        board["jobs"][2].update(owner="Gauge", needs={forge["id"]: "Review this delta."})
        board_path.write_text(json.dumps(board))
        started = self.atlas("wave", str(self.project), "--job", forge["id"])
        self.assertEqual(started.returncode, 0, started.stderr)

        (self.project / "artifacts").mkdir()
        (self.project / forge["outputs"][0]).write_text("Gemini-authored change", encoding="utf-8")
        (self.project / "handoffs").mkdir()
        (self.project / "handoffs" / "HANDOFF-FB-01.md").write_text(fill_handoff("FB-01", forge["outputs"]), encoding="utf-8")
        evidence = self.project / "verification" / "evidence" / "FB-01.md"
        evidence.parent.mkdir(parents=True)
        evidence.write_text("Check: pytest -q\nObserved: 3 passed\nResult: PASS\n", encoding="utf-8")
        self.env["FAKE_STATUS"] = "completed"
        closed = self.atlas("fishbone", "close", str(self.project), forge["id"])
        self.assertEqual(closed.returncode, 0, closed.stderr)

        review = self.atlas("wave", str(self.project), "--job", "FB-03", "--json")
        self.assertEqual(review.returncode, 0, review.stderr)
        builder, reviewer = self.calls()
        self.assertEqual(builder[builder.index("--model") + 1], "gemini-4-carbon-medium")
        self.assertEqual(reviewer[reviewer.index("--agent") + 1], "codex")
        self.assertNotIn("--model", reviewer)


if __name__ == "__main__":
    unittest.main()
