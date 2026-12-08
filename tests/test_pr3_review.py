"""PR 3: reviewer vendor reservation, the single reviewer gate, review evidence, rounds and drift."""

import functools
import importlib.machinery
import importlib.util
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import harness
from harness import KIT_ROOT, Rig, board, forge, git

# Roles these tests were written against: (agent, model tier). The owner edits bots/ and models.json freely.
FIXTURE_ROLES = {
    "atlas": ("claude", "deep"), "forge": ("codex", "balanced"), "gauge": ("antigravity", "review-xvendor"),
    "scout": ("antigravity", "fast"), "quill": ("antigravity", "balanced"), "vex": ("antigravity", "deep"),
}
FIXTURE_TIERS = {
    tier: {"antigravity": gemini, "claude": claude} for tier, gemini, claude in (
        ("fast", "gemini-4-hydrogen-medium", "claude-haiku-5-5"),
        ("balanced", "gemini-4-carbon-medium", "claude-sonnet-5-5"),
        ("deep", "gemini-4-neon-high", "claude-opus-5-5"),
        ("review-xvendor", "gemini-4-neon-high", "claude-opus-5-5"))
}


@functools.lru_cache(maxsize=None)
def _fixture_kit():
    tmp = tempfile.TemporaryDirectory()  # cached with the path; removed at interpreter exit
    kit = Path(tmp.name) / "kit"
    for name in ("bin", "bots", "skills", "templates"):
        shutil.copytree(KIT_ROOT / name, kit / name, ignore=shutil.ignore_patterns("__pycache__"))
    for path in KIT_ROOT.iterdir():
        if path.is_file() and path.name != ".git":
            shutil.copy2(path, kit / path.name)
    (kit / "models.json").write_text(json.dumps({"tiers": FIXTURE_TIERS, "mcp_servers": {}}), encoding="utf-8")
    for path in (kit / "bots").rglob("*.json"):
        profile = json.loads(path.read_text(encoding="utf-8"))
        profile["agent"], profile["model"] = FIXTURE_ROLES[profile["name"]]
        if profile["name"] == "atlas":
            profile["effort"] = "medium"
        path.write_text(json.dumps(profile), encoding="utf-8")
    return tmp, kit


def pin_roles(case, module):
    """Run `module.ATLAS` from a kit copy with fixture roles for the duration of one test."""
    patcher = mock.patch.object(module, "ATLAS", [sys.executable, str(_fixture_kit()[1] / "bin" / "atlas")])
    patcher.start()
    case.addCleanup(patcher.stop)

CHECK = "- CHK-01: Output reads correctly\n"


def load_cli():
    loader = importlib.machinery.SourceFileLoader("atlas_cli", str(KIT_ROOT / "bin" / "atlas"))
    spec = importlib.util.spec_from_loader("atlas_cli", loader)
    module = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(KIT_ROOT / "bin"))
    loader.exec_module(module)
    return module


def report(candidate, verdict="APPROVED", checks="- CHK-01: PASS — read FINAL_DELIVERABLE/result.md\n", round_=1):
    return (f"# QA Review\n- **Round:** `{round_} of 2`\n- **Candidate:** `{candidate}`\n"
            f"- **Verdict:** `{verdict}`\n\n## Checks\n{checks}")


class ReviewRig(Rig):
    def ready(self, checks=CHECK, order_extra=""):
        self.atlas("wave", self.project)
        self.work("FB-01")
        self.json("resume", self.project, "--json")
        (self.project / "orders" / "REVIEW-1.md").write_text(
            f"Review the result.\n{order_extra}\n## Required checks\n{checks}", encoding="utf-8")
        return self.finish_outcome()

    def complete(self, key, text, noise=0, dispatch=None, settle=True):
        """The reviewer sends worker_done; with `settle`, Atlas then handles it as a fresh settlement."""
        entry = self.ledger()[key]
        path = self.project / entry["report"]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        self.set_dispatch(entry["dispatch"], "completed", live=False)
        handle = self.state()["dispatches"][entry["dispatch"]]["handle"]
        payload = {"dispatchId": dispatch or entry["dispatch"], "taskId": entry["task_id"], "outcome": "succeeded",
                   "reportPath": str(path)}
        done = {"id": f"msg_done_{key}", "type": "worker_done", "run_id": entry["run_id"], "from_handle": handle,
                "payload": json.dumps(payload)}
        filler = [{"id": f"msg_{n}", "type": "status", "run_id": entry["run_id"], "from_handle": "x", "payload": "{}"}
                  for n in range(noise)]
        self.update(lambda s: s.__setitem__("inbox", [m for m in s.get("inbox", []) if m["id"] != done["id"]]
                                            + [done] + filler))
        if settle:
            self.resettle(key)
        return path

    def resettle(self, key):
        ledger = self.ledger()
        entry = ledger[key]
        for name in ("report_settled", "report_message", "completion_message", "report_digest"):
            entry.pop(name, None)
        (entry.get("report_sha256") or {}).pop(entry["dispatch"], None)
        (self.project / ".atlas" / "wave.json").write_text(json.dumps(ledger), encoding="utf-8")
        self.atlas("resume", self.project)

    def approval(self):
        result = self.atlas("approval", self.project, "--json")
        return result.returncode, json.loads(result.stdout)

    def review_starts(self):
        return [c for c in self.calls("worker-start") if "REVIEW" in " ".join(c)]


