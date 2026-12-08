"""Stateful fake Orca plus a real-Git project rig for the reliable-delivery tests (PR 1a–PR 3).

The fake keeps its state in a JSON file (FAKE_STATE) and logs every call to FAKE_LOG as one JSON
file per call. `worker-start --worktree new-top-level` creates a real `git worktree`, so integration
runs against real commits. Tests change worker lifecycle by editing the state through `Rig.update`.
"""

import inspect
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fakebin import write_fake_script  # noqa: E402  (also sets ATLAS_NO_WATCH=1)

def lock_exclusive(lock):
    """Hold an exclusive lock on an open 'a+b' file until it is closed (POSIX flock / Windows msvcrt)."""
    try:
        import fcntl
    except ImportError:
        import msvcrt
        if lock.seek(0, 2) == 0:
            lock.write(b"\0")
            lock.flush()
        for _attempt in range(400):
            try:
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
                return
            except OSError:
                time.sleep(0.05)
        raise TimeoutError("fake state lock")
    fcntl.flock(lock.fileno(), fcntl.LOCK_EX)


KIT_ROOT = Path(__file__).resolve().parent.parent
ATLAS = [sys.executable, str(KIT_ROOT / "bin" / "atlas")]

FAKE_ORCA = r'''
import json, os, subprocess, sys, time
from pathlib import Path
from uuid import uuid4

args = sys.argv[1:]
top = args[0]
verb = args[1] if len(args) > 1 else ""
log_dir = Path(os.environ["FAKE_LOG"])
log_dir.mkdir(parents=True, exist_ok=True)
(log_dir / f"{time.time_ns()}-{uuid4().hex}.json").write_text(json.dumps(args), encoding="utf-8")
state_path = Path(os.environ["FAKE_STATE"])
lock = open(str(state_path) + ".lock", "a+b")
lock_exclusive(lock)
state = json.loads(state_path.read_text(encoding="utf-8"))

def flag(name, default=None):
    return args[args.index(name) + 1] if name in args else default

def save():
    state_path.write_text(json.dumps(state, indent=2), encoding="utf-8")

def respond(result, meta=True):
    out = {"ok": True, "result": result}
    if meta:
        out["_meta"] = {"runtimeId": state.get("runtime", "rt_local")}
    print(json.dumps(out))
    sys.exit(0)

def fail(code):
    print(json.dumps({"ok": False, "error": {"code": code}}))
    sys.exit(1)

def show(dispatch_id):
    d = state["dispatches"][dispatch_id]
    status = d["status"]
    outcome = {"completed": "succeeded", "failed": "failed", "stopped": "failed"}.get(status, "in_progress")
    result = {"dispatch": {"id": dispatch_id, "taskId": d["task"], "runId": d["run"], "status": status,
                           "assigneeHandle": d.get("handle")},
              "projection": {"outcome": outcome, "liveness": {"verdict": "live" if d["live"] else "exited"},
                             "provider": {"model": d.get("model")}}}
    if d.get("worktree_path"):
        result["worktreePath"] = d["worktree_path"]
        result["worktreeId"] = d["worktree_id"]
    return result

if top == "agent" and verb == "installed":
    if state.get("installed") is None:
        fail("agent_discovery_failed")
    respond({"agents": [{"id": a} for a in state["installed"]]})
if top == "terminal" and verb == "list":
    wt = flag("--worktree", "").removeprefix("id:")
    respond({"terminals": state.get("terminals", {}).get(wt, []), "truncated": False})
if top == "worktree" and verb == "rm":
    wt = flag("--worktree", "").removeprefix("id:")
    path = wt.split("::", 1)[1]
    subprocess.run(["git", "-C", state["repo"], "worktree", "remove", "--force", path], check=True)
    state.setdefault("removed", []).append(wt)
    save()
    respond({"removed": wt})
if top != "orchestration":
    fail(f"unexpected {args}")

if verb == "run-current":
    respond({"run": {"id": state["bound"]} if state.get("bound") else None})
if verb == "run-list":
    respond({"runs": [{"id": r} for r in state.get("runs", [])]})
if verb == "run-use":
    state["bound"] = flag("--id")
    save()
    respond({"run": {"id": state["bound"]}})
if verb == "run-create":
    state["bound"] = "run_live"
    state.setdefault("runs", []).append("run_live")
    save()
    respond({"run": {"id": "run_live"}})
if verb == "worker-start":
    request = flag("--retry-request")
    if request in state["requests"]:
        respond(state["requests"][request])
    if state.get("reject_next_start"):
        state["reject_next_start"] = False
        save()
        print(json.dumps({"ok": False, "error": {"code": "launch_failed", "data": {"effectsApplied": False}}}))
        sys.exit(1)
    run = flag("--run")
    n = len(state["dispatches"]) + 1
    dispatch = f"ctx_{n}"
    task = flag("--task")
    if not task:
        task = f"task_{n}"
        state["tasks"][task] = {"title": flag("--task-title"), "spec": Path(flag("--spec-file")).read_text(encoding="utf-8"),
                                "run": run, "dispatch": dispatch}
    else:
        state["tasks"][task]["dispatch"] = dispatch
    record = {"task": task, "run": run, "status": "dispatched", "live": True, "agent": flag("--agent"),
              "model": flag("--model"), "handle": f"term_{n}"}
    result = {"state": "ready", "dispatchId": dispatch, "taskId": task, "run": {"id": run}}
    if flag("--worktree") == "new-top-level":
        name = flag("--name")
        path = str(Path(state["root"]) / "wt" / name)
        subprocess.run(["git", "-C", flag("--repo").removeprefix("path:"), "worktree", "add", "-q", "-b", name,
                        path, flag("--base-branch")], check=True)
        record.update(worktree_path=path, worktree_id=f"repo::{path}")
        result.update(worktreePath=path, worktreeId=f"repo::{path}", branch=name)
    state["dispatches"][dispatch] = record
    state["requests"][request] = result
    save()
    respond(result)
if verb == "request-show":
    request = flag("--request")
    if request in state["requests"]:
        respond({"requestId": request, "state": "completed", "method": "orchestration.workerStart",
                 "receipt": state["requests"][request]})
    respond({"requestId": request, "state": "absent"})
if verb == "task-list":
    run = flag("--run")
    respond({"runId": run, "tasks": [{"id": t, "task_title": row["title"], "spec": row["spec"], "run_id": row["run"],
                                      "dispatch_id": row["dispatch"]}
                                     for t, row in state["tasks"].items() if row["run"] == run]})
if verb == "worker-list":
    run = flag("--run")
    respond({"scope": {"run": run}, "workers": [{"dispatchId": d, "taskId": r["task"], "runId": r["run"]}
                                                for d, r in state["dispatches"].items() if r["run"] == run],
             "page": {}})
if verb == "worker-show":
    dispatch = flag("--dispatch")
    if dispatch not in state["dispatches"]:
        fail("dispatch_not_found")
    respond(show(dispatch))
if verb == "worker-stop":
    run_json = Path(os.environ.get("FAKE_RUN_JSON", "/nonexistent"))
    state.setdefault("stop_saw_cancel", []).append(
        run_json.is_file() and "cancel" in json.loads(run_json.read_text()))
    d = state["dispatches"][flag("--dispatch")]
    d.update(status="stopped", live=False)
    save()
    respond({"stopped": flag("--dispatch")})
if verb == "send":
    if state.get("send_fails"):
        sys.exit(1)
    state.setdefault("sent", []).append({"to": flag("--to"), "subject": flag("--subject"), "type": flag("--type"),
                                         "request": flag("--retry-request")})
    save()
    respond({"messageId": f"msg_{len(state['sent'])}"})
if verb == "inbox":
    limit = int(flag("--limit", "100"))
    messages = [m for m in state.get("inbox", []) if m.get("run_id") == flag("--run")]
    now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    respond({"messages": [{"created_at": now, **m} for m in list(reversed(messages))[:limit]]})
if verb == "task-create":
    task = f"task_gate_{len(state['tasks']) + 1}"
    state["tasks"][task] = {"title": flag("--task-title"), "spec": flag("--spec"), "run": state.get("bound"),
                            "dispatch": None}
    save()
    respond({"task": {"id": task}})
if verb == "gate-create":
    gate = f"gate_{len(state.setdefault('gates', [])) + 1}"
    state["gates"].append({"id": gate, "task": flag("--task"), "question": flag("--question")})
    save()
    respond({"gate": {"id": gate}})
fail(f"unexpected {args}")
'''


