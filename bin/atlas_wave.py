"""`atlas wave`: start every READY Fishbone job as a fresh native Orca worker, in parallel (RULES R-05..R-07)."""

import hashlib
import json
import re
import socket
import subprocess
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

import atlas_bots as bots
import atlas_fishbone as fishbone
import atlas_handoff_fix as handoff_fix
import atlas_vendors
from atlas_io import atomic_write_text, fault, file_lock

MAX_WAVE = 4
LEDGER = ".atlas/wave.json"
# Run-level state (phase, cancel, wakes, watcher, delivery). Guarded by the LEDGER lock; never lock it separately.
RUN_STATE = ".atlas/run.json"
REVIEW_PREFIXES = ("REVIEW-", "PLAN-", "DIAGNOSE-")


def read_run(project):
    path = project / RUN_STATE
    data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    if not isinstance(data, dict):
        raise ValueError(f"Invalid run state: {path}")
    return data


def write_run(project, data):
    """Caller must hold file_lock(project / LEDGER)."""
    atomic_write_text(project / RUN_STATE, json.dumps(data, indent=2) + "\n")


def update_run(project, updater):
    """Lock the ledger, apply updater(run) in place, save, and return the run state."""
    with file_lock(project / LEDGER):
        run = read_run(project)
        updater(run)
        write_run(project, run)
        return run


def halt_status(project):
    """Return a terminal status without touching Orca or writing files, or None to proceed."""
    try:
        run = read_run(project)
    except (OSError, ValueError):
        return None
    if run.get("delivery"):
        return {"status": "delivered", "candidate": run["delivery"].get("candidate")}
    if run.get("cancel"):
        return {"status": "canceled", "at": run["cancel"].get("at"), "reason": run["cancel"].get("reason")}
    return None


def is_active(entry):
    """An attempt that may still produce effects: live and in progress, or launch not yet settled."""
    if entry.get("state") == "not_started":
        return False
    if not entry.get("dispatch"):
        return entry.get("state") in {"intent", "starting", "ready", "outcome_unknown"}
    return entry.get("outcome") == "in_progress" and entry.get("liveness") == "live"


def is_settled(entry):
    return entry.get("liveness") == "exited" or (
        entry.get("dispatch_status") == "completed" and entry.get("outcome") == "succeeded")


def model_vendor(agent, model=None):
    """Return the model vendor from the model ID first, falling back to agent."""
    m = (model or "").strip().lower()
    if m:
        if m.startswith(("gpt-", "o1", "o3", "o4")) or "codex" in m:
            return "openai"
        if m.startswith("claude-") or m in {"sonnet", "opus", "haiku"} or "claude" in m:
            return "anthropic"
        if m.startswith("gemini-") or "gemini" in m:
            return "google"
    a = (agent or "").strip().lower()
    if a == "codex":
        return "openai"
    if a == "claude":
        return "anthropic"
    if a in {"antigravity", "gemini"}:
        return "google"
    return a or "unknown"


def classify(entry):
    """P1b-R1 attempt class from the latest observation recorded on the ledger entry."""
    if entry.get("state") == "not_started":
        return "not_started"
    if is_active(entry):
        return "active"
    if entry.get("liveness") == "exited":
        return "exited"
    if entry.get("liveness") == "live":
        if entry.get("dispatch_status") == "completed" and entry.get("outcome") == "succeeded":
            return "done_retained"
        if entry.get("dispatch_status") in {"failed", "stopped"} or entry.get("outcome") == "failed":
            return "failed_live"
    return "unresolved"


def _active_attempts(jobs, started, retries):
    """Count attempts that hold a slot toward MAX_WAVE: active or unresolved (R5, P1b-R1).

    A failed worker whose terminal is still open holds no slot (it can do no more work) but is never
    retried until it exits.
    """
    count = 0
    for ident, entry in started.items():
        if ident in retries:
            continue
        row = jobs.get(ident)
        if row and row["status"] == "VERIFIED":
            continue
        if not row and not ident.startswith(REVIEW_PREFIXES):
            continue
        if classify(entry) in {"active", "unresolved"}:
            count += 1
    return count


def order_digest(project, job):
    path = project / "orders" / f"{job}.md"
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None


def retry_counts(project, job, entry):
    """Counters keyed to the order digest: a re-cut order (new digest) resets them (P1b-R3)."""
    if entry.get("order_digest") != order_digest(project, job):
        return 0, 0
    return entry.get("launch_retries", 0), entry.get("check_failures", 0)


AGENT_VENDORS = fishbone.AGENT_VENDORS
REVIEWER_ORDER = ("claude", "codex", "antigravity")
GATE_OPTIONS = ("Install or enable another vendor CLI", "Accept review by {vendor} (same as an author)",
                "Skip final review for this run")


def installed_agents(orca):
    """P3-R1: agent ids Orca reports installed, limited to the four known ones; None if discovery fails."""
    try:
        out = subprocess.run([orca, "agent", "installed", "--environment", "local", "--json"],
                             capture_output=True, text=True, encoding="utf-8", errors="replace")
        receipt = decode_receipt(out.stdout)
        if out.returncode != 0 or receipt.get("ok") is not True:
            return None
        return {row["id"] for row in receipt["result"]["agents"] if row.get("id") in AGENT_VENDORS}
    except (OSError, KeyError, TypeError, AttributeError):
        return None


def reviewer_order(kit_root):
    """Fallback reviewers for planning and live launch: listed agents first, then the other known ones."""
    return list(dict.fromkeys([*atlas_vendors.load_fallback(kit_root), *REVIEWER_ORDER]))


def plan_vendors(kit_root, installed, jobs=None):
    """P3-R1: reserve one vendor for review at planning time. No model is launched to probe.

    `jobs` are the board's jobs; without them every author role is assumed to write.
    """
    profiles = bots.load_all_bots(kit_root, include_optional=True)
    tier = bots.load_models(kit_root).get("tiers", {}).get("review-xvendor", {})
    # codex runs without --model, so it needs no tier entry.
    usable = {agent for agent in AGENT_VENDORS if agent == "codex" or tier.get(agent)}
    pool = usable & installed if installed is not None else usable
    vendors = {AGENT_VENDORS[agent] for agent in pool}
    authors = {role: prof.get("agent") or "antigravity" for role, prof in sorted(profiles.items())
               if role not in {"gauge", "atlas"}}
    planned, pinned = list(authors.values()), set()
    if jobs is not None:
        writers = [(str(job.get("owner", "")).strip().lower(), job.get("agent")) for job in jobs]
        writers = [(role, agent) for role, agent in writers if role not in {"gauge", "atlas"}]
        planned = [agent or authors.get(role) or "antigravity" for role, agent in writers]
        pinned = {model_vendor(agent) for _role, agent in writers if agent}
        # Record only the roles on the board: lint holds the reviewer against every recorded author.
        shown = {role: authors[role] for role, agent in writers if not agent and role in authors}
        for role, agent in writers:
            if agent:
                shown.setdefault(role, agent)
        authors = shown
    author_vendors = {model_vendor(agent) for agent in planned}
    gauge = (profiles.get("gauge") or {}).get("agent") or "antigravity"

    def pick(agent):
        return {"agent": agent, "model": tier.get(agent), "vendor": AGENT_VENDORS[agent]}

    def first(vendor):
        return next(agent for agent in (*REVIEWER_ORDER, "gemini") if agent in pool and AGENT_VENDORS[agent] == vendor)

    reviewer = None
    if gauge in pool and AGENT_VENDORS[gauge] not in author_vendors:
        reviewer = pick(gauge)
    else:
        # The other installed agents still beat asking the owner.
        order = reviewer_order(kit_root)
        spare = atlas_vendors.next_review_agent(order, author_vendors, set(order) - pool,
                                                lambda agent: model_vendor(agent, tier.get(agent)))
        if spare:
            reviewer = pick(spare)
        elif len(vendors) == 2 and AGENT_VENDORS.get(gauge) in vendors - pinned:
            builder = first(next(v for v in vendors if v != AGENT_VENDORS[gauge]))
            authors = {role: builder for role in authors}
            reviewer = pick(first(AGENT_VENDORS[gauge]))
    plan = {"reviewer": reviewer, "authors": authors, "available": sorted(vendors)}
    if installed is None:
        plan["discovery"] = "unavailable"
    return plan


def ensure_reviewer_gate(project, orca, question, vendor):
    """P3-R2: one owner gate per run. Request ids are saved before each call and reused on replay."""
    def claim(run):
        gate = run.setdefault("reviewer_gate", {})
        gate.setdefault("task_request", str(uuid4()))
        gate.setdefault("gate_request", str(uuid4()))
        gate.setdefault("question", question)
        gate.setdefault("vendor", vendor)

    gate = update_run(project, claim)["reviewer_gate"]
    if gate.get("gate_id"):
        return gate
    if not gate.get("task_id"):
        task = read_orca(orca, "task-create", "--spec", f"Atlas reviewer availability for {project.name}",
                         "--task-title", f"atlas: reviewer gate {project.name}",
                         "--retry-request", gate["task_request"])
        task_id = (task.get("task") or {}).get("id") or task.get("taskId")
        if not task_id:
            raise ValueError("task-create returned no task id")
        gate = update_run(project, lambda run: run["reviewer_gate"].update(task_id=task_id))["reviewer_gate"]
    options = [option.format(vendor=gate["vendor"]) for option in GATE_OPTIONS]
    created = read_orca(orca, "gate-create", "--task", gate["task_id"], "--question", gate["question"],
                        "--options", json.dumps(options), "--retry-request", gate["gate_request"])
    gate_id = (created.get("gate") or {}).get("id") or created.get("gateId")
    return update_run(project, lambda run: run["reviewer_gate"].update(gate_id=gate_id))["reviewer_gate"]