class VendorTests(unittest.TestCase):
    def setUp(self):
        pin_roles(self, harness)

    def tearDown(self):
        self.rig.close()

    def plan(self):
        result, data = self.rig.json("plan-vendors", self.rig.project, "--json")
        return result, data

    def assert_independent(self, data):
        """The reserved reviewer's vendor wrote none of the board's jobs."""
        vendors = {"codex": "openai", "claude": "anthropic", "antigravity": "google"}
        authors = {vendors[data["authors"][job["owner"].lower()]] for job in self.rig.board["jobs"]}
        self.assertNotIn(data["reviewer"]["vendor"], authors)

    def test_reserve_third_vendor(self):
        self.rig = Rig(board(forge("FB-01")))
        result, data = self.plan()
        self.assertEqual(result.returncode, 0, result.stderr)
        # Only Forge (openai) is on the board, so Gauge's own vendor is free.
        self.assertEqual(data["reviewer"], {"agent": "antigravity", "model": "gemini-4-neon-high", "vendor": "google"})
        self.assert_independent(data)
        saved = json.loads((self.rig.project / "FISHBONE.json").read_text())["vendors"]
        self.assertEqual(saved["reviewer"]["vendor"], "google")
        self.assertEqual(saved["authors"]["forge"], "codex")
        self.assertEqual(self.rig.calls("worker-start"), [])  # no probe launch
        self.assertTrue(self.rig.json("fishbone", "lint", self.rig.project, "--json")[1]["valid"])

    def test_two_vendors_reassign_authors(self):
        # Both installed vendors write, so someone has to move to free one for review.
        self.rig = Rig(board(forge("FB-01", owner="Scout"), forge("FB-02")))
        self.rig.update(lambda s: s.__setitem__("installed", ["codex", "antigravity", "claude-agent-teams"]))
        result, data = self.plan()
        self.assertEqual(data["reviewer"]["agent"], "antigravity")
        self.assertEqual(set(data["authors"].values()), {"codex"})
        self.assert_independent(data)
        self.assertTrue(self.rig.json("fishbone", "lint", self.rig.project, "--json")[1]["valid"])
        self.rig.commit("vendors")
        self.rig.atlas("wave", self.rig.project)
        agents = [c[c.index("--agent") + 1] for c in self.rig.calls("worker-start")]
        self.assertEqual(agents, ["codex", "codex"])  # the Scout moved off google

    def test_vendor_fallback_and_single_gate(self):
        self.rig = Rig(board(forge("FB-01")))
        self.rig.update(lambda s: s.__setitem__("installed", None))
        result, data = self.plan()
        self.assertEqual(result.returncode, 0)
        self.assertEqual(data["discovery"], "unavailable")
        self.assertEqual(self.rig.calls("gate-create"), [])

        self.rig.update(lambda s: s.__setitem__("installed", ["codex"]))
        for _ in range(2):
            result, data = self.plan()
            self.assertEqual(result.returncode, 1)
            self.assertIsNone(data["reviewer"])
        self.assertEqual(len(self.rig.calls("task-create")), 1)
        self.assertEqual(len(self.rig.calls("gate-create")), 1)
        gate = self.rig.calls("gate-create")[0]
        self.assertEqual(len(json.loads(gate[gate.index("--options") + 1])), 3)
        self.assertEqual(self.rig.calls("worker-start"), [])
        saved = self.rig.run_state()["reviewer_gate"]
        self.assertTrue(saved["task_request"] and saved["gate_request"] and saved["gate_id"])

    def test_reserved_reviewer_launch_failure_gates_once(self):
        self.rig = rig = ReviewRig(board(forge("FB-01")))
        _result, data = self.plan()
        self.assert_independent(data)
        rig.commit("vendors")
        rig.ready()
        # claude is gone and codex wrote the work: the reserved antigravity is the only reviewer left.
        rig.update(lambda s: s.update(installed=["codex", "antigravity"], reject_next_start=True))
        for _ in range(2):
            self.assertEqual(rig.atlas("review", rig.project).returncode, 2)
        self.assertEqual(len(rig.calls("gate-create")), 1)
        agents = [c[c.index("--agent") + 1] for c in rig.review_starts()]
        self.assertEqual(agents, ["antigravity"])  # no fallback to an author vendor