def handoff_text(job, outputs):
    text = (KIT_ROOT / "templates" / "HANDOFF.md").read_text(encoding="utf-8")
    text = text.replace("`<FB-ID>`", f"`{job}`", 1).replace("`COMPLETE` | `BLOCKED`", "`COMPLETE`")
    text = text.replace("- `<artifacts/file>` — <one line>", "\n".join(f"- `{o}` — done" for o in outputs))
    return text.replace("<PASS + the decisive line of output>", "PASS — 3 passed")


def git(directory, *args):
    return subprocess.run(["git", "-C", str(directory), *args], check=True, capture_output=True,
                          text=True, encoding="utf-8").stdout.strip()


class Rig:
    """A temp repo with one project, a stateful fake Orca and helpers to play the workers."""

    def __init__(self, board, route="Focused", slug="2026-12-05-import", risk="high"):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve()
        self.repo = self.root / "repo"
        self.repo.mkdir()
        git(self.repo, "init", "-q", "-b", "main")
        git(self.repo, "config", "user.name", "tester")
        git(self.repo, "config", "user.email", "t@example.invalid")
        self.board = board
        self.project = self.repo / "projects" / slug
        (self.project / "orders").mkdir(parents=True)
        acs = sorted({ac for job in board["jobs"] for ac in job["ac"]})
        brief = [f"# Project Record (`BRIEF.md`)", "", f"- **Active Route:** `{route}`",
                 *([f"- **Risk:** `{risk}`"] if risk else []), "",
                 "## 3. Definition of Done (Acceptance Criteria)"] + [f"- [ ] `{ac}:` works" for ac in acs]
        (self.project / "BRIEF.md").write_text("\n".join(brief) + "\n", encoding="utf-8")
        (self.project / "FISHBONE.json").write_text(json.dumps(board, indent=2), encoding="utf-8")
        for job in board["jobs"]:
            (self.project / "orders" / f"{job['id']}.md").write_text(f"order {job['id']}", encoding="utf-8")
        (self.repo / ".gitignore").write_text(".atlas/\n", encoding="utf-8")
        self.commit("plan")
        self.home = self.root / "home"
        self.home.mkdir()
        self.state_path = self.root / "fake-state.json"
        self.log = self.root / "fake-log"
        self.state_path.write_text(json.dumps({
            "root": str(self.root), "repo": str(self.repo), "bound": None, "runs": [], "runtime": "rt_local",
            "tasks": {}, "dispatches": {}, "requests": {}, "installed": ["codex", "antigravity", "claude"],
        }), encoding="utf-8")
        fake = write_fake_script(self.root / "fakebin", "orca", "#!" + sys.executable + "\nimport time\n"
                                 + inspect.getsource(lock_exclusive) + FAKE_ORCA)
        # Trace every git call; log remote subcommands and gh, and never let them run.
        self.git_trace = self.root / "git-trace.jsonl"
        self.remote_log = self.root / "remote.jsonl"
        tracer = (
            "#!" + sys.executable + "\nimport json, os, sys\n"
            f"TRACE, REMOTE, REAL = {str(self.git_trace)!r}, {str(self.remote_log)!r}, {shutil.which('git')!r}\n"
            "args = sys.argv[1:]\n"
            "open(TRACE, 'a').write(json.dumps(args) + '\\n')\n"
            "if os.path.basename(sys.argv[0]) == 'gh' or set(args) & {'push', 'fetch', 'pull', 'remote'}:\n"
            "    open(REMOTE, 'a').write(json.dumps(sys.argv) + '\\n'); sys.exit(1)\n"
            "os.execv(REAL, [REAL, *args])\n")
        write_fake_script(self.root / "pathbin", "git", tracer)
        write_fake_script(self.root / "pathbin", "gh", tracer)
        self.env = {**os.environ, "ORCA_CLI_COMMAND": str(fake), "FAKE_STATE": str(self.state_path),
                    "FAKE_LOG": str(self.log), "HOME": str(self.home), "ATLAS_NO_WATCH": "1",
                    "ATLAS_SKILL_DIR": str(self.root / "no-skill"), "PYTHONDONTWRITEBYTECODE": "1",
                    "PATH": f"{self.root / 'pathbin'}{os.pathsep}{os.environ['PATH']}",
                    "FAKE_RUN_JSON": str(self.project / ".atlas" / "run.json")}

    def close(self):
        self.tmp.cleanup()

    # ---- CLI and fake state
    def atlas(self, *args, env=None, timeout=60):
        return subprocess.run(ATLAS + [str(a) for a in args], capture_output=True, text=True,
                              env={**self.env, **(env or {})}, timeout=timeout)

    def json(self, *args, env=None):
        result = self.atlas(*args, env=env)
        try:
            return result, json.loads(result.stdout)
        except ValueError:
            raise AssertionError(f"no JSON from {args}: {result.stdout}\n{result.stderr}")

    def state(self):
        return json.loads(self.state_path.read_text(encoding="utf-8"))

    def update(self, fn):
        with open(str(self.state_path) + ".lock", "a+b") as lock:
            lock_exclusive(lock)
            state = self.state()
            fn(state)
            self.state_path.write_text(json.dumps(state, indent=2), encoding="utf-8")

    def git_calls(self):
        if not self.git_trace.exists():
            return []
        return [json.loads(line) for line in self.git_trace.read_text().splitlines()]

    def remote_calls(self):
        return self.remote_log.read_text().splitlines() if self.remote_log.exists() else []

    def calls(self, verb=None):
        if not self.log.is_dir():
            return []
        rows = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(self.log.glob("*.json"))]
        return [row for row in rows if verb is None or row[1:2] == [verb] or row[:2] == verb.split()]

    def ledger(self):
        path = self.project / ".atlas" / "wave.json"
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}

    def run_state(self):
        path = self.project / ".atlas" / "run.json"
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}

    def set_dispatch(self, dispatch, status, live=None):
        def change(state):
            state["dispatches"][dispatch]["status"] = status
            state["dispatches"][dispatch]["live"] = (status == "dispatched") if live is None else live
        self.update(change)

    # ---- Git and worker simulation
    def commit(self, message, directory=None, paths=None):
        directory = directory or self.repo
        git(directory, "add", *(paths or ["-A"]))
        git(directory, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", message)
        return git(directory, "rev-parse", "HEAD")

    def head(self):
        return git(self.repo, "rev-parse", "HEAD")

    def job(self, ident):
        return next(job for job in self.board["jobs"] if job["id"] == ident)

    def work(self, ident, commit=True, status="completed", live=False, content=None):
        """Play the worker: write outputs, handoff and evidence where Orca placed it, then settle."""
        entry = self.ledger()[ident]
        tree = Path(entry["worktree_path"]) if entry.get("isolated") else self.repo
        project = tree / self.project.relative_to(self.repo)
        job = self.job(ident)
        for out in job["outputs"]:
            path = (tree / out.removeprefix("repo:")) if out.startswith("repo:") else project / out
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content or f"{ident} output", encoding="utf-8")
        (project / "handoffs").mkdir(parents=True, exist_ok=True)
        (project / "handoffs" / f"HANDOFF-{ident}.md").write_text(handoff_text(ident, job["outputs"]), encoding="utf-8")
        evidence = project / "verification" / "evidence" / f"{ident}.md"
        evidence.parent.mkdir(parents=True, exist_ok=True)
        evidence.write_text(f"Check: {job['check']}\nObserved: 3 passed at {time.time_ns()}\nResult: PASS\n",
                            encoding="utf-8")
        if commit and entry.get("isolated"):
            self.commit(ident, tree)
        self.set_dispatch(entry["dispatch"], status, live)

    def finish_outcome(self):
        """Play Atlas assembling the candidate: deliverable, outcome evidence, commit, finish."""
        final = self.project / "FINAL_DELIVERABLE" / "result.md"
        final.parent.mkdir(parents=True, exist_ok=True)
        final.write_text("assembled", encoding="utf-8")
        evidence = self.project / "verification" / "evidence" / "FISHBONE-OUTCOME.md"
        evidence.parent.mkdir(parents=True, exist_ok=True)
        evidence.write_text(f"Check: {self.board['outcome_check']}\nObserved: works at {time.time_ns()}\nResult: PASS\n",
                            encoding="utf-8")
        self.commit("candidate")
        result = self.atlas("fishbone", "finish", self.project)
        assert result.returncode == 0, result.stdout + result.stderr
        return self.head()

    def snapshot(self):
        """Hash every file under the repo (worktrees included) plus Git refs, index and worktree list."""
        import hashlib
        files = {}
        for path in sorted(self.root.rglob("*")):
            if path.is_file() and self.log not in path.parents and path.name not in {"fake-state.json", "git-trace.jsonl",
                                                                                   "fake-state.json.lock"}:
                files[str(path.relative_to(self.root))] = hashlib.sha256(path.read_bytes()).hexdigest()
        return {"files": files, "refs": git(self.repo, "for-each-ref"), "index": git(self.repo, "ls-files", "-s"),
                "worktrees": git(self.repo, "worktree", "list", "--porcelain")}


def forge(ident, needs=None, outputs=None, owner="Forge", ac="AC-01", **extra):
    return {"id": ident, "title": f"Build part {ident}", "owner": owner, "needs": needs or {}, "ac": [ac],
            "outputs": outputs or [f"artifacts/{ident.lower()}.md"], "check": f"check {ident}", **extra}


def board(*jobs):
    return {"outcome": "Import flow works.", "outcome_check": "Upload the sample.", "open_contracts": [],
            "jobs": list(jobs)}
