"""C1: repair known format slips in a worker's handoff and evidence before they are checked. Pure text in, text out."""

import re
from dataclasses import dataclass, field

from atlas_fishbone import _evidence_lines

MEDIA = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".mp4", ".mov")
OUTPUTS = re.compile(r"(##\s*1\.\s*Output Files Produced)([\s\S]*?)(?=\n##\s|\Z)")
ENTRY = re.compile(r"^(\s*[-*]\s*`)([^`]+)(`.*)$")
SUPPORTING = re.compile(r"^## Supporting evidence[^\n]*(?:\n(?!## )[^\n]*)*?(?=\n*(?:\n## |\Z))", re.M)
SPLIT_LABEL = re.compile(r"^\s*(?:[-*]\s+)?(?:\*\*)?(Check|Observed):(?:\*\*)?[ \t]*$")
# A following line that is its own field, heading, fence or pin is not a split value.
NOT_A_VALUE = re.compile(
    r"^\s*(?:[-*]\s+)?(?:\*\*[^*]+:\*\*|(?:Check|Observed|Result|Commit|Candidate|Base|SHA|Pin)\b[^:]*:|#|```)"
    r"|\b[0-9a-fA-F]{40}\b", re.I)
AUTOFIXES = re.compile(r"^## Auto-fixes[ \t]*(?:\n(?:- [^\n]*|[ \t]*)(?=\n|\Z))*\n?", re.M)


@dataclass
class NormalizeResult:
    handoff: str
    evidence: str
    fixes: list = field(default_factory=list)
    rejects: list = field(default_factory=list)


def _fix_outputs(handoff, declared, project_id, fixes):
    section = OUTPUTS.search(handoff)
    if not section:
        return handoff
    kept, moved = [], []
    prefix = f"projects/{project_id}/"
    for line in section[2].split("\n"):
        entry = ENTRY.match(line)
        if not entry or entry[2] in declared:
            kept.append(line)
            continue
        path = entry[2]
        plain = path.strip().replace("\\", "/")
        while plain.startswith("./"):
            plain = plain[2:]
        if plain.startswith(prefix):
            path = plain = plain[len(prefix):]
            line = entry[1] + path + entry[3]
            fixes.append(f"rewrote output path `{entry[2]}` to `{path}`")
        if plain not in declared and plain.lower().endswith(MEDIA):
            moved.append(line)
            fixes.append(f"moved `{path}` from Output Files to Supporting evidence")
        else:
            kept.append(line)
    handoff = handoff[:section.start(2)] + "\n".join(kept) + handoff[section.end(2):]
    if moved:
        block = "\n".join(moved)
        existing = SUPPORTING.search(handoff)
        if existing:
            handoff = f"{handoff[:existing.end()]}\n{block}{handoff[existing.end():]}"
        else:
            handoff = handoff.rstrip("\n") + f"\n\n## Supporting evidence\n{block}\n"
    return handoff


def _join_split_labels(evidence, fixes):
    lines = evidence.split("\n")
    index = 0
    while index < len(lines):
        label = SPLIT_LABEL.match(lines[index])
        if label:
            value = index + 1
            while value < len(lines) and not lines[value].strip():
                value += 1
            if value < len(lines) and not NOT_A_VALUE.search(lines[value]):
                text = re.sub(r"^[-*]\s+", "", lines[value].strip())
                lines[index:value + 1] = [f"{lines[index].rstrip()} {text}"]
                fixes.append(f"joined split `{label[1]}:` label with the value below it")
        index += 1
    return "\n".join(lines)


def normalize(handoff_text, evidence_text, declared_outputs, project_id):
    """Missing or empty outputs are the caller's check: this never touches the disk."""
    fixes = []
    # Files written on Windows may use CRLF; the repairs and checks below expect LF.
    handoff_text, evidence_text = (text.replace("\r\n", "\n") for text in (handoff_text, evidence_text))
    handoff = _fix_outputs(handoff_text, set(declared_outputs), project_id, fixes)
    evidence = _join_split_labels(evidence_text, fixes)
    results = re.findall(r"^Result:[ \t]*([^\n]+)", _evidence_lines(evidence), re.M)
    rejects = [] if [value.strip() for value in results] == ["PASS"] else ["evidence must record a single 'Result: PASS'"]
    return NormalizeResult(handoff, evidence, fixes, rejects)


def append_autofixes(evidence, fixes):
    """Add or replace the `## Auto-fixes` log. No new fixes leaves an earlier log in place."""
    if not fixes:
        return evidence
    section = "## Auto-fixes\n" + "".join(f"- {' '.join(fix.split())}\n" for fix in fixes)
    old = AUTOFIXES.search(evidence)
    if old:
        tail = evidence[old.end():]
        return evidence[:old.start()] + section + (f"\n{tail}" if tail else "")
    body = evidence.rstrip("\n")
    return f"{body}\n\n{section}" if body else section