class ReviewTests(unittest.TestCase):
    def setUp(self):
        pin_roles(self, harness)
        self.rig = ReviewRig(board(forge("FB-01")))

    def tearDown(self):
        self.rig.close()

    def test_review_evidence_fail_closed_matrix(self):
        rig = self.rig
        early = rig.atlas("review", rig.project)
        self.assertEqual(early.returncode, 2)  # nothing is locally complete yet
        self.assertEqual(rig.review_starts(), [])

        candidate = rig.ready(order_extra="Browser: required\n")
        missing_browser = rig.atlas("review", rig.project)
        self.assertIn("Browser:", missing_browser.stderr)
        (rig.project / "orders" / "REVIEW-1.md").write_text(
            "Review.\nBrowser: required\n## Required checks\n- CHK-01: Output reads correctly\n"
            "- CHK-02: Browser: the page shows the result\n", encoding="utf-8")
        candidate = rig.finish_outcome()
        self.assertEqual(rig.atlas("review", rig.project).returncode, 0)
        both = "- CHK-01: PASS — read result.md\n- CHK-02: PASS — screenshot qa/page.png\n"
        cases = [
            (report(candidate, checks="- CHK-01: PASS — read result.md\n"), "INCOMPLETE_REVIEW"),
            (report(candidate, checks="- CHK-01: PASS — read result.md\n- CHK-02: PASS — \n"), "INCOMPLETE_REVIEW"),
            (report(candidate, checks=both).replace("`APPROVED`", "`APPROVED` | `CHANGES_REQUIRED`"),
             "INCOMPLETE_REVIEW"),
            (report(candidate, checks=both) + f"- **Candidate:** `{candidate}`\n", "INCOMPLETE_REVIEW"),
            (report(candidate, checks=both.replace("CHK-02: PASS", "CHK-02: FAIL")), "CONTRADICTORY_REVIEW"),
        ]
        for text, code in cases:
            with self.subTest(code=code, text=text[-80:]):
                rig.complete("REVIEW-1", text)
                self.assertEqual(rig.approval()[1]["code"], code)
        good = report(candidate, checks=both)
        rig.complete("REVIEW-1", good, dispatch="ctx_999")
        self.assertIn("not found", rig.approval()[1]["message"])  # wrong dispatch in the completion
        path = rig.complete("REVIEW-1", good)
        code, data = rig.approval()
        self.assertEqual((code, data["code"]), (0, "APPROVED"))
        path.write_text(good + "edited\n", encoding="utf-8")
        self.assertNotEqual(rig.approval()[0], 0)  # report changed after collection
        path.write_text(good, encoding="utf-8")
        git(rig.repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "--allow-empty", "-qm", "later")
        self.assertEqual(rig.approval()[1]["code"], "STALE_APPROVAL")

    def test_completion_recovery_beyond_first_page(self):
        rig = self.rig
        candidate = rig.ready()
        rig.atlas("review", rig.project)
        rig.complete("REVIEW-1", report(candidate), noise=101)
        code, data = rig.approval()
        self.assertEqual((code, data["code"]), (0, "APPROVED"))
        limits = [c[c.index("--limit") + 1] for c in rig.calls("inbox")]
        self.assertEqual(limits, ["100", "200"])
        starts = len(rig.calls("worker-start"))
        rig.atlas("review", rig.project)
        self.assertEqual(len(rig.calls("worker-start")), starts)

    def test_review_dedup_and_round_guards(self):
        rig = self.rig
        candidate = rig.ready()
        for _ in range(2):
            rig.atlas("review", rig.project)
        self.assertEqual(len(rig.review_starts()), 1)
        rig.complete("REVIEW-1", report(candidate, verdict="CHANGES_REQUIRED"))
        self.assertEqual(rig.approval()[1]["code"], "CHANGES_REQUIRED")
        same = rig.atlas("review", rig.project, "--round", "2")
        self.assertIn("revised candidate", same.stderr)  # same sha
        third = rig.atlas("review", rig.project, "--round", "3")
        self.assertIn("escalate: two rounds used", third.stderr)
        self.assertEqual(len(rig.review_starts()), 1)

    def test_round_two_requires_changes_requested(self):
        rig = self.rig
        candidate = rig.ready()
        rig.atlas("review", rig.project)
        rig.complete("REVIEW-1", report(candidate))
        rig.approval()
        (rig.project / "FINAL_DELIVERABLE" / "extra.md").write_text("more", encoding="utf-8")
        rig.finish_outcome()
        refused = rig.atlas("review", rig.project, "--round", "2")
        self.assertIn("changes requested", refused.stderr)

    def test_round_two_scope(self):
        rig = self.rig
        checks = ("- CHK-01: Parser output [paths: src/parser.py]\n- CHK-02: Docs read well [paths: docs/]\n"
                  "- CHK-03: Browser: page shows rows [paths: web/]\n")
        candidate = rig.ready(checks=checks)
        rig.atlas("review", rig.project)
        rows = "".join(f"- CHK-0{n}: PASS — ok\n" for n in (1, 2, 3))
        rig.complete("REVIEW-1", report(candidate, verdict="CHANGES_REQUIRED", checks=rows))
        rig.approval()
        (rig.repo / "src").mkdir()
        (rig.repo / "src" / "parser.py").write_text("fixed", encoding="utf-8")
        rig.finish_outcome()
        result = rig.atlas("review", rig.project, "--round", "2")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        second = rig.ledger()["REVIEW-2"]
        self.assertEqual(second["required_checks"], ["CHK-01"])
        spec = (rig.project / second["spec_path"]).read_text(encoding="utf-8")
        self.assertIn("- src/parser.py", spec)
        self.assertNotIn("CHK-02", spec)
        self.assertNotIn("CHK-03", spec)
        # A UI path change pulls in every Browser check.
        cli = load_cli()
        first = rig.ledger()["REVIEW-1"]
        (rig.repo / "web").mkdir()
        (rig.repo / "web" / "index.html").write_text("<p>rows</p>", encoding="utf-8")
        head = rig.commit("ui")
        changed, scoped = cli.round_two_scope(rig.project, first, head)
        self.assertIn("web/index.html", changed)
        self.assertIn("CHK-03", scoped)
        self.assertNotIn("CHK-02", scoped)


