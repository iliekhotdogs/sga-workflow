"""C7: owner checks go to the owner, not Gauge. Pure functions: no file, git or Orca I/O."""

from __future__ import annotations

import re
from typing import NamedTuple

_HEADING = re.compile(r"## Required checks\s*$")
_OWNER = re.compile(r"- (CHK-\d{2}):\s*Owner:(.*)$", re.S)


class OwnerQuestion(NamedTuple):
    id: str
    question: str


def split_checks(review_order_text: str) -> tuple[str, list[OwnerQuestion]]:
    """Return the Gauge packet (order text minus Owner lines) and the owner questions."""
    kept, questions, in_checks = [], [], False
    for line in review_order_text.splitlines(True):
        if line.startswith("## "):
            in_checks = bool(_HEADING.match(line))
        match = in_checks and _OWNER.match(line)
        if not match:
            kept.append(line)
            continue
        question = match.group(2).strip()
        if not question:
            raise ValueError(f"INCOMPLETE_REVIEW_ORDER: {match.group(1)} has an empty Owner question")
        questions.append(OwnerQuestion(match.group(1), question))
    return "".join(kept), questions


def gate_key(project_id: str, candidate: str, round: int) -> str:
    return f"owner-check:{project_id}:{candidate}:round-{round}"


def gate_body(questions: list[OwnerQuestion], evidence_paths: list[str]) -> str:
    lines = ["Owner check. Answer yes only if every question is a yes."]
    lines += [f"- {ident}: {question}" for ident, question in questions]
    lines += ["Evidence:", *([f"- {path}" for path in evidence_paths] or ["- none recorded"])]
    # One line: a Windows `orca.cmd` shim drops an argument's text after its first newline.
    return " ".join(lines)


def approval_decision(gauge_verdict: str, gauge_candidate: str, gate: dict | None, frozen_candidate: str,
                      round: int, has_owner_checks: bool) -> tuple[bool, str]:
    """Approve only the frozen candidate: Gauge APPROVED, plus an owner yes for that candidate and round."""
    if gauge_verdict != "APPROVED":
        return False, f"Gauge verdict is {gauge_verdict}"
    if gauge_candidate != frozen_candidate:
        return False, "Gauge reviewed a different candidate"
    if not has_owner_checks:
        return True, "Gauge APPROVED; no owner checks"
    if not gate:
        return False, "Owner gate is missing"
    if gate.get("candidate") != frozen_candidate:
        return False, "Owner gate is for a different candidate"
    if gate.get("round") != round:
        return False, "Owner gate is for a different round"
    if gate.get("resolution") != "yes":
        return False, "Owner gate is pending" if gate.get("resolution") is None else "Owner did not answer yes"
    return True, "Gauge APPROVED and owner answered yes"
