"""Validate a Big project's plan and derive readiness from on-disk evidence."""

import hashlib
import json
import os
import re
from graphlib import CycleError, TopologicalSorter
from pathlib import Path

from atlas_io import atomic_write_text, file_lock

BOARD = "FISHBONE.json"
OUTCOME_EVIDENCE = "verification/evidence/FISHBONE-OUTCOME.md"
MODE_LINE = "- **Execution Plan:** `FISHBONE.json`"


def enabled(project):
    board = project / BOARD
    brief = project / "BRIEF.md"
    return board.exists() or board.is_symlink() or (
        brief.is_file() and MODE_LINE in brief.read_text(encoding="utf-8", errors="replace").splitlines()
    )


def require_text(value, field):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be non-empty text")


def local_path(project, value):
    require_text(value, "File path")
    normalized = value.replace("\\", "/")
    path = Path(normalized)
    if not path.parts or path.is_absolute() or ".." in path.parts or path.as_posix() != normalized:
        raise ValueError(f"Expected a project-relative file path: {value}")
    base = project.resolve()
    target = base / path
    cur = base
    for part in path.parts:
        cur = cur / part
        if cur.is_symlink():
            raise ValueError(f"Use a direct project-local file path: {value}")
    if not target.resolve().is_relative_to(base):
        raise ValueError(f"Use a direct project-local file path: {value}")
    return target


REPO_PREFIX = "repo:"
RESERVED_REPO_ROOTS = {".git", ".atlas", ".atlas-fishbone"}
PROJECT_OUTPUT_ROOTS = {"artifacts", "FINAL_DELIVERABLE", "qa"}


def find_repo_root(project):
    """Find the enclosing Git repository root for project, or None if not in a git repo."""
    cur = Path(project).resolve()
    for candidate in (cur, *cur.parents):
        if (candidate / ".git").exists():
            return candidate
    return None


def resolve_output_path(project, value):
    """Resolve either a project-relative output (artifacts/, FINAL_DELIVERABLE/, qa/) or repo:<path>."""
    require_text(value, "File path")
    if value.startswith(REPO_PREFIX):
        rel = value[len(REPO_PREFIX):]
        repo = find_repo_root(project)
        if repo is None:
            raise ValueError(f"repo: output requires a git repository: {value}")
        target = local_path(repo, rel)
        first = target.relative_to(repo).parts[0]
        if first in RESERVED_REPO_ROOTS:
            raise ValueError(f"repo: output cannot target reserved directory {first}/: {value}")
        return target
    target = local_path(project, value)
    if target.relative_to(project.resolve()).parts[0] not in PROJECT_OUTPUT_ROOTS:
        raise ValueError(
            f"Output must be under artifacts/, FINAL_DELIVERABLE/, qa/, or prefixed with repo:: {value}"
        )
    return target