def _select_reviewer(prof, models, author_vendors, reserved=None):
    """Pick the first reviewer (agent, model) whose vendor is outside author_vendors (R6).

    A reviewer reserved by `atlas plan-vendors` wins while it stays independent, or when the owner
    accepted a same-vendor review at the reviewer gate.
    """
    if reserved and reserved.get("agent") and (
            reserved.get("accepted_same_vendor")
            or model_vendor(reserved["agent"], reserved.get("model")) not in author_vendors):
        return reserved["agent"], reserved.get("model")
    tier = prof.get("model") or "review-xvendor"
    default_agent = prof.get("agent") or "antigravity"
    default_model = (
        bots.resolve_model(models, tier, default_agent)
        if default_agent in {"antigravity", "claude"}
        else None
    )
    candidates = [(default_agent, default_model)]
    if default_agent != "codex":
        candidates.append(("codex", None))
    claude_model = bots.resolve_model(models, tier, "claude")
    if default_agent != "claude" and claude_model:
        candidates.append(("claude", claude_model))
    for cand_agent, cand_model in candidates:
        if model_vendor(cand_agent, cand_model) not in author_vendors:
            return cand_agent, cand_model
    return None, None


def plan_wave(project: Path, kit_root: Path, only=None, started=None, retries=None):
    """Return (starts, skipped). Pure planning; no Orca calls."""
    state = fishbone.inspect(project)
    profiles = bots.load_all_bots(kit_root, include_optional=True)
    models = bots.load_models(kit_root)
    jobs = {job["id"]: job for job in state["jobs"]}
    started = started if started is not None else read_ledger(project / LEDGER)
    retries = retries or set()
    vendors = fishbone.vendor_plan(project) or {}
    author_agents = vendors.get("authors") or {}
    active_count = _active_attempts(jobs, started, retries)
    budget = max(0, MAX_WAVE - active_count)
    starts, skipped = [], []
    for job in state["jobs"]:
        ident = job["id"]
        if only and ident not in only:
            continue
        role = str(job.get("owner", "")).strip().lower()
        if job.get("requires"):
            skipped.append((ident, "unsupported authorization requirements in native wave"))
        elif job["status"] not in {"READY", "STALE"}:
            skipped.append((ident, job["status"]))
        elif role == "atlas":
            skipped.append((ident, "owned by Atlas; do it in-session"))
        elif ident in started and ident not in retries:
            skipped.append((ident, f"recorded attempt ({started[ident].get('dispatch') or 'unresolved identity'})"))
        elif not (project / "orders" / f"{ident}.md").is_file():
            skipped.append((ident, f"missing orders/{ident}.md (write it from templates/WORK-ORDER.md)"))
        elif role not in profiles:
            skipped.append((ident, f"unknown role '{role}'"))
        else:
            prof = profiles[role]
            agent = job.get("agent") or author_agents.get(role) or prof.get("agent") or "antigravity"
            model = None
            if role == "gauge" and not job.get("agent") and job.get("needs"):
                author_vendors = set()
                for need in job["needs"]:
                    need_entry = started.get(need) or {}
                    need_job = jobs.get(need) or {}
                    need_role = str(need_job.get("owner", "")).strip().lower()
                    need_prof = profiles.get(need_role) or {}
                    need_agent = (need_entry.get("agent") or need_job.get("agent") or author_agents.get(need_role)
                                  or need_prof.get("agent"))
                    need_model = need_entry.get("model")
                    if not need_model and need_agent in {"antigravity", "claude"}:
                        need_model = bots.resolve_model(models, need_prof.get("model") or "balanced", need_agent)
                    author_vendors.add(model_vendor(need_agent, need_model))
                picked_agent, picked_model = _select_reviewer(prof, models, author_vendors, vendors.get("reviewer"))
                if not picked_agent:
                    vendors_str = ", ".join(sorted(author_vendors))
                    skipped.append((ident, f"no independent reviewer vendor (authors: {vendors_str}); create an owner gate"))
                    continue
                agent, model = picked_agent, picked_model
            elif agent in {"antigravity", "claude"}:
                tier = prof.get("model") or "balanced"
                model = bots.resolve_model(models, tier, agent)
                if agent == "antigravity" and not model:
                    raise ValueError(f"{ident}: model tier '{tier}' is not mapped for agent '{agent}' in models.yaml")
            if len(starts) >= budget:
                skipped.append((ident, f"active concurrency limit ({MAX_WAVE}) reached"))
                continue
            starts.append({"job": ident, "role": role, "agent": agent, "model": model})
    repo = repo_root(project)
    # P2-R1: a writer shares the checkout only when no other writer may still change it.
    busy = any(
        ident in jobs and jobs[ident]["status"] != "VERIFIED" and ident not in retries
        and is_writer(jobs[ident]["owner"]) and (
            classify(entry) in {"active", "failed_live", "unresolved"}
            or entry.get("isolated") and (entry.get("integration") or {}).get("state") != "closed")
        for ident, entry in started.items()
    )
    isolate = busy or sum(s["role"] == "forge" for s in starts) > 1
    for start in starts:
        job = start["job"]
        if isolate and is_writer(start["role"]):
            # The first Git worktree is the registered repo, even in a linked checkout.
            raw_main = git(repo, "worktree", "list", "--porcelain", "-z").split("\0", 1)[0].removeprefix("worktree ")
            main = str(Path(raw_main).resolve())
            # Pin the base to the exact commit: a branch can move between launch and merge.
            try:
                base_sha = base = git(repo, "rev-parse", "HEAD")
            except subprocess.CalledProcessError:  # no commit yet: run_wave refuses before launch
                base_sha, base = None, git(repo, "symbolic-ref", "--short", "HEAD")
            start["isolated"] = True
            start["base_sha"] = base_sha
            start["worktree"] = ["--worktree", "new-top-level", "--repo", f"path:{main}",
                                 "--base-branch", base, "--name", job.lower()]
        else:
            start["isolated"] = False
            try:  # the shared job's commits are the ones after this that carry its Atlas-Job trailer
                start["base_sha"] = git(repo, "rev-parse", "--verify", "-q", "HEAD")
            except subprocess.CalledProcessError:
                start["base_sha"] = None
            start["worktree"] = ["--worktree", f"path:{repo}"]
    return starts, skipped


WRITER_ROLES = {"forge", "quill", "scout"}


def is_writer(role):
    return str(role or "").strip().lower() in WRITER_ROLES


def git(directory, *args):
    return subprocess.run(
        ["git", "-C", str(directory), *args],
        capture_output=True, text=True, encoding="utf-8", errors="replace", check=True,
    ).stdout.rstrip("\n")


def repo_root(project):
    try:
        return Path(git(project, "rev-parse", "--show-toplevel")).resolve()
    except (OSError, subprocess.CalledProcessError) as error:
        raise ValueError(f"{project} is not inside a git repo; run `git init` in the target repo first") from error


def read_ledger(path):
    entries = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    if not isinstance(entries, dict) or any(not isinstance(entry, dict) for entry in entries.values()):
        raise ValueError(f"Invalid wave ledger: {path}")
    return entries


def orca_command(orca, verb, *args):
    return [orca, "orchestration", verb, "--environment", "local", "--json", "--full", *args]