class ReportParseTests(unittest.TestCase):
    def test_plain_fields_parse_but_unknown_verdict_blocks(self):
        # Live run A: the reviewer wrote '- Candidate: <sha>' and '- Verdict: PASS'.
        import tempfile
        cli = load_cli()
        sha = "5301df4f8eabb04933828ce9be541a7464e9b56c"
        with tempfile.TemporaryDirectory() as tmp:
            report = Path(tmp) / "REVIEW-round-1.md"
            report.write_text(f"# R\n\n- Candidate: {sha}\n- Verdict: PASS\n", encoding="utf-8")
            parsed = cli.parse_review_report(report)
            self.assertEqual((parsed["candidate_commit"], parsed["verdict"]), (sha, "UNKNOWN"))
            report.write_text(f"- Round: `1 of 2`\n- Candidate: `{sha}`\n- Verdict: APPROVED\n", encoding="utf-8")
            self.assertEqual(cli.parse_review_report(report)["verdict"], "APPROVED")


class DriftTests(unittest.TestCase):
    def test_doctor_detects_skill_and_asset_drift(self):
        self.rig = rig = Rig(board(forge("FB-01")))
        self.addCleanup(rig.close)
        sys.path.insert(0, str(KIT_ROOT))
        import install
        skill = rig.root / "skill"
        install.install(copy_mode=True, skill_dest=skill, bin_dest=rig.root / "bin", skip_doctor=True)
        env = {"ATLAS_SKILL_DIR": str(skill)}
        self.assertIn("PARITY: OK", rig.atlas("doctor", env=env).stdout)
        original = (skill / "SKILL.md").read_text(encoding="utf-8")
        (skill / "SKILL.md").write_text(original + "\nlocal edit\n", encoding="utf-8")
        self.assertIn("PARITY: DRIFT (SKILL.md (diverged))", rig.atlas("doctor", env=env).stdout)
        (skill / "SKILL.md").write_text(original, encoding="utf-8")
        template = skill / "templates" / "QA-REVIEW.md"
        template.write_text(template.read_text(encoding="utf-8") + "edit\n", encoding="utf-8")
        out = rig.atlas("doctor", env=env).stdout
        self.assertIn("PARITY: DRIFT (templates/QA-REVIEW.md (diverged))", out)
        self.assertNotIn("SKILL.md (diverged)", out)


if __name__ == "__main__":
    unittest.main()