def load_plan(project):
    board = local_path(project, BOARD)
    if not board.is_file():
        raise ValueError(f"Create {BOARD} from templates/{BOARD} before starting Big work")

    data = json.loads(board.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{BOARD} must contain a JSON object")
    require_text(data.get("outcome"), "Project outcome")
    require_text(data.get("outcome_check"), "Project outcome check")

    brief = (project / "BRIEF.md").read_text(encoding="utf-8")
    section = re.search(r"^## 3\. Definition of Done[^\n]*\n(.*?)(?=^## |\Z)", brief, re.M | re.S)
    criteria = dict(re.findall(r"^- \[[ xX]\] `?(AC-\d{2,}):`?\s+([^\n]+)", section[1], re.M)) if section else {}
    if not criteria:
        raise ValueError("Record AC IDs and criteria in BRIEF.md §3 before validating the plan")

    if not isinstance(data.get("jobs"), list) or not data["jobs"]:
        raise ValueError("Plan at least one job")
    jobs = {}
    outputs = {}
    covered = set()
    for job in data["jobs"]:
        if not isinstance(job, dict):
            raise ValueError("Each job must be a JSON object")
        ident = job.get("id")
        if not isinstance(ident, str) or not re.fullmatch(r"FB-[0-9]{2,}", ident) or ident in jobs:
            raise ValueError(f"Invalid or duplicate job ID: {ident}")
        jobs[ident] = job
        for field in ("title", "owner", "check"):
            require_text(job.get(field), f"{ident} {field}")
        if not isinstance(job.get("needs"), dict):
            raise ValueError(f"{ident} needs must map prerequisite IDs to what this job uses")
        for need, reason in job["needs"].items():
            require_text(reason, f"{ident} dependency on {need}")
        if "waiting_on" in job:
            require_text(job["waiting_on"], f"{ident} waiting_on")

        ids = job.get("ac")
        if not isinstance(ids, list) or not ids or any(not isinstance(ac, str) or ac not in criteria for ac in ids):
            raise ValueError(f"{ident} needs one or more AC IDs from BRIEF.md §3")
        covered.update(ids)

        paths = job.get("outputs")
        if not isinstance(paths, list) or not paths:
            raise ValueError(f"{ident} needs at least one expected output file")
        for value in paths:
            try:
                path = resolve_output_path(project, value)
            except ValueError as err:
                raise ValueError(f"{ident} {err}") from err
            resolved = path.resolve()
            if resolved in outputs or any(resolved in other.parents or other in resolved.parents for other in outputs):
                raise ValueError(f"Overlapping output ownership at {value}")
            outputs[resolved] = ident

    missing = criteria.keys() - covered
    if missing:
        raise ValueError(f"Unmapped acceptance criteria: {', '.join(sorted(missing))}")
    for ident, job in jobs.items():
        unknown = job["needs"].keys() - jobs.keys()
        if unknown:
            raise ValueError(f"{ident} references unknown jobs: {', '.join(sorted(unknown))}")
    contracts = data.get("open_contracts", [])
    if not isinstance(contracts, list):
        raise ValueError("open_contracts must be a list")
    for index, contract in enumerate(contracts):
        if not isinstance(contract, dict):
            raise ValueError(f"open_contracts[{index}] must be an object")
        require_text(contract.get("contract"), f"open_contracts[{index}].contract")
        refs = contract.get("jobs")
        if not isinstance(refs, list) or not refs or any(not isinstance(ref, str) for ref in refs):
            raise ValueError(f"open_contracts[{index}].jobs must list one or more job IDs")
        unknown = set(refs) - jobs.keys()
        if unknown:
            raise ValueError(f"open_contracts[{index}].jobs references unknown jobs: {', '.join(sorted(unknown))}")
    try:
        order = tuple(TopologicalSorter({ident: job["needs"] for ident, job in jobs.items()}).static_order())
    except CycleError as error:
        raise ValueError(f"Circular job dependencies: {' → '.join(error.args[1])}") from error
    return data, jobs, criteria, order


def read_digest(path):
    digest = hashlib.sha256()
    with path.open("rb") as file:
        chunk = file.read(65536)
        if not chunk:
            raise ValueError(f"Empty file: {path}")
        while chunk:
            digest.update(chunk)
            chunk = file.read(65536)
    return digest.hexdigest()


def handoff_path(ident):
    return f"handoffs/HANDOFF-{ident}.md"


def evidence_path(ident):
    return f"verification/evidence/{ident}.md"


def report_path(ident):
    """The files-changed note templates/WORK-ORDER.md asks every code job to write."""
    return f"artifacts/{ident}.md"


def is_bookkeeping(ident, path):
    """Files a worker lists beside its outputs that are not scope creep: its handoff, report and evidence."""
    return path in {handoff_path(ident), report_path(ident)} or (
        path.startswith(f"verification/evidence/{ident}") and path[len(f"verification/evidence/{ident}"):][:1] in {".", "-"})


def _evidence_lines(text):
    """Accept the plain `Field: value` form and the markdown `- **Field:** `value`` form workers also write."""
    lines = []
    for line in text.splitlines():
        line = re.sub(r"^\s*[-*]\s+", "", line)
        line = re.sub(r"^\*\*(\w+):\*\*", r"\1:", line)
        match = re.match(r"^(\w+):[ \t]*`([^`]*)`[ \t]*$", line)
        lines.append(f"{match[1]}: {match[2]}" if match else line)
    return "\n".join(lines)


def receipt_path(project, ident):
    return local_path(project, f".atlas-fishbone/{ident}.json")


def _recorded_attempt(project, ident):
    ledger = project / ".atlas" / "wave.json"
    if not ledger.is_file():
        return None
    try:
        entries = json.loads(ledger.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    entry = entries.get(ident) if isinstance(entries, dict) else None
    if isinstance(entry, dict) and isinstance(entry.get("dispatch"), str) and entry["dispatch"]:
        return entry["dispatch"]
    return None


def fingerprint(project, job, criteria, rows, attempt=None):
    files = {path: read_digest(resolve_output_path(project, path)) for path in job["outputs"]}
    for path in (handoff_path(job["id"]), evidence_path(job["id"])):
        files[path] = read_digest(local_path(project, path))
    proof = {
        "job": job,
        "criteria": {ac: criteria[ac] for ac in job["ac"]},
        "prerequisites": {need: rows[need]["proof"] for need in job["needs"]},
        "files": files,
    }
    recorded = attempt if attempt is not None else _recorded_attempt(project, job["id"])
    if recorded:
        proof["attempt"] = recorded
    return proof


REMOTE_REQUIRES = {"release", "push", "deploy", "remote_merge"}
AGENT_VENDORS = {"claude": "anthropic", "codex": "openai", "antigravity": "google", "gemini": "google"}


def vendor_plan(project):
    """P3-R1: the reviewer and author agents `atlas plan-vendors` recorded on the board, or None."""
    data = json.loads((project / BOARD).read_text(encoding="utf-8"))
    return data.get("vendors") if isinstance(data.get("vendors"), dict) else None


def is_remote_job(job):
    """P2-R3: a job that needs a release, push, deploy or remote merge is outside local completion."""
    requires = job.get("requires") or []
    requires = [requires] if isinstance(requires, str) else requires
    return any(str(value).strip().lower() in REMOTE_REQUIRES for value in requires)


def inspect(project):
    data, jobs, criteria, order = load_plan(project)
    rows = {}
    for ident in order:
        job = jobs[ident]
        row = dict(job, status="READY", reason="Prerequisites verified")
        rows[ident] = row
        pending = [need for need in job["needs"] if rows[need]["status"] != "VERIFIED"]
        if job.get("waiting_on") or pending:
            row.update(status="BLOCKED", reason="; ".join(filter(None, (
                job.get("waiting_on"), f"Waiting for {', '.join(pending)}" if pending else "",
            ))))
            continue
        try:
            receipt = receipt_path(project, ident)
            if receipt.exists():
                proof = fingerprint(project, job, criteria, rows)
                if json.loads(receipt.read_text(encoding="utf-8")) != proof:
                    raise ValueError("Job, acceptance criteria, prerequisites, or evidence changed")
                digest = hashlib.sha256(json.dumps(proof, sort_keys=True).encode("utf-8")).hexdigest()
                row.update(status="VERIFIED", reason=evidence_path(ident), proof=digest)
        except (OSError, ValueError) as error:
            row.update(status="STALE", reason=str(error))
    return {
        "outcome": data["outcome"],
        "outcome_check": data["outcome_check"],
        "jobs": list(rows.values()),
        "next": next((ident for ident in jobs if rows[ident]["status"] in {"READY", "STALE"}), None),
        "complete": all(row["status"] == "VERIFIED" for row in rows.values()),
        "local_complete": all(row["status"] == "VERIFIED" or is_remote_job(row) for row in rows.values()),
        "dag": compute_dag_metrics(jobs, order),
    }


ROUTE_LINE = re.compile(r"^- \*\*Active Route:\*\*\s*`?(\w+)`?", re.M)
PLAN_REVIEW_LINE = re.compile(r"^- \*\*Plan review:\*\*\s*`?(\w+)`?", re.M | re.I)
RISK_LINE = re.compile(r"^- \*\*Risk:\*\*\s*`?(\w+)`?", re.M | re.I)
RISK_REVIEW = {
    "high": "Gauge final review required",
    "normal": "full suite and evidence; Owner checks for user-facing work; no Gauge final review",
    "low": "full suite and evidence only",
}


def brief_route(project):
    """Return the route recorded by `atlas init`; a board without one is treated as Big."""
    match = ROUTE_LINE.search((project / "BRIEF.md").read_text(encoding="utf-8"))
    return match[1].capitalize() if match else "Big"


def brief_risk(project):
    """R-10: the brief's `- **Risk:** high|normal|low`; missing means normal."""
    match = RISK_LINE.search((project / "BRIEF.md").read_text(encoding="utf-8"))
    risk = match[1].lower() if match else "normal"
    if risk not in RISK_REVIEW:
        raise ValueError(f"BRIEF.md: Risk must be high, normal or low, not {match[1]}")
    return risk


def plan_review_required(project):
    """R-04: Big always; Focused when open_contracts is non-empty or the brief requires it."""
    data, _jobs, _criteria, _order = load_plan(project)
    brief = (project / "BRIEF.md").read_text(encoding="utf-8")
    reasons = []
    if brief_route(project) == "Big":
        reasons.append("route:Big")
    if data.get("open_contracts"):
        reasons.append(f"open_contracts:{len(data['open_contracts'])}")
    override = PLAN_REVIEW_LINE.search(brief)
    if override and override[1].lower() == "required":
        reasons.append("brief:required")
    return {"required": bool(reasons), "reasons": reasons}


def board_shape(project):
    """R-04: digest of job IDs, output ownership and open_contracts; a second plan check needs it to change."""
    data = json.loads(local_path(project, BOARD).read_text(encoding="utf-8"))
    jobs = {str(job.get("id")): sorted(map(str, job.get("outputs") or []))
            for job in data.get("jobs") or [] if isinstance(job, dict)}
    shape = {"jobs": jobs, "open_contracts": data.get("open_contracts") or []}
    return hashlib.sha256(json.dumps(shape, sort_keys=True).encode("utf-8")).hexdigest()


def compute_dag_metrics(jobs, order):
    """Compute critical path length, parallelism width, and straight-chain warning (§4.1)."""
    depths = {}
    for ident in order:
        needs = jobs[ident].get("needs") or {}
        depths[ident] = 1 + max((depths[n] for n in needs), default=0)
    levels = {}
    for ident, depth in depths.items():
        levels.setdefault(depth, []).append(ident)
    critical_path = max(depths.values(), default=0)
    max_width = max((len(ids) for ids in levels.values()), default=0)
    parallel_jobs = sum(len(ids) for ids in levels.values() if len(ids) > 1)
    warnings = []
    if len(jobs) >= 3 and max_width == 1:
        warnings.append(
            f"Board is a straight chain of {len(jobs)} jobs (critical path={critical_path}, max parallelism=1); consider widening."
        )
    return {
        "critical_path_length": critical_path,
        "max_parallelism": max_width,
        "parallel_jobs": parallel_jobs,
        "warnings": warnings,
    }


def lint_plan(project, kit_root=None):
    """Enforce v5 §4.1 job size limits, DAG acyclicity, exclusive outputs, and bot tool compatibility."""
    errors = []
    warnings = []
    try:
        data, jobs, criteria, order = load_plan(project)
    except ValueError as err:
        return {"valid": False, "errors": [str(err)], "warnings": [], "dag": None}

    dag = compute_dag_metrics(jobs, order)
    warnings.extend(dag["warnings"])

    bot_profiles = {}
    bot_supports_tool = None
    if kit_root is not None:
        try:
            import atlas_bots as bots_mod
            bot_profiles = bots_mod.load_all_bots(Path(kit_root), include_optional=True)
            bot_supports_tool = bots_mod.bot_supports_tool
        except Exception:
            bot_profiles = {}

    for ident, job in jobs.items():
        if not is_remote_job(job):
            for need in job["needs"]:
                if is_remote_job(jobs[need]):
                    errors.append(f"local job {ident} depends on remote job {need}")

    vendors = data.get("vendors") or {}
    reviewer = vendors.get("reviewer") or {}
    if reviewer and not reviewer.get("accepted_same_vendor"):
        author_vendors = {AGENT_VENDORS.get(agent) for agent in (vendors.get("authors") or {}).values()}
        if reviewer.get("vendor") in author_vendors:
            errors.append(f"vendors: reviewer vendor {reviewer.get('vendor')} is also an author vendor")

    bones = {}
    for ident, job in jobs.items():
        title = str(job.get("title") or "")
        if re.search(r"\band\b", title, re.IGNORECASE):
            errors.append(f"{ident}: title contains 'and' — split into 1 verifiable outcome per job")
        if len(job.get("outputs") or []) > 3:
            errors.append(f"{ident}: has {len(job['outputs'])} outputs (max 3)")
        inputs = job.get("inputs") or []
        if not isinstance(inputs, list):
            errors.append(f"{ident}: inputs must be a list")
        elif len(inputs) > 5:
            errors.append(f"{ident}: has {len(inputs)} inputs (max 5)")
        if len(job.get("ac") or []) > 2:
            errors.append(f"{ident}: maps {len(job['ac'])} AC IDs (max 2)")
        check_str = str(job.get("check") or "").strip()
        if "\n" in check_str:
            errors.append(f"{ident}: check must be a single command or named inspection")
        elif check_str:
            parts = [p.strip() for p in re.split(r"&&|;", check_str) if p.strip()]
            hollow = re.compile(
                r"^(?::|true|exit\s+0|echo(?:\s|$)|printf(?:\s|$)|test\s+-[efsd](?:\s|$)|\[\s+-[efsd]\s|ls(?:\s|$)|stat(?:\s|$))",
                re.IGNORECASE,
            )
            if parts and all(hollow.match(p) for p in parts):
                errors.append(f"{ident}: check '{check_str}' is hollow (no-op or existence-only) — verify real behavior")
        est = job.get("est_minutes")
        if est is not None:
            if not isinstance(est, (int, float)) or est > 30:
                errors.append(f"{ident}: est_minutes={est} exceeds 30 min — split the job")
        bone = job.get("bone")
        if bone:
            bones.setdefault(str(bone), []).append(ident)
        owner_key = str(job.get("owner") or "").strip().lower()
        if bot_profiles:
            if owner_key not in bot_profiles:
                errors.append(f"{ident}: unknown bot owner '{job.get('owner')}' (must match a bots/*.yaml profile)")
            else:
                prof = bot_profiles[owner_key]
                for req_tool in job.get("tools_needed") or []:
                    if bot_supports_tool and not bot_supports_tool(prof, str(req_tool)):
                        errors.append(
                            f"{ident}: bot '{owner_key}' lacks required tool '{req_tool}' — re-cut by tool boundary"
                        )

    for bone_name, bone_jobs in bones.items():
        if len(bone_jobs) > 5:
            errors.append(
                f"Bone '{bone_name}' has {len(bone_jobs)} jobs (max 5) — extract to FISHBONE-{bone_name}.json"
            )

    risk = None
    try:
        risk = brief_risk(project)
    except ValueError as err:
        errors.append(str(err))

    return {
        "valid": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
        "dag": dag,
        "plan_review": plan_review_required(project),
        "risk": risk and {"level": risk, "review": RISK_REVIEW[risk]},
    }


def verification_proof(project, ident, verify_handoff, attempt=None, *, state=None):
    state = inspect(project) if state is None else state
    rows = {job["id"]: job for job in state["jobs"]}
    if ident not in rows:
        raise ValueError(f"Unknown job: {ident}")
    if rows[ident]["status"] == "BLOCKED":
        raise ValueError(rows[ident]["reason"])
    _, jobs, criteria, _ = load_plan(project)
    job = jobs[ident]
    handoff = local_path(project, handoff_path(ident))
    proof = fingerprint(project, job, criteria, rows, attempt=attempt)
    handoff_text = handoff.read_text(encoding="utf-8")
    match = re.search(r"^-\s*\*\*Workstream / Task ID:\*\*\s*`?([\w-]+)`?\s*$", handoff_text, re.M)
    if not match or match[1] != ident:
        raise ValueError(f"Handoff must identify job {ident} exactly")
    result = verify_handoff(project, handoff)
    if not result["verified"]:
        raise ValueError("; ".join(result["issues"]))
    listed = {item["path"] for item in result["checked_outputs"]}
    declared = set(job["outputs"])
    if {path for path in listed if path in declared or not is_bookkeeping(ident, path)} != declared:
        raise ValueError(f"Handoff for {ident} includes outputs outside the plan")
    verify_evidence(project, evidence_path(ident), job["check"])
    return proof


def record_verification(project, ident, verify_handoff, attempt=None):
    proof = verification_proof(project, ident, verify_handoff, attempt)
    write_receipt(receipt_path(project, ident), proof, evidence_path(ident))


def verify_evidence(project, relative_path, planned_check):
    evidence = _evidence_lines(local_path(project, relative_path).read_text(encoding="utf-8"))
    if [value.strip() for value in re.findall(r"^Result:[ \t]*([^\n]+)", evidence, re.M)] != ["PASS"]:
        raise ValueError(f"{relative_path} must record a single 'Result: PASS' after verification")
    for field in ("Check", "Observed"):
        if not re.search(rf"^{field}:[ \t]*[^ \t\n][^\n]*$", evidence, re.M):
            raise ValueError(f"{relative_path} must record '{field}: …'")

    checks = [value.strip() for value in re.findall(r"^Check:[ \t]*([^\n]+)", evidence, re.M)]
    if checks != [planned_check.strip()]:
        raise ValueError(f"{relative_path} must record the planned check: {planned_check}")


def outcome_proof(project, state, package_digest, candidate=None):
    return {
        "candidate": candidate,
        "outcome": state["outcome"],
        "check": state["outcome_check"],
        "jobs": {job["id"]: job["proof"] for job in state["jobs"] if not is_remote_job(job)},
        "package": package_digest,
        "files": {OUTCOME_EVIDENCE: read_digest(local_path(project, OUTCOME_EVIDENCE))},
    }


def write_receipt(receipt, proof, evidence_key):
    receipt.parent.mkdir(parents=True, exist_ok=True)
    with file_lock(receipt):
        if receipt.is_file():
            try:
                previous = json.loads(receipt.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                previous = None
            previous_files = previous.get("files") if isinstance(previous, dict) else None
            if (
                isinstance(previous_files, dict)
                and previous != proof
                and previous_files.get(evidence_key) == proof["files"][evidence_key]
            ):
                raise ValueError(f"Replay the check and refresh {evidence_key} before recording this receipt")

        atomic_write_text(receipt, json.dumps(proof, indent=2, sort_keys=True) + "\n")


def finish(project, state, package_digest, candidate=None):
    if not state.get("local_complete", state["complete"]):
        raise ValueError("Close all Fishbone jobs before recording the outcome check")
    verify_evidence(project, OUTCOME_EVIDENCE, state["outcome_check"])
    proof = outcome_proof(project, state, package_digest, candidate)
    write_receipt(receipt_path(project, "outcome"), proof, OUTCOME_EVIDENCE)


def outcome_receipt(project, state, package_digest, candidate=None):
    if not state.get("local_complete", state["complete"]):
        raise ValueError("The Fishbone plan has unverified jobs")
    receipt = receipt_path(project, "outcome")
    try:
        data = receipt.read_bytes()
        saved = json.loads(data)
        if isinstance(saved, dict) and candidate is None:
            saved["candidate"] = None
        if saved == outcome_proof(project, state, package_digest, candidate):
            return hashlib.sha256(data).hexdigest()
    except (FileNotFoundError, ValueError):
        pass
    raise ValueError("Replay the project outcome check and run atlas fishbone finish before Gauge review")