def read_orca(orca, verb, *args):
    result = subprocess.run(
        orca_command(orca, verb, *args),
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    receipt = decode_receipt(result.stdout)
    if result.returncode == 0 and receipt.get("ok") is True and isinstance(receipt.get("result"), dict):
        return receipt["result"]
    code = (receipt.get("error") or {}).get("code") or result.stderr.strip() or "missing JSON receipt"
    raise ValueError(f"{verb}: {code}")


def read_orca_full(orca, verb, *args):
    """Like read_orca, but return the whole receipt so callers can read `_meta`."""
    result = subprocess.run(
        orca_command(orca, verb, *args),
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    receipt = decode_receipt(result.stdout)
    if result.returncode == 0 and receipt.get("ok") is True and isinstance(receipt.get("result"), dict):
        return receipt
    code = (receipt.get("error") or {}).get("code") or result.stderr.strip() or "missing JSON receipt"
    raise ValueError(f"{verb}: {code}")


def run_listed(orca, run_id):
    """True when run-list (all pages) names run_id."""
    args, seen = [], set()
    while True:
        page = read_orca(orca, "run-list", *args)
        if any(isinstance(row, dict) and row.get("id") == run_id for row in page.get("runs") or []):
            return True
        cursor = page.get("nextCursor") or (page.get("page") or {}).get("nextCursor")
        if not cursor or cursor in seen:
            return False
        seen.add(cursor)
        args = ["--cursor", cursor]


def reattach_run(orca, project, entries, recorded_run):
    """Bind the recorded run when it is safe (same Orca runtime and host); return (bound, blocker)."""
    receipt = read_orca_full(orca, "run-current")
    bound = (receipt["result"].get("run") or {}).get("id")
    runtime = (receipt.get("_meta") or {}).get("runtimeId")
    if not recorded_run or recorded_run == bound:
        return bound, runtime, None
    hosts = {(e.get("host") or {}).get("runtime") for e in entries.values() if (e.get("host") or {}).get("runtime")}
    names = {(e.get("host") or {}).get("hostname") for e in entries.values() if (e.get("host") or {}).get("hostname")}
    manual = f"bind the recorded run with `orca orchestration run-use --id {recorded_run}`"
    if hosts and (not runtime or hosts != {runtime}) or names and names != {socket.gethostname()}:
        return bound, runtime, (f"recorded run {recorded_run} belongs to runtime {', '.join(sorted(map(str, hosts)))} "
                                f"on {', '.join(sorted(names))}; this is runtime {runtime} on {socket.gethostname()}")
    try:
        if not run_listed(orca, recorded_run):
            return bound, runtime, f"recorded run {recorded_run} is not in run-list; {manual}"
        read_orca(orca, "run-use", "--id", recorded_run)
    except ValueError as error:
        return bound, runtime, f"{manual} ({error})"
    run = read_run(project)
    run.setdefault("reattach", []).append({"from": bound, "to": recorded_run})
    write_run(project, run)
    return recorded_run, runtime, None


def decode_receipt(output):
    try:
        receipt = json.loads(output)
    except ValueError:
        return {}
    return receipt if isinstance(receipt, dict) else {}


def command(orca, project, start, entry=None, item=None):
    entry = entry or {}
    worktree = list(start["worktree"])
    if "--name" in worktree and entry.get("request_id"):
        index = worktree.index("--name") + 1
        worktree[index] = f"{start['job'].lower()}-{entry['request_id'][:8]}"
    cmd = [orca, "orchestration", "worker-start", "--environment", "local", "--json",
           "--agent", start["agent"], *worktree]
    previous = entry.get("retry_of")
    if previous:
        cmd += ["--task", entry["task_id"], "--retry-of", previous]
    else:
        cmd += ["--spec-file", str(project / (entry.get("spec_path") or f"orders/{start['job']}.md")),
                "--task-title", entry.get("title") or start["job"]]
    if entry:
        cmd += ["--run", entry["run_id"], "--retry-request", entry["request_id"], "--full"]
    if start.get("model"):
        cmd += ["--model", start["model"]]
    if item is not None:
        cmd += ["--item", str(item)]
    return cmd


def start_identity(result):
    return {
        "run_id": result.get("runId") or (result.get("run") or {}).get("id"),
        "task_id": result.get("taskId"),
        "dispatch": result.get("dispatchId"),
    }


def list_workers(orca, run):
    workers, cursors = [], set()
    args = ["--run", run]
    while True:
        page = read_orca(orca, "worker-list", *args)
        if (page.get("scope") or {}).get("run") != run or not isinstance(page.get("workers"), list):
            raise ValueError(f"worker-list did not identify run {run}")
        workers.extend(page["workers"])
        cursor = (page.get("page") or {}).get("nextCursor")
        if not cursor:
            return workers
        if cursor in cursors:
            raise ValueError(f"worker-list repeated a page for {run}")
        cursors.add(cursor)
        args = ["--run", run, "--cursor", cursor]


def _extract_worktree_path(payload):
    """Extract a local worktree path from Orca worker-start or worker-show payloads."""
    if not isinstance(payload, dict):
        return None
    wt_info = payload.get("worktree") if isinstance(payload.get("worktree"), dict) else {}
    for direct in (payload.get("worktreePath"), wt_info.get("path")):
        if isinstance(direct, str) and direct.strip():
            return direct.strip()
    worker = payload.get("worker") if isinstance(payload.get("worker"), dict) else {}
    projection = payload.get("projection") if isinstance(payload.get("projection"), dict) else {}
    workspace = projection.get("workspace") if isinstance(projection.get("workspace"), dict) else {}
    term_res = payload.get("terminalResource") if isinstance(payload.get("terminalResource"), dict) else {}
    for wt_id in (
        payload.get("worktreeId"),
        worker.get("worktreeId"),
        workspace.get("id"),
        term_res.get("worktreeId"),
    ):
        if isinstance(wt_id, str) and "::" in wt_id:
            candidate = wt_id.split("::", 1)[1].strip()
            if candidate and not candidate.startswith("workspace:"):
                return candidate
    return None


def _native_worktree_id(payload):
    return (payload.get("worktreeId") or (payload.get("worker") or {}).get("worktreeId")
            or ((payload.get("projection") or {}).get("workspace") or {}).get("id")
            or (payload.get("terminalResource") or {}).get("worktreeId"))


def _start_time(native):
    return native.get("dispatchedAt") or native.get("createdAt") or ""


def _report_path(project, entry):
    return fishbone.local_path(project, entry["report"]) if entry.get("report") else None


def _record_report(project, entry, dispatch):
    """A3: pin what a retired or failed attempt left behind (None: no report); the first record wins.

    Only for bytes that cannot be a successor's. Such a record never authorizes an approval.
    """
    report = _report_path(project, entry)
    hashes = dict(entry.get("report_sha256") or {})
    if report and dispatch not in hashes:
        hashes[dispatch] = hashlib.sha256(report.read_bytes()).hexdigest() if report.is_file() else None
        entry["report_sha256"] = hashes


def retire_attempt(project, entry):
    """Retire a finished attempt so the next launch is a new task, keeping its lineage and report hash."""
    dispatch = entry.pop("dispatch")
    _record_report(project, entry, dispatch)
    entry["previous_dispatches"] = [*entry.get("previous_dispatches", []), dispatch]


def find_completion(orca, run, dispatch, task, assignee, report):
    """The attempt's own succeeded worker_done for this report, or None."""
    # P3-R4: inbox has no cursor, so widen the window until the completion shows up.
    for limit in (100, 200, 400, 800, 1600):
        messages = read_orca(orca, "inbox", "--run", run, "--limit", str(limit)).get("messages", [])
        for message in messages:
            if (message.get("type") != "worker_done" or message.get("run_id") != run
                    or not assignee or message.get("from_handle") != assignee):
                continue
            payload = decode_receipt(message.get("payload") or "{}")
            if (payload.get("dispatchId"), payload.get("taskId"), payload.get("outcome"),
                    payload.get("reportPath")) == (dispatch, task, "succeeded", str(report)):
                return message
        if len(messages) < limit:
            return None
    return None


def _bind_report(orca, project, entry, run, dispatch, task, assignee):
    """A3: pin the report bytes this attempt's worker_done names; refuse ones visibly written later."""
    report = _report_path(project, entry)
    if not report or dispatch in (entry.get("report_message") or {}):
        return
    message = find_completion(orca, run, dispatch, task, assignee, report)
    if not message or not report.is_file():
        return
    try:
        sent = datetime.fromisoformat(str(message.get("created_at")).replace("Z", "+00:00"))
    except ValueError:
        return
    sent = sent if sent.tzinfo else sent.replace(tzinfo=timezone.utc)
    data = report.read_bytes()
    # Orca stamps messages to the second.
    if report.stat().st_mtime >= sent.timestamp() + 1:
        return
    entry["report_message"] = {**(entry.get("report_message") or {}), dispatch: message["id"]}
    entry["report_sha256"] = {**(entry.get("report_sha256") or {}), dispatch: hashlib.sha256(data).hexdigest()}


def settle_report(orca, project, entry, native):
    """Handle a successful attempt's worker_done, once. The only place a report is bound to a verdict."""
    if (native["dispatch_status"], native["outcome"]) != ("completed", "succeeded"):
        return
    if entry.get("report_settled") == native["dispatch"]:
        return
    _bind_report(orca, project, entry, native["run_id"], native["dispatch"], native["task_id"], native.get("assignee"))
    entry["report_settled"] = native["dispatch"]


def recover_dispatch(orca, project, job, entry):
    """Resolve an attempt using bound IDs or the unique native task title."""
    run, task, dispatch = (entry.get(field) for field in ("run_id", "task_id", "dispatch"))
    previous = entry.get("retry_of")
    request = entry.get("request_id")
    title = entry.get("title")
    request_state = "unavailable"
    if not dispatch and request:
        try:
            lookup = read_orca(orca, "request-show", "--request", request)
        except ValueError:
            lookup = {}
        if lookup:
            request_state = lookup.get("state")
            if lookup.get("requestId") != request or lookup.get("method") not in (None, "orchestration.workerStart"):
                raise ValueError(f"request identity mismatch for {request}")
            receipt = lookup.get("receipt") or {}
            identity = start_identity(receipt)
            if (identity["run_id"] and identity["run_id"] != run
                    or task and identity["task_id"] and identity["task_id"] != task):
                raise ValueError(f"request {request} names a different run or task")
            task = task or identity["task_id"]
            dispatch = identity["dispatch"] or (receipt.get("accepted") or {}).get("dispatchId")
    if not dispatch and not title and not task:
        raise ValueError("legacy receipt has no dispatch identity; inspect native receipts before proceeding")

    # A v1 ledger only knew the dispatch ID. Recover its exact run/task and verify the original spec.
    observation = None
    if dispatch:
        observation = read_orca(orca, "worker-show", "--dispatch", dispatch)
        native = observation.get("dispatch") or {}
        if (native.get("id") != dispatch or not native.get("runId") or not native.get("taskId")
                or run and run != native["runId"] or task and task != native["taskId"]):
            raise ValueError(f"dispatch {dispatch} does not match the recorded run/task")
        run, task = native["runId"], native["taskId"]
    listing = read_orca(orca, "task-list", "--run", run)
    if listing.get("runId") != run or not isinstance(listing.get("tasks"), list):
        raise ValueError(f"task-list did not identify run {run}")
    if title:
        candidates = [row for row in listing["tasks"] if row.get("task_title") == title]
    else:
        candidates = [row for row in listing["tasks"] if row.get("id") == task
                      and row.get("task_title") == job]
        if not entry.get("task_id"):
            spec = (project / "orders" / f"{job}.md").read_text(encoding="utf-8").strip()
            candidates = [row for row in candidates if (row.get("spec") or "").strip() == spec]
    if len(candidates) > 1:
        raise ValueError(f"ambiguous task lookup in {run} for {title or job}")
    if not candidates:
        raise ValueError(f"no exact task in {run} for {title or job} (request {request_state})")
    row = candidates[0]
    latest = row.get("dispatch_id")
    chosen = None
    if not latest:
        # Orca clears the task's current dispatch pointer when it settles. Inspect retained attempts.
        retired = set(entry.get("previous_dispatches", []))
        matches = {worker["dispatchId"] for worker in list_workers(orca, run)
                   if worker.get("taskId") == row.get("id") and worker.get("runId") == run
                   and worker.get("dispatchId") and worker["dispatchId"] not in retired}
        if len(matches) > 1:
            starts = {}
            for match in matches:
                seen = read_orca(orca, "worker-show", "--dispatch", match).get("dispatch") or {}
                if (seen.get("id"), seen.get("runId"), seen.get("taskId")) == (match, run, row.get("id")):
                    starts[match] = _start_time(seen)
            newest = [match for match, at in starts.items() if at == max(starts.values())]
            if len(starts) != len(matches) or not all(starts.values()) or len(newest) != 1:
                raise ValueError(f"ambiguous dispatch lookup for task {row.get('id')} in {run}")
            latest = newest[0]
            chosen = {"dispatch": latest, "reason": f"newest start time of {len(matches)} settled attempts"}
        else:
            latest = next(iter(matches), None)
    lineage = {}
    if (row.get("run_id") == run and (not task or row.get("id") == task) and dispatch and latest
            and latest != dispatch):
        # A3: a native `worker-start --retry-of` outside Atlas must name the recorded attempt.
        successor = read_orca(orca, "worker-show", "--dispatch", latest)
        native = successor.get("dispatch") or {}
        if (native.get("id"), native.get("runId"), native.get("taskId"),
                native.get("retryOfDispatchId")) == (latest, run, row["id"], dispatch):
            report = _report_path(project, entry)
            if report and not report.is_file():  # otherwise the bytes may already be the successor's
                _record_report(project, entry, dispatch)
            lineage = {"previous_dispatches": [*entry.get("previous_dispatches", []), dispatch],
                       "completion_message": None, "report_digest": None, "verdict": None}
            entry.update(lineage)
            dispatch, observation = latest, successor
    if (row.get("run_id") != run or not row.get("id") or task and row["id"] != task
            or dispatch and latest != dispatch):
        raise ValueError(f"stale or conflicting native identity in {run} (recorded {dispatch}, current {latest})")
    if not latest or latest == previous:
        raise ValueError(f"new dispatch is unresolved in {run} (request {request_state})")
    if observation is None:
        observation = read_orca(orca, "worker-show", "--dispatch", latest)
    native = observation.get("dispatch") or {}
    if (native.get("id"), native.get("runId"), native.get("taskId")) != (latest, run, row["id"]):
        raise ValueError(f"dispatch {latest} does not match the exact task in {run}")
    projection = observation.get("projection") or {}
    recovered = {
        "run_id": run,
        "task_id": row["id"],
        "dispatch": latest,
        "dispatch_status": native.get("status"),
        "outcome": projection.get("outcome"),
        "liveness": (projection.get("liveness") or {}).get("verdict"),
        "assignee": native.get("assigneeHandle"),
        **lineage,
    }
    if chosen:
        recovered["chosen_dispatch"] = chosen
    if native.get("status") in {"failed", "stopped"} and recovered["liveness"] == "exited":
        _record_report(project, entry, latest)
    for key in ("report_sha256", "report_message"):
        if entry.get(key):
            recovered[key] = entry[key]
    wt_path = _extract_worktree_path(observation)
    wt_id = _native_worktree_id(observation)
    if wt_id:
        recovered["worktree_id"] = wt_id
    for key in ("worktree_path", "worktree_id"):
        if not lineage and entry.get(key) and recovered.get(key) and entry[key] != recovered[key]:
            raise ValueError(f"{job}: recorded worker {key} changed")
    if wt_path:
        recovered["worktree_path"] = wt_path
    if entry.get("spec_digest"):
        spec = (row.get("spec") or "").strip().encode("utf-8")
        if hashlib.sha256(spec).hexdigest() != entry["spec_digest"]:
            raise ValueError(f"dispatch {latest} has a different review order")
    provider = projection.get("provider") or {}
    if provider.get("id"):
        recovered["agent"] = provider["id"]
    elif lineage:
        recovered["agent"] = "unknown"  # never inherit the predecessor's vendor
    # A predecessor's model must not outlive its agent: model_vendor reads the model first.
    if provider.get("model") or lineage or recovered.get("agent", entry.get("agent")) != entry.get("agent"):
        recovered["model"] = provider.get("model")
    return recovered


def launch(cmd):
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    except OSError as error:
        return 1, {}, "", str(error)
    return proc.returncode, decode_receipt(proc.stdout), proc.stdout.strip(), proc.stderr.strip()


def _project_route(project):
    brief = project / "BRIEF.md"
    if not brief.is_file():
        return ""
    text = brief.read_text(encoding="utf-8", errors="replace")
    match = re.search(
        r"^\s*-\s*\*\*(?:Active Route|Current Workflow Mode):\*\*\s*`?([^`\n]+)`?",
        text,
        re.MULTILINE | re.IGNORECASE,
    )
    return match.group(1).strip() if match else ""


def verify_plan_gate(project):
    """Require a non-blocking qa/PLAN.md before launching a Big wave (R-04)."""
    if _project_route(project).lower() != "big":
        return
    plan_doc = project / "qa" / "PLAN.md"
    if not plan_doc.is_file():
        raise ValueError(
            "Big route requires qa/PLAN.md before launching a wave "
            "(run Gauge plan check or pass --skip-plan-check)"
        )
    text = plan_doc.read_text(encoding="utf-8", errors="replace")
    if not text.strip():
        raise ValueError(
            "Big route requires a non-empty qa/PLAN.md before launching a wave "
            "(run Gauge plan check or pass --skip-plan-check)"
        )
    if re.search(r"\b(?:CHANGES_REQUIRED|ESCALATE_CIRCUIT_BREAKER)\b|^\s*Result:\s*FAIL\b", text, re.MULTILINE):
        raise ValueError(
            "qa/PLAN.md has a blocking/failing verdict; resolve findings before launching a wave "
            "(or pass --skip-plan-check)"
        )


def plan_gate(project):
    """R-04: no job starts before the plan is checked. Returns (blockers, skipped) or None.

    Either the newest `atlas plan-review` attempt (qa/PLAN-<n>.md) is acked, or a hand-written
    qa/PLAN.md has no blocking verdict. Raises ValueError when neither exists.
    """
    if (project / "qa" / "PLAN.md").is_file():
        verify_plan_gate(project)  # raises on an empty or blocking qa/PLAN.md
        return None
    if not fishbone.plan_review_required(project)["required"]:
        return None
    plans = [key for key in read_ledger(project / LEDGER) if re.fullmatch(r"PLAN-\d+", key)]
    if plans:
        # shortcut: the newest plan review's ack unlocks; a board edited after it is not re-gated.
        latest = max(plans, key=lambda key: int(key[5:]))
        if any(key.startswith(f"plan_done:{latest}:") for key in read_run(project).get("acked") or {}):
            return None
        # The plan review is running or awaiting its ack; judgment raises plan_done, not a blocker.
        return [], [("wave", f"waiting for the {latest} ack")]
    raise ValueError("plan review required before launching a wave: run atlas plan-review, apply findings, "
                     "then atlas resume --ack <plan_done key> (or write a non-blocking qa/PLAN.md, "
                     "or pass --skip-plan-check)")


def run_wave(project, kit_root, orca, only=None, retry=False, dry_run=False, item=None, review=None,
             observed=None, skip_plan_check=False):
    path = project / LEDGER
    observed = observed or {}
    gate = None if review or skip_plan_check else plan_gate(project)
    if gate:
        return {"starts": [], "commands": [], "results": [], "skipped": gate[1], "blockers": gate[0],
                "observed": [], "dry_run": dry_run, "run": None}
    if dry_run:
        starts, skipped = plan_wave(project, kit_root, only)
        return {"starts": starts, "commands": [command(orca, project, start, item=item) for start in starts],
                "results": [], "skipped": skipped, "blockers": [], "observed": [], "dry_run": True}
    # Serialize the plan/claim/launch transaction across coordinators in this project checkout.
    with file_lock(path):
        entries = read_ledger(path)

        def save():
            atomic_write_text(path, json.dumps(entries, indent=2) + "\n")

        result = {"starts": [], "commands": [], "results": [], "skipped": [], "blockers": [],
                  "observed": [], "dry_run": False, "run": None}
        rows = fishbone.inspect(project)["jobs"]
        retries = set()
        for row in rows:
            job = row["id"]
            if row["status"] not in {"READY", "STALE"} or job not in entries or only and job not in only:
                continue
            entry = entries[job]
            attempt = entry
            if entry.get("state") == "not_started":
                if not retry:
                    result["blockers"].append((job, "Orca reported no effects; correct the failure and use --retry"))
                    continue
                if retry_counts(project, job, entry)[0] >= 1:
                    result["blockers"].append((job, "launch already retried once; inspect the failure before re-cutting"))
                    continue
                if not entry.get("retry_of"):
                    retries.add(job)
                    continue
                # A rejected retry left its predecessor in place; verify it again before retrying.
                attempt = dict(entry, dispatch=entry["retry_of"], retry_of=None,
                               previous_dispatches=entry["previous_dispatches"][:-1])
            try:
                # Reuse this sweep's observation of the same attempt instead of asking Orca again.
                native = observed.get(job) if attempt is entry and job in observed else None
                native = native or recover_dispatch(orca, project, job, attempt)
            except (OSError, ValueError) as error:
                message = f"{entry.get('dispatch') or entry.get('request_id') or 'legacy receipt'}: {error}"
                entry["blocker"] = message
                result["blockers"].append((job, message))
                save()
                continue
            entry.update(native)
            entry.pop("blocker", None)
            result["observed"].append({"job": job, **native})
            safe_retry = (native["dispatch_status"] in {"failed", "stopped"}
                          and native["liveness"] == "exited")
            active = native["outcome"] == "in_progress" and native["liveness"] == "live"
            completed = native["dispatch_status"] == "completed" and native["outcome"] == "succeeded"
            if retry and safe_retry and retry_counts(project, job, entry)[1] + 1 >= 2:
                entry["blocker"] = f"{job} failed its check twice: run atlas diagnose {project} {job}"
                result["blockers"].append((job, entry["blocker"]))
            elif retry and safe_retry:
                if attempt is not entry:
                    entry.update(previous_dispatches=attempt["previous_dispatches"])
                retries.add(job)
            elif not (active or completed):
                entry["blocker"] = f"dispatch {native['dispatch']} requires settlement review"
                result["blockers"].append((job, entry["blocker"]))
            save()

        starts, skipped = review(entries) if review else plan_wave(project, kit_root, only, entries, retries)
        result["skipped"] = skipped
        runs = {entry["run_id"] for entry in entries.values() if entry.get("run_id")}
        if len(runs) > 1:
            result["blockers"].append(("wave", f"conflicting recorded runs: {', '.join(sorted(runs))}"))
            return result
        recorded_run = next(iter(runs), None)
        result["run"] = recorded_run
        if not starts and not recorded_run:
            return result
        bound, runtime, mismatch = reattach_run(orca, project, entries, recorded_run)
        if mismatch:
            result["blockers"].append(("wave", mismatch))
            return result
        if not starts:
            return result
        if any("new-top-level" in start["worktree"] for start in starts):
            # New worktrees see committed project files from the selected base.
            # A shared-checkout writer's own paths stay dirty until its handoff commit at integration;
            # they and Gauge reports in qa/ are not plan files.
            repo = Path(repo_root(project))
            _, plan_jobs, _, _ = fishbone.load_plan(project)
            busy = [f":(top,exclude){path}" for job_id, entry in entries.items()
                    if job_id in plan_jobs and not entry.get("isolated")
                    and entry.get("dispatch") and (entry.get("integration") or {}).get("state") != "closed"
                    for path in _declared_paths(repo, project, plan_jobs[job_id], job_id)]
            if git(project, "status", "--porcelain", "--", ".", ":(exclude).atlas", ":(exclude).atlas-fishbone",
                   ":(exclude)qa", *busy):
                raise ValueError(f"Commit the project folder first so worker worktrees can see it: {project}")
        if not bound:
            created = read_orca(orca, "run-create", "--objective", f"Atlas wave: {project.name}")
            bound = (created.get("run") or {}).get("id")
            if not bound:
                raise ValueError("Orca did not return the Run identity; inspect run-current before proceeding")
        result.update(starts=starts, run=bound)
        for start in starts:
            job = start["job"]
            old = entries.get(job) or {}
            request = str(uuid4())
            # The run-scoped title survives caller changes even when the request receipt is absent.
            entry = {
                "run_id": bound,
                "request_id": request,
                "agent": start["agent"],
                "model": start.get("model"),
                "isolated": bool(start.get("isolated")),
                "base_sha": start.get("base_sha"),
                "state": "intent",
                "title": f"{job} [atlas:{request}]",
                "host": {"runtime": runtime, "hostname": socket.gethostname()},
            }
            entry.update(start.get("review_binding") or {})
            if not start.get("review_binding"):
                evidence = project / fishbone.evidence_path(job)
                if evidence.is_file():
                    entry["prior_evidence"] = hashlib.sha256(evidence.read_bytes()).hexdigest()
            if item is not None:
                entry["item"] = item
            if old.get("previous_dispatches"):
                entry["previous_dispatches"] = old["previous_dispatches"]
            if old.get("dispatch"):
                entry.update(task_id=old["task_id"], retry_of=old["dispatch"], title=old.get("title"),
                             previous_dispatches=[*old.get("previous_dispatches", []), old["dispatch"]])
                # Anything in the report now was written by the attempt being retired.
                _record_report(project, old, old["dispatch"])
            for key in ("report_sha256", "report_message"):
                if old.get(key):
                    entry[key] = old[key]
            if not start.get("review_binding"):
                digest = order_digest(project, job)
                launches, failures = retry_counts(project, job, old) if old else (0, 0)
                if old.get("order_digest", digest) != digest:
                    pass  # re-cut order: a fresh attempt series
                elif old.get("state") == "not_started":
                    launches += 1
                elif old.get("dispatch"):
                    failures += 1
                entry.update(order_digest=digest, launch_retries=launches,
                             check_failures=failures)
            entries[job] = entry
            result["commands"].append(command(orca, project, start, entry, item))
        save()
        with ThreadPoolExecutor(max_workers=len(starts)) as pool:
            futures = {pool.submit(launch, cmd): start for cmd, start in zip(result["commands"], starts)}
            for future in as_completed(futures):
                start = futures[future]
                job = start["job"]
                entry = entries[job]
                code, receipt, output, error = future.result()
                if receipt.get("ok") is True:
                    fault("after_review_launch" if start.get("review_binding") else "after_launch_accept")
                response = receipt.get("result") or {}
                identity = start_identity(response)
                entry["exit"] = code
                state = response.get("state")
                if (receipt.get("ok") is True and all(identity.values()) and identity["run_id"] == bound
                        and (not entry.get("task_id") or entry["task_id"] == identity["task_id"])
                        and entry.get("retry_of") != identity["dispatch"]):
                    entry.update(identity, state=state)
                    wt_info = response.get("worktree") if isinstance(response.get("worktree"), dict) else {}
                    wt_path = _extract_worktree_path(response)
                    wt_branch = response.get("branch") or wt_info.get("branch")
                    if _native_worktree_id(response):
                        entry["worktree_id"] = _native_worktree_id(response)
                    if wt_path:
                        entry["worktree_path"] = wt_path
                    if wt_branch:
                        entry["branch"] = wt_branch
                elif (not any(identity.values())
                      and ((receipt.get("error") or {}).get("data") or {}).get("effectsApplied") is False):
                    entry["state"] = "not_started"
                if response.get("linkedItem"):
                    entry["linked_item"] = response["linkedItem"]
                pending = state == "starting" or (state == "outcome_unknown" and
                          (response.get("turnStart") == "unobserved" or response.get("stage") == "turn_start_unobserved"))
                if not entry.get("dispatch") or state != "ready" and not pending:
                    entry["blocker"] = (f"inspect {entry.get('dispatch') or entry['request_id']} for launch settlement")
                    result["blockers"].append((job, entry["blocker"]))
                save()
                result["results"].append({**start, **entry, "dispatch": entry.get("dispatch"),
                                           "receipt": output, "stderr": error})
        order = {start["job"]: i for i, start in enumerate(starts)}
        result["results"].sort(key=lambda row: order[row["job"]])
        return result


def _is_ancestor(repo, ancestor, descendant):
    proc = subprocess.run(
        ["git", "-C", str(repo), "merge-base", "--is-ancestor", ancestor, descendant],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    return proc.returncode == 0


def _resolve_worker_commit(repo, entry, ref=None):
    pinned = (entry.get("integration") or {}).get("worker_sha")
    if pinned:
        worker_sha = git(repo, "rev-parse", "--verify", f"{pinned}^{{commit}}")
    else:
        wt = worker_worktree(repo, entry)
        worker_sha = git(wt, "rev-parse", "HEAD")
    if ref and git(repo, "rev-parse", "--verify", "--end-of-options", f"{ref}^{{commit}}") != worker_sha:
        raise ValueError("Supplied ref does not identify the recorded worker commit")
    return worker_sha


def worker_worktree(repo, entry):
    if not entry.get("worktree_path"):
        raise ValueError("Orca did not establish the worker worktree")
    wt = Path(entry["worktree_path"]).resolve()
    if wt == repo or repo_root(wt) != wt:
        raise ValueError("Recorded worker worktree does not identify a separate Git checkout")
    common = ("rev-parse", "--path-format=absolute", "--git-common-dir")
    if git(wt, *common) != git(repo, *common):
        raise ValueError("Recorded worker worktree belongs to a different repository")
    branch = git(wt, "symbolic-ref", "--short", "HEAD")
    if entry.get("branch") and branch != entry["branch"]:
        raise ValueError("Recorded worker worktree changed branches")
    return wt


def integrate_job(project: Path, job_id: str, orca: str, verify_handoff, ref=None, observed=None):
    """Durable, idempotent wake handler for one completed job (R1, R2)."""
    path = project / LEDGER
    repo = repo_root(project)
    with file_lock(path):
        entries = read_ledger(path)

        def save():
            atomic_write_text(path, json.dumps(entries, indent=2) + "\n")

        state = fishbone.inspect(project)
        rows = {row["id"]: row for row in state["jobs"]}
        if job_id not in rows:
            raise ValueError(f"Unknown job: {job_id}")
        entry = entries.get(job_id)
        if rows[job_id].get("requires") or rows[job_id]["status"] == "BLOCKED":
            raise ValueError(f"{job_id}: unmet prerequisites or unsupported authorization requirements")
        if rows[job_id]["status"] == "VERIFIED":
            if entry is not None:
                integ = dict(entry.get("integration") or {})
                if integ.get("state") != "closed":
                    integ["state"] = "closed"
                    entry["integration"] = integ
                    save()
            return {
                "job": job_id,
                "dispatch": entry.get("dispatch") if entry else None,
                "merged": False,
                "closed": False,
                "already_verified": True,
                "integration": entry.get("integration") if entry else {"state": "closed"},
            }
        if not entry:
            raise ValueError(f"{job_id}: no recorded attempt in {LEDGER}")

        # 1. Observe positive lifecycle evidence (R1). A completed+succeeded observation from this
        # sweep cannot regress, so the caller may pass it to avoid a second worker-show.
        native = observed or recover_dispatch(orca, project, job_id, entry)
        entry.update(native)
        entry.pop("blocker", None)
        save()
        if not (native["dispatch_status"] == "completed" and native["outcome"] == "succeeded"):
            raise ValueError(
                f"{job_id}: dispatch {native['dispatch']} is not completed/succeeded "
                f"(status={native['dispatch_status']}, outcome={native['outcome']})"
            )

        merged = False
        isolated = bool(entry.get("isolated"))
        if ref and not isolated:
            raise ValueError("An explicit ref requires an isolated worker attempt")
        integ = dict(entry.get("integration") or {})
        job = rows[job_id]
        if isolated:
            # 2. Pin worker commit and verify base_sha ancestry before touching Git (R2.2, R4).
            worker_sha = _resolve_worker_commit(repo, entry, ref=ref)
            if not entry.get("branch"):
                entry["branch"] = git(worker_worktree(repo, entry), "symbolic-ref", "--short", "HEAD")
            base_sha = entry.get("base_sha")
            if base_sha and not _is_ancestor(repo, base_sha, worker_sha):
                raise ValueError(
                    f"{job_id}: worker commit {worker_sha[:12]} does not descend from pinned base {base_sha[:12]}"
                )
            pending = not _is_ancestor(repo, worker_sha, "HEAD")
            if pending:
                wt = worker_worktree(repo, entry)
                if git(wt, "rev-parse", "HEAD") != worker_sha or git(wt, "status", "--porcelain"):
                    raise ValueError(f"{job_id}: worker checkout differs from its committed output")
                # Freshness and scope are judged on the worker's own commits, before any repair.
                committed = _committed_paths(repo, base_sha, worker_sha)
                fix = _checked_fix(wt / project.relative_to(repo), repo, project, job, job_id,
                                   entry, committed)
            if integ.get("state") not in {"merged", "closed"}:
                integ.update(state="pinned", worker_sha=worker_sha)
                entry["integration"] = integ
                save()

            # 3. Merge exact SHA idempotently (R2.3).
            if not pending:
                # Already in HEAD (hand merge, or a crash after ours): prove its scope before closing.
                before = _merged_from(repo, base_sha, worker_sha)
                if not before:
                    raise ValueError(f"{job_id}: cannot tell which commits are the worker's: no pinned base")
                fix = _checked_fix(project, repo, project, job, job_id, entry,
                                   _committed_paths(repo, base_sha, worker_sha, before), lambda rel: worker_sha)
                integ.setdefault("merged_by", "already-ancestor")
                integ["state"] = "merged"
                integ["worker_sha"] = worker_sha
                entry["integration"] = integ
                save()
                # A hand-resolved merge still gets its format repairs.
                _persist_fix(project, job_id, fix, verify_handoff, native["dispatch"], state)
                paths = [(project / name).relative_to(repo).as_posix() for name in
                         (fishbone.handoff_path(job_id), fishbone.evidence_path(job_id))]
                if git(repo, "status", "--porcelain", "--", *paths):
                    git(repo, "commit", "-q", "-m", f"atlas: {job_id} auto-fixes", "--", *paths)
            else:
                excludes = _atlas_excludes(repo, project)
                if _z(git(repo, "diff", "--cached", "--name-only", "-z", "--", ".", *excludes)):
                    raise ValueError(f"{job_id}: checkout has staged changes before merge")
                # P2-R1: unrelated edits stay put; only edits the merge would touch block it. Never stash.
                changed = set(_z(git(repo, "diff", "--name-only", "-z", f"HEAD...{worker_sha}")))
                overlap = sorted(_dirty_paths(repo, excludes) & changed)
                if overlap:
                    raise ValueError(f"{job_id}: uncommitted changes overlap the merge: {', '.join(overlap)}")
                # A conflict raises here and leaves MERGE_HEAD for the FORGE-MERGE runbook.
                git(repo, "merge", "--no-ff", "--no-commit", worker_sha)
                try:
                    _persist_fix(project, job_id, fix, verify_handoff, native["dispatch"], state)
                    git(repo, "commit", "-q", "--no-edit")
                except BaseException:
                    git(repo, "merge", "--abort")
                    raise
                fault("after_git_merge")
                merge_commit = git(repo, "rev-parse", "HEAD")
                integ.update(state="merged", worker_sha=worker_sha, merge_commit=merge_commit, merged_by="git-merge")
                entry["integration"] = integ
                save()
                merged = True

        if not isolated:
            committed = _trailer_paths(repo, entry.get("base_sha"), job_id)
            if committed is None:
                _require_uncommitted_handoff(repo, project, job, job_id, entry.get("base_sha"))
            else:
                committed |= _declared_commit_paths(repo, project, job, job_id, entry.get("base_sha"))
            fix = _checked_fix(project, repo, project, job, job_id, entry, committed,
                               lambda rel: _worker_version(repo, entry.get("base_sha"), job_id, rel))
            _persist_fix(project, job_id, fix, verify_handoff, native["dispatch"], state, stage=False)
            _handoff_commit(repo, project, job, job_id, _supporting_media(repo, project, fix.handoff))

        # 4. Mechanical Fishbone close (R2.4).
        refreshed = fishbone.inspect(project)
        refreshed_row = next(r for r in refreshed["jobs"] if r["id"] == job_id)
        closed = False
        if refreshed_row["status"] != "VERIFIED":
            evidence = project / fishbone.evidence_path(job_id)
            if entry.get("prior_evidence") and fishbone.read_digest(evidence) == entry["prior_evidence"]:
                raise ValueError(f"{job_id}: refresh evidence from the recorded attempt")
            fishbone.record_verification(project, job_id, verify_handoff, attempt=native["dispatch"])
            closed = True
        integ["state"] = "closed"
        entry["integration"] = integ
        save()
        return {
            "job": job_id,
            "dispatch": native["dispatch"],
            "liveness": native["liveness"],
            "merged": merged,
            "closed": closed,
            "already_verified": False,
            "integration": integ,
        }


def _z(output):
    return [part for part in output.split("\0") if part]


def _merged_from(repo, base_sha, worker_sha):
    """What HEAD had just before it took the worker's commit in; the pinned base after a fast-forward."""
    since = [f"^{base_sha}"] if base_sha else []
    for line in git(repo, "rev-list", "--first-parent", "--parents", "HEAD", *since).splitlines():
        parents = line.split()[1:]
        if worker_sha in parents[1:]:
            return parents[0]
    return base_sha


def _require_uncommitted_handoff(repo, project, job, job_id, base_sha):
    """A2: without a trailer commit, the only accepted handoff is one Atlas commits itself."""
    if not base_sha:
        return
    declared = _declared_paths(repo, project, job, job_id)

    def ours(paths):
        return any(path == out or path.startswith(out + "/") for path in paths for out in declared)

    committed = _z(git(repo, "log", "--format=", "--name-only", "--no-renames", "-z", f"{base_sha}..HEAD"))
    if ours(path.strip("\n") for path in committed) or not ours(_dirty_paths(repo, _atlas_excludes(repo, project))):
        raise ValueError(f"{job_id}: cannot check scope: commit the work with the trailer 'Atlas-Job: {job_id}', "
                         "or leave the declared files uncommitted")


def _committed_paths(repo, base_sha, worker_sha, head="HEAD"):
    """Every path the worker's commits touched, including ones a later commit reverted."""
    net = _z(git(repo, "diff", "--name-only", "--no-renames", "-z", f"{head}...{worker_sha}"))
    history = git(repo, "log", "--format=", "--name-only", "--no-renames", "--diff-merges=dense-combined", "-z",
                  worker_sha, f"^{head}", *([f"^{base_sha}"] if base_sha else []))
    return set(net) | {path.strip("\n") for path in _z(history) if path.strip("\n")}


def _declared_commit_paths(repo, project, job, job_id, base_sha):
    """Every path of every commit since base that touches a declared path, trailer or not."""
    declared = _declared_paths(repo, project, job, job_id)
    found = set()
    for sha in git(repo, "rev-list", f"{base_sha}..HEAD").splitlines():
        shown = git(repo, "show", "--format=", "--name-only", "--no-renames", "--diff-merges=dense-combined", "-z", sha)
        paths = {path.strip("\n") for path in _z(shown) if path.strip("\n")}
        if any(path == out or path.startswith(out + "/") for path in paths for out in declared):
            found |= paths
    return found


def _trailer_paths(repo, base_sha, job_id):
    """A2: paths from this shared job's own commits; None when it made none."""
    if not base_sha:
        return None
    log = git(repo, "log", "--format=%H %(trailers:key=Atlas-Job,valueonly,separator=%x20)", f"{base_sha}..HEAD")
    own = [line.split()[0] for line in log.splitlines() if job_id in line.split()[1:]]
    if not own:
        return None
    shown = git(repo, "show", "--format=", "--name-only", "--no-renames", "-z", *own)
    return {path.strip("\n") for path in _z(shown) if path.strip("\n")}


def _supporting_media(repo, project, handoff):
    """A7: repo paths of media listed under Supporting evidence and kept in verification/evidence/."""
    rel = project.resolve().relative_to(repo).as_posix()
    rel = "" if rel == "." else rel + "/"
    text = re.sub(r"<!--[\s\S]*?-->", "", handoff)
    listed = set()
    for section in re.findall(r"^## Supporting evidence[^\n]*\n([\s\S]*?)(?=^## |\Z)", text, re.M):
        for path in re.findall(r"`([^`\n]+)`", section):
            path = path.strip().removeprefix("repo:").removeprefix("./").removeprefix(rel)
            if (path.startswith("verification/evidence/") and ".." not in path.split("/")
                    and path.lower().endswith(handoff_fix.MEDIA)):
                listed.add(rel + path)
    return listed


def _worker_version(repo, base_sha, job_id, rel):
    """The shared worker's last commit of `rel` (trailer commits first), or None when it left it uncommitted."""
    if not base_sha:
        return None
    log = git(repo, "log", "--format=%H %(trailers:key=Atlas-Job,valueonly,separator=%x20)",
              f"{base_sha}..HEAD", "--", rel)
    rows = [line.split() for line in log.splitlines() if line]
    own = [row for row in rows if job_id in row[1:]]
    return (own or rows)[0][0] if rows else None


def _checked_fix(source, repo, project, job, job_id, entry, committed=None, commit_of=None):
    """Judge the worker's original files, then return the approved repairs. Writes nothing.

    The handoff and evidence come from `commit_of(path)` when it names a commit, else from `source`.
    """
    for out in job.get("outputs") or []:
        path = fishbone.resolve_output_path(source, out)
        if not path.is_file() or not path.stat().st_size:
            raise ValueError(f"{job_id}: missing or empty declared output: {out}")

    def original(name):
        rel = (project.resolve() / name).relative_to(repo).as_posix()
        sha = commit_of(rel) if commit_of else None
        if not sha:
            return fishbone.local_path(source, name).read_bytes()
        shown = subprocess.run(["git", "-C", str(repo), "show", f"{sha}:{rel}"], capture_output=True)
        if shown.returncode:
            raise ValueError(f"{job_id}: {name} is not in the worker's commit {sha[:12]}")
        return shown.stdout

    handoff, evidence = original(fishbone.handoff_path(job_id)), original(fishbone.evidence_path(job_id))
    if entry.get("prior_evidence") == hashlib.sha256(evidence).hexdigest():
        raise ValueError(f"{job_id}: refresh evidence from the recorded attempt")
    fix = handoff_fix.normalize(handoff.decode("utf-8"), evidence.decode("utf-8"),
                                list(job.get("outputs") or []), project.name)
    if fix.rejects:
        raise ValueError(f"{job_id}: {'; '.join(fix.rejects)}")
    if committed is None:
        return fix
    declared = _declared_paths(repo, project, job, job_id)
    allowed = set(declared) | _supporting_media(repo, project, fix.handoff)
    extra = sorted(path for path in committed - allowed
                   if not any(path.startswith(out + "/") for out in declared))
    if extra:
        raise ValueError(f"{job_id}: committed paths outside the declared outputs: {', '.join(extra)}")
    own = (project.resolve() / fishbone.evidence_path(job_id)).relative_to(repo).as_posix()
    # A shared worker may still have its refreshed evidence uncommitted.
    if own not in committed and not (source == project and own in _dirty_paths(repo, _atlas_excludes(repo, project))):
        raise ValueError(f"{job_id}: worker commit did not refresh its check evidence")
    return fix


def _persist_fix(project, job_id, fix, verify_handoff, attempt, state, stage=True):
    """Write the repairs, then prove the FINAL files; restore the originals if the proof fails."""
    files = {fishbone.local_path(project, fishbone.handoff_path(job_id)): fix.handoff,
             fishbone.local_path(project, fishbone.evidence_path(job_id)):
                 handoff_fix.append_autofixes(fix.evidence, fix.fixes)}
    originals = {path: path.read_bytes() for path in files}
    try:
        for path, text in files.items():
            if originals[path] != text.encode("utf-8"):
                atomic_write_text(path, text)
                if stage:
                    git(path.parent, "add", "--", path.name)
        fishbone.verification_proof(project, job_id, verify_handoff, attempt, state=state)
    except BaseException:
        if not stage:  # a staged merge is rolled back whole by `git merge --abort`
            for path, data in originals.items():
                path.write_bytes(data)
        raise


def _atlas_excludes(repo, project):
    try:
        proj_rel = project.resolve().relative_to(repo).as_posix()
    except ValueError:
        proj_rel = ""
    excludes = [":(exclude).atlas"]
    if proj_rel and proj_rel != ".":
        excludes.extend([f":(exclude){proj_rel}/.atlas", f":(exclude){proj_rel}/.atlas-fishbone"])
    else:
        excludes.append(":(exclude).atlas-fishbone")
    return excludes


def _dirty_paths(repo, excludes):
    """Repo-relative paths that differ from HEAD (staged, unstaged or untracked)."""
    return set(_z(git(repo, "diff", "--name-only", "-z", "HEAD", "--", ".", *excludes))) | set(
        _z(git(repo, "ls-files", "--others", "--exclude-standard", "-z", "--", ".", *excludes)))


def _declared_paths(repo, project, job, job_id):
    rel = project.resolve().relative_to(repo).as_posix()
    rel = "" if rel == "." else rel + "/"
    paths = [out.removeprefix("repo:") if out.startswith("repo:") else rel + out for out in job.get("outputs") or []]
    return [p.rstrip("/") for p in paths] + [rel + f"handoffs/HANDOFF-{job_id}.md", rel + fishbone.evidence_path(job_id),
                                       rel + fishbone.report_path(job_id)]


def _handoff_commit(repo, project, job, job_id, media=()):
    """P2-R1: a shared-checkout writer hands off by committing exactly its declared paths."""
    if subprocess.run(["git", "-C", str(repo), "rev-parse", "--verify", "-q", "HEAD"],
                      capture_output=True).returncode:
        return None  # no commit yet: there is no isolated branch to merge against
    declared = [*_declared_paths(repo, project, job, job_id), *media]
    dirty = sorted(path for path in _dirty_paths(repo, _atlas_excludes(repo, project))
                   if any(path == d or path.startswith(d + "/") for d in declared))
    if not dirty:
        return None
    git(repo, "add", "--", *dirty)
    git(repo, "commit", "-q", "-m", f"atlas: {job_id} handoff", "-m", f"Atlas-Job: {job_id}", "--", *dirty)
    return git(repo, "rev-parse", "HEAD")


def cleanup_worktrees(project: Path, orca: str, only=None):
    """Remove merged worker worktrees only when liveness is proven exited (R1)."""
    path = project / LEDGER
    repo = repo_root(project)
    removed, skipped, blockers = [], [], []
    with file_lock(path):
        entries = read_ledger(path)

        def save():
            atomic_write_text(path, json.dumps(entries, indent=2) + "\n")

        for job_id, entry in entries.items():
            if only and job_id not in only:
                continue
            if not entry.get("isolated") or not entry.get("worktree_path"):
                continue
            integ = dict(entry.get("integration") or {})
            if integ.get("cleaned_up"):
                skipped.append((job_id, "already cleaned up"))
                continue
            worker_sha = integ.get("worker_sha")
            if integ.get("state") != "closed" or not worker_sha or not _is_ancestor(repo, worker_sha, "HEAD"):
                blockers.append((job_id, "integration not closed or worker commit not in HEAD"))
                continue
            try:
                native = recover_dispatch(orca, project, job_id, entry)
            except (OSError, ValueError) as error:
                blockers.append((job_id, f"cannot verify worker exit: {error}"))
                continue
            if native["liveness"] != "exited":
                blockers.append((job_id, f"worker {native['dispatch']} liveness is '{native['liveness']}', not exited"))
                save()
                continue
            try:
                identity = entry.get("worktree_id")
                if not identity or identity != native.get("worktree_id"):
                    raise ValueError("cannot confirm native worktree identity")
                if native.get("worktree_path") != entry["worktree_path"]:
                    raise ValueError("native worktree path changed")
                wt = worker_worktree(repo, entry)
                if not entry.get("branch") or git(wt, "rev-parse", "HEAD") != worker_sha or git(wt, "status", "--porcelain"):
                    raise ValueError("worktree branch, tip or cleanliness changed")
                for other_job, other in entries.items():
                    if other_job != job_id and (other.get("worktree_id") == identity
                                                or other.get("worktree_path") == str(wt)):
                        occupant = recover_dispatch(orca, project, other_job, other)
                        if occupant["liveness"] != "exited":
                            raise ValueError(f"{other_job} may still occupy the worktree")
                terminal_list = subprocess.run(
                    [orca, "terminal", "list", "--environment", "local", "--worktree", f"id:{identity}", "--json"],
                    capture_output=True, text=True, check=True,
                )
                receipt = decode_receipt(terminal_list.stdout)
                inventory = receipt.get("result") or {}
                if receipt.get("ok") is not True or inventory.get("terminals") != [] or inventory.get("truncated"):
                    raise ValueError("worktree has live terminals or occupancy is unknown")
            except (OSError, ValueError, subprocess.CalledProcessError) as error:
                blockers.append((job_id, str(error)))
                continue
            proc = subprocess.run(
                [orca, "worktree", "rm", "--environment", "local", "--worktree", f"id:{identity}",
                 "--delete-branch", "--json"],
                capture_output=True, text=True, encoding="utf-8", errors="replace",
            )
            if proc.returncode != 0:
                detail = proc.stderr.strip() or proc.stdout.strip() or f"exit {proc.returncode}"
                blockers.append((job_id, f"worktree rm failed: {detail}"))
                save()
                continue
            integ["cleaned_up"] = True
            entry["integration"] = integ
            save()
            removed.append({"job": job_id, "worktree": entry["worktree_path"], "dispatch": native["dispatch"]})
    return {"removed": removed, "skipped": skipped, "blockers": blockers}


def cancel_run(project, orca, reason=None):
    """P1b-R2: persist cancel first, then stop only exact, matching, still-running attempts."""
    path = project / LEDGER
    stopped, skipped = [], []
    with file_lock(path):
        run = read_run(project)
        if not run.get("cancel"):
            run["cancel"] = {"at": datetime.now(timezone.utc).isoformat(), "reason": reason}
            write_run(project, run)
        entries = read_ledger(path)
        runs = {e.get("run_id") for e in entries.values() if e.get("run_id")}
        try:
            current = ((read_orca(orca, "run-current").get("run") or {}).get("id"))
        except ValueError:
            current = None
        current = current or (next(iter(runs)) if len(runs) == 1 else None)
        for key, entry in entries.items():
            dispatch = entry.get("dispatch")
            if not dispatch:
                skipped.append((key, "no dispatch identity"))
                continue
            if not current or entry.get("run_id") != current or (
                    entry.get("host") or {}).get("hostname") not in (None, socket.gethostname()):
                skipped.append((key, "foreign run or host"))
                continue
            try:
                observation = read_orca(orca, "worker-show", "--dispatch", dispatch)
            except ValueError as error:
                skipped.append((key, f"cannot observe {dispatch}: {error}"))
                continue
            native = observation.get("dispatch") or {}
            liveness = ((observation.get("projection") or {}).get("liveness") or {}).get("verdict")
            if native.get("id") != dispatch or native.get("runId") != entry.get("run_id"):
                skipped.append((key, f"{dispatch} identity changed"))
                continue
            if liveness != "live":
                skipped.append((key, f"{dispatch} already {liveness}"))
                continue
            entry.setdefault("stop_request_id", str(uuid4()))
            atomic_write_text(path, json.dumps(entries, indent=2) + "\n")
            try:
                read_orca(orca, "worker-stop", "--dispatch", dispatch, "--retry-request", entry["stop_request_id"])
                stopped.append({"job": key, "dispatch": dispatch})
            except ValueError as error:
                skipped.append((key, f"stop failed: {error}"))
    return {"status": "canceled", "stopped": stopped, "skipped": skipped}


def _attempt_id(entry):
    return (entry or {}).get("dispatch") or (entry or {}).get("request_id") or "none"


def _outcome_candidate(project):
    try:
        return json.loads(fishbone.receipt_path(project, "outcome").read_text(encoding="utf-8")).get("candidate")
    except (OSError, ValueError, AttributeError):
        return None


def judgment(project, state, entries, run, blockers):
    """Return the first unresolved, unacknowledged step that needs the Atlas model, or None."""
    acked = run.get("acked") or {}
    steps = []
    for job, reason in blockers:
        if job in entries:
            ident = _attempt_id(entries[job])
        else:
            ident = hashlib.sha256(str(reason).encode("utf-8")).hexdigest()[:12]
        steps.append(("blocker", f"blocker:{job}:{ident}", reason))
    for row in state["jobs"]:
        if row["status"] in {"READY", "STALE"} and str(row.get("owner", "")).strip().lower() == "atlas":
            steps.append(("atlas_job", f"atlas_job:{row['id']}", row.get("title")))
    if state.get("local_complete", state["complete"]):
        try:
            head = git(repo_root(project), "rev-parse", "HEAD")
        except (OSError, ValueError, subprocess.CalledProcessError):
            head = None
        if head and _outcome_candidate(project) != head:
            steps.append(("outcome_ready", f"outcome_ready:{head}", "assemble, run the outcome check, commit, finish"))
    for key, entry in entries.items():
        if not key.startswith(REVIEW_PREFIXES) or not entry.get("dispatch") or not is_settled(entry):
            continue
        kind = {"REVIEW-": "review_done", "PLAN-": "plan_done", "DIAGNOSE-": "diagnose_done"}[
            next(prefix for prefix in REVIEW_PREFIXES if key.startswith(prefix))]
        if kind == "review_done" and entry.get("verdict"):
            continue
        steps.append((kind, f"{kind}:{key}:{entry['dispatch']}", entry.get("report")))
    for kind, key, detail in steps:
        if key not in acked:
            return {"kind": kind, "key": key, "detail": detail}
    return None


def _observe_reviewers(project, orca, entries):
    """Refresh unsettled plan/diagnose/review attempts; return keys that settled in this sweep."""
    path = project / LEDGER
    collected, blockers = [], []
    # The latest final review is also revisited after it settles: a native retry replaces its dispatch.
    final = next((key for key in ("REVIEW-2", "REVIEW-1") if key in entries), None)
    pending = [key for key, entry in entries.items()
               if key.startswith(REVIEW_PREFIXES) and entry.get("state") != "not_started" and (
                   not is_settled(entry)
                   or key == final and entry.get("report") and entry.get("report_settled") != entry.get("dispatch"))]
    if not pending:
        return collected, blockers
    with file_lock(path):
        current = read_ledger(path)
        for key in pending:
            entry = current.get(key)
            if not entry:
                continue
            before = (entry.get("dispatch"), is_settled(entry))
            try:
                native = recover_dispatch(orca, project, key, entry)
                entry.update(native)
                settle_report(orca, project, entry, native)
            except (OSError, ValueError) as error:
                blockers.append((key, str(error)))
                continue
            if is_settled(entry) and before != (entry.get("dispatch"), True):
                collected.append(key)
        atomic_write_text(path, json.dumps(current, indent=2) + "\n")
    return collected, blockers


def resume_project(project: Path, kit_root: Path, orca: str, verify_handoff, refs=None, dry_run=False, item=None,
                   skip_plan_check=False):
    """Idempotent wake/restart sweep: integrate completed jobs, then start newly READY jobs (R3)."""
    halted = halt_status(project)
    if halted:
        return {**halted, "integrated": [], "wave": {"results": [], "skipped": [], "blockers": []},
                "blockers": [], "progress": {"integrated": [], "started": [], "collected": []},
                "judgment": None, "active": [], "next": f"Run {halted['status']}; nothing to do."}
    refs = refs or {}
    path = project / LEDGER
    entries = read_ledger(path)
    state = fishbone.inspect(project)
    integrated, blockers, observed = [], [], {}
    for row in state["jobs"]:
        job_id = row["id"]
        if row["status"] == "VERIFIED" or job_id not in entries:
            continue
        entry = entries[job_id]
        if entry.get("state") == "not_started":
            continue
        try:
            native = recover_dispatch(orca, project, job_id, entry)
        except (OSError, ValueError) as error:
            blockers.append((job_id, str(error)))
            continue
        observed[job_id] = native
        if native["dispatch_status"] == "completed" and native["outcome"] == "succeeded":
            try:
                if dry_run:
                    integrated.append({"job": job_id, "dispatch": native["dispatch"], "planned": True})
                else:
                    integrated.append(integrate_job(project, job_id, orca, verify_handoff,
                                                    ref=refs.get(job_id), observed=native))
            except (OSError, ValueError, subprocess.CalledProcessError) as error:
                blockers.append((job_id, str(error)))
    collected = []
    if not dry_run:
        collected, review_blockers = _observe_reviewers(project, orca, entries)
        blockers.extend(review_blockers)
    blocked_jobs = {job for job, _ in blockers}
    wave_result = run_wave(project, kit_root, orca, dry_run=dry_run, item=item,
                           observed={k: v for k, v in observed.items() if k not in blocked_jobs},
                           skip_plan_check=skip_plan_check)
    for job, reason in wave_result.get("blockers") or []:
        if (job, reason) not in blockers:
            blockers.append((job, reason))
    state = fishbone.inspect(project)
    entries = read_ledger(path)
    started = [r["job"] for r in wave_result["results"] if r.get("dispatch")]
    done = [item for item in integrated if item.get("merged") or item.get("closed")]
    progress = {"integrated": [i["job"] for i in done], "started": started, "collected": collected}
    if any(progress.values()):
        status = "progressed"
    elif blockers:
        status = "blocked"
    else:
        status = "idle"
    try:
        run = read_run(project)
    except (OSError, ValueError):
        run = {}
    step = None if dry_run else judgment(project, state, entries, run, blockers)
    if state.get("local_complete", state["complete"]):
        next_action = "All jobs verified. Finish the outcome or check final approval."
    elif started:
        next_action = "Wait for the dispatched workers."
    else:
        pending = {row["id"] for row in state["jobs"] if row["status"] != "VERIFIED"}
        reasons = [f"{job}: {reason}" for job, reason in wave_result["skipped"] if job in pending]
        next_action = "Jobs remain open. " + " | ".join(reasons or ["Inspect the pending attempts."])
    return {"status": status, "integrated": integrated, "wave": wave_result, "blockers": blockers,
            "progress": progress, "judgment": step, "classes": {key: classify(e) for key, e in entries.items()},
            "active": sorted(key for key, entry in entries.items() if is_active(entry)), "next": next_action}
