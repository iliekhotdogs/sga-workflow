"""FB-03: CLI wiring for reviewer fallback, retried reviews, freeze exclusions, resume state and owner checks."""

import json
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import harness
from harness import KIT_ROOT, board, forge, git
from test_pr3_review import ReviewRig, pin_roles, report

sys.path.insert(0, str(KIT_ROOT / "bin"))
import atlas_state  # noqa: E402

# The shared fake has no gate-list and can reject only the next launch; add both here.
_BODY, _END = harness.FAKE_ORCA.rsplit('fail(f"unexpected {args}")', 1)
_BODY = _BODY.replace('"provider": {"model": d.get("model")}',
                      '"provider": {"id": d.get("provider"), "model": d.get("model")}')
FAKE = _BODY.replace(
    'if state.get("reject_next_start"):',
    'if state.get("reject_next_start") or flag("--agent") in state.get("reject_agents", []):') + '''
if verb == "gate-list":
    respond({"runId": flag("--run"), "gates": [
        {"id": g["id"], "task_id": g["task"], "status": "resolved" if g.get("resolution") else "pending",
         "resolution": g.get("resolution")} for g in state.get("gates", []) if g["task"] == flag("--task")]})
fail(f"unexpected {args}")
'''

GAUGE = "- CHK-01: Output reads correctly\n"
OWNER = ("- CHK-02: Owner: Does the jump feel good?\n"
         "- CHK-03: Owner: Is the colour calm enough?\n")
SHOT = "verification/evidence/jump.png"


class CliRig(ReviewRig):
    def work(self, ident, **kwargs):
        super().work(ident, **kwargs)
        (self.project / SHOT).write_bytes(b"png")
        with open(self.project / "verification" / "evidence" / f"{ident}.md", "a", encoding="utf-8") as evidence:
            evidence.write(f"Screenshot: {SHOT}\n")

    def answer(self, gate, resolution):
        self.update(lambda s: next(g for g in s["gates"] if g["id"] == gate).update(resolution=resolution))

    def review_agents(self):
        return [c[c.index("--agent") + 1] for c in self.review_starts()]


class Base(unittest.TestCase):
    PINNED = True

    def setUp(self):
        if self.PINNED:
            pin_roles(self, harness)
        patcher = mock.patch.object(harness, "FAKE_ORCA", FAKE)
        patcher.start()
        self.addCleanup(patcher.stop)

    def make(self, *jobs):
        self.rig = rig = CliRig(board(*(jobs or [forge("FB-01")])))
        self.addCleanup(rig.close)
        return rig


class FallbackTests(Base):
    def test_not_started_reviewer_falls_back_to_next_eligible_vendor(self):
        rig = self.make()
        rig.ready()
        rig.update(lambda s: s.__setitem__("reject_agents", ["antigravity"]))
        result = rig.atlas("review", rig.project)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(rig.review_agents(), ["antigravity", "claude"])  # codex wrote the work
        self.assertEqual(rig.ledger()["REVIEW-1"]["agent"], "claude")
        self.assertEqual(rig.calls("gate-create"), [])

    def test_exhaustion_opens_availability_gate_once(self):
        rig = self.make()
        rig.ready()
        rig.update(lambda s: s.__setitem__("reject_agents", ["antigravity", "claude"]))
        for _ in range(2):
            result = rig.atlas("review", rig.project)
            self.assertEqual(result.returncode, 2, result.stdout)
        self.assertEqual(len(rig.calls("gate-create")), 1)
        self.assertEqual(rig.review_agents(), ["antigravity", "claude"])

    def test_missing_reviewer_is_not_launched(self):
        rig = self.make()
        rig.ready()
        rig.update(lambda s: s.__setitem__("installed", ["codex", "claude"]))
        self.assertEqual(rig.atlas("review", rig.project).returncode, 0)
        self.assertEqual(rig.review_agents(), ["claude"])


class GoogleAuthorTests(Base):
    PINNED = False  # needs the committed gemini tier

    def launch(self, author):
        rig = self.make(forge("FB-01", agent=author))
        rig.ready()
        rig.update(lambda s: s.__setitem__("installed", ["antigravity", "gemini"]))
        return rig, rig.atlas("review", rig.project)

    def test_gemini_is_ineligible_for_antigravity_author(self):
        rig, result = self.launch("antigravity")
        self.assertEqual(result.returncode, 2, result.stdout)
        self.assertEqual(rig.review_agents(), [])
        self.assertEqual(len(rig.calls("gate-create")), 1)

    def test_gemini_reviews_openai_author(self):
        rig, result = self.launch("codex")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(rig.review_agents(), ["gemini"])


class AntigravityFallbackTests(Base):
    PINNED = False  # committed roles: Gauge is Codex, and Antigravity is not in review_fallback

    def launch(self, rejected):
        rig = self.make(forge("FB-01", agent="claude"))
        rig.ready()
        rig.update(lambda s: s.__setitem__("reject_agents", rejected))
        return rig, [rig.atlas("review", rig.project).returncode for _ in range(2)]

    def test_installed_antigravity_launches_before_any_gate(self):
        rig, codes = self.launch(["codex"])
        self.assertEqual(codes, [0, 0])
        self.assertEqual(rig.review_agents(), ["codex", "antigravity"])
        self.assertEqual(rig.calls("gate-create"), [])

    def test_exhausting_it_still_opens_one_gate(self):
        rig, codes = self.launch(["codex", "antigravity"])
        self.assertEqual(codes, [2, 2])
        self.assertEqual(rig.review_agents(), ["codex", "antigravity"])
        self.assertEqual(len(rig.calls("gate-create")), 1)


class RetryTests(Base):
    def test_retried_review_collects_only_the_new_attempt(self):
        rig = self.make()
        candidate = rig.ready()
        rig.atlas("review", rig.project)
        old = rig.ledger()["REVIEW-1"]
        path = rig.project / old["report"]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(report(candidate), encoding="utf-8")
        rig.set_dispatch(old["dispatch"], "failed", live=False)
        result = rig.atlas("review", rig.project)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        new = rig.ledger()["REVIEW-1"]
        self.assertNotEqual(new["dispatch"], old["dispatch"])
        self.assertEqual(new["previous_dispatches"], [old["dispatch"]])
        self.assertEqual((new["candidate"], new["report"]), (candidate, old["report"]))

        rig.complete("REVIEW-1", report(candidate))  # the retired attempt's bytes
        code, data = rig.approval()
        self.assertNotEqual(code, 0, data)
        self.assertIn("retired", data["message"])
        rig.complete("REVIEW-1", report("b" * 40))
        code, data = rig.approval()
        self.assertNotEqual(code, 0, data)
        self.assertIn("different candidate", data["message"])
        rig.complete("REVIEW-1", report(candidate) + "second attempt\n")
        code, data = rig.approval()
        self.assertEqual((code, data["code"], data.get("dispatch")), (0, "APPROVED", new["dispatch"]), data)


class ProvenanceTests(Base):
    def reviewed(self):
        rig = self.make()
        candidate = rig.ready()
        rig.atlas("review", rig.project)
        return rig, candidate

    def test_report_swapped_in_the_completion_second_is_rejected(self):
        rig, candidate = self.reviewed()
        path = rig.complete("REVIEW-1", report(candidate, verdict="CHANGES_REQUIRED"))
        path.write_text(report(candidate), encoding="utf-8")  # same second, after settlement
        code, data = rig.approval()
        self.assertNotEqual(code, 0, data)
        self.assertIn("changed after", data["message"])

    def test_unsettled_report_is_refused_and_the_review_can_be_rerun(self):
        rig, candidate = self.reviewed()
        rig.complete("REVIEW-1", report(candidate), settle=False)
        old = rig.ledger()["REVIEW-1"]
        for _ in range(2):  # a later sweep must not adopt whatever is on disk by then
            code, data = rig.approval()
            self.assertNotEqual(code, 0, data)
            self.assertIn("rerun", data["message"])
            rig.atlas("resume", rig.project)
        result = rig.atlas("review", rig.project)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        new = rig.ledger()["REVIEW-1"]
        self.assertNotEqual(new["dispatch"], old["dispatch"])
        self.assertNotEqual(new["report"], old["report"])
        self.assertEqual(new["previous_dispatches"], [old["dispatch"]])
        rig.complete("REVIEW-1", report(candidate) + "again\n")
        code, data = rig.approval()
        self.assertEqual((code, data["code"]), (0, "APPROVED"), data)

    def test_missing_retired_hash_blocks_approval(self):
        rig, candidate = self.reviewed()
        rig.complete("REVIEW-1", report(candidate))
        ledger = rig.ledger()
        ledger["REVIEW-1"]["previous_dispatches"] = ["ctx_unseen"]
        (rig.project / ".atlas" / "wave.json").write_text(json.dumps(ledger), encoding="utf-8")
        code, data = rig.approval()
        self.assertNotEqual(code, 0, data)
        self.assertIn("ctx_unseen", data["message"])

    def test_independence_uses_the_replacement_dispatch_provider(self):
        rig, candidate = self.reviewed()
        rig.complete("REVIEW-1", report(candidate))
        dispatch = rig.ledger()["REVIEW-1"]["dispatch"]
        rig.update(lambda s: s["dispatches"][dispatch].update(provider="codex", model=None))
        code, data = rig.approval()
        self.assertNotEqual(code, 0, data)
        self.assertIn("not independent", data["message"])


class PlanTests(Base):
    PINNED = False  # the committed roles are what picked Codex to review a Codex-pinned Forge job

    def test_codex_pinned_forge_gets_another_vendor(self):
        rig = self.make(forge("FB-01", agent="codex"))
        result, data = rig.json("plan-vendors", rig.project, "--json")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotEqual(data["reviewer"]["vendor"], "openai")
        self.assertTrue(rig.json("fishbone", "lint", rig.project, "--json")[1]["valid"])


class SkipTests(Base):
    def skipped(self, checks):
        rig = self.make()
        candidate = rig.ready(checks=checks)
        rig.update(lambda s: s.__setitem__("reject_agents", ["antigravity", "claude"]))
        self.assertEqual(rig.atlas("review", rig.project).returncode, 2)
        self.assertEqual(rig.atlas("plan-vendors", rig.project, "--resolve", "skip").returncode, 0)
        return rig, candidate

    def test_skip_with_owner_checks_still_needs_both_approvals(self):
        rig, candidate = self.skipped(GAUGE + OWNER)
        blocked = rig.atlas("deliver", rig.project)
        self.assertEqual(blocked.returncode, 2, blocked.stdout)
        self.assertIn("Gauge APPROVED", blocked.stdout)
        rig.update(lambda s: s.__setitem__("reject_agents", []))
        self.assertEqual(rig.atlas("review", rig.project).returncode, 0)
        rig.answer("gate_2", "yes")  # gate_1 was the availability gate
        self.assertEqual(rig.atlas("deliver", rig.project).returncode, 2)  # owner yes alone
        rig.complete("REVIEW-1", report(candidate))
        delivered = rig.atlas("deliver", rig.project)
        self.assertEqual(delivered.returncode, 0, delivered.stdout + delivered.stderr)

    def test_skip_without_owner_checks_delivers_as_before(self):
        rig, _candidate = self.skipped(GAUGE)
        delivered = rig.atlas("deliver", rig.project)
        self.assertEqual(delivered.returncode, 0, delivered.stdout + delivered.stderr)

    def test_no_review_flag_does_not_drop_owner_checks_never_reviewed(self):
        rig = self.make()
        rig.ready(checks=GAUGE + OWNER)
        self.assertEqual(rig.atlas("deliver", rig.project, "--no-review").returncode, 2)


class FreezeTests(Base):
    def test_other_projects_runtime_files_do_not_block(self):
        rig = self.make()
        rig.ready()
        (rig.repo / ".gitignore").write_text("", encoding="utf-8")
        rig.commit("no ignores", paths=[".gitignore"])
        other = rig.repo / "projects" / "other"
        other.mkdir()
        (other / "BRIEF.md").write_text("# Other\n", encoding="utf-8")
        rig.commit("other project", paths=["projects/other/BRIEF.md"])
        head = rig.finish_outcome()
        for rel in (".atlas/run.json", ".atlas-fishbone/FB-01.json", "qa/attempts/x/R.md", "STATE.md"):
            (other / rel).parent.mkdir(parents=True, exist_ok=True)
            (other / rel).write_text("{}", encoding="utf-8")
        (rig.project / "STATE.md").write_text("generated", encoding="utf-8")
        finished = rig.atlas("fishbone", "finish", rig.project)
        self.assertEqual(finished.returncode, 0, finished.stdout + finished.stderr)

        final = rig.project / "FINAL_DELIVERABLE" / "result.md"
        final.write_text("edited", encoding="utf-8")
        self.assertIn("Commit the candidate", rig.atlas("review", rig.project).stderr)
        git(rig.repo, "checkout", "--", str(final))
        (other / "notes.md").write_text("untracked", encoding="utf-8")
        self.assertIn("Commit the candidate", rig.atlas("review", rig.project).stderr)
        (other / "notes.md").unlink()
        result = rig.atlas("review", rig.project)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(rig.ledger()["REVIEW-1"]["candidate"], head)


class TrackedAttemptTests(Base):
    def test_tracked_attempt_report_of_another_project_does_not_block(self):
        rig = self.make()
        rig.ready()
        other = rig.repo / "projects" / "other" / "qa" / "attempts" / "x" / "R.md"
        other.parent.mkdir(parents=True)
        other.write_text("first", encoding="utf-8")
        rig.finish_outcome()
        other.write_text("edited", encoding="utf-8")
        for command in (("fishbone", "finish"), ("review",)):
            result = rig.atlas(*command, rig.project)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


    def test_tracked_change_under_this_projects_attempts_blocks(self):
        rig = self.make()
        rig.ready()
        own = rig.project / "qa" / "attempts" / "x" / "R.md"
        own.parent.mkdir(parents=True)
        own.write_text("first", encoding="utf-8")
        rig.finish_outcome()
        own.write_text("edited", encoding="utf-8")
        for command in (("fishbone", "finish"), ("review",)):
            result = rig.atlas(*command, rig.project)
            self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
            self.assertIn("Commit the candidate", result.stdout + result.stderr)


class ResumeTests(Base):
    def test_summary_matches_state_file_and_does_not_block_the_freeze(self):
        rig = self.make()
        candidate = rig.ready()
        _result, data = rig.json("resume", rig.project, "--json")
        state = rig.project / "STATE.md"
        self.assertEqual(state.read_text(encoding="utf-8"), atlas_state.render_state_md(data["summary"]))
        self.assertEqual(data["summary"]["jobs"][0]["state"], "VERIFIED")
        self.assertEqual(git(rig.repo, "status", "--porcelain", "--", str(state)), "")
        finished = rig.atlas("fishbone", "finish", rig.project)
        self.assertEqual(finished.returncode, 0, finished.stdout + finished.stderr)
        self.assertEqual(rig.atlas("review", rig.project).returncode, 0)
        self.assertEqual(rig.ledger()["REVIEW-1"]["candidate"], candidate)

    def test_state_file_does_not_block_a_later_isolated_wave(self):
        rig = self.make(forge("FB-01"), forge("FB-02"))
        rig.json("resume", rig.project, "--json", "--dry-run")
        self.assertFalse((rig.project / "STATE.md").exists())
        (rig.project / "STATE.md").write_text("left by resume", encoding="utf-8")
        _result, data = rig.json("resume", rig.project, "--json")
        self.assertEqual(len(rig.calls("worker-start")), 2, data["blockers"])


class OwnerCheckTests(Base):
    def test_all_owner_order_is_rejected(self):
        rig = self.make()
        rig.ready(checks=OWNER)
        result = rig.atlas("review", rig.project)
        self.assertEqual(result.returncode, 2)
        self.assertIn("add at least one Gauge check", result.stderr)
        self.assertEqual(rig.review_starts(), [])

    def test_owner_gate_binds_candidate_and_round(self):
        rig = self.make()
        candidate = rig.ready(checks=GAUGE + OWNER)
        for _ in range(2):
            result = rig.atlas("review", rig.project)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        first = rig.ledger()["REVIEW-1"]
        spec = (rig.project / first["spec_path"]).read_text(encoding="utf-8")
        self.assertNotIn("jump feel", spec)
        self.assertNotIn("CHK-02", spec)
        self.assertEqual(first["required_checks"], ["CHK-01"])
        gate, = rig.calls("gate-create")
        question = gate[gate.index("--question") + 1]
        for text in ("jump feel", "colour calm", SHOT):
            self.assertIn(text, question)
        task = gate[gate.index("--task") + 1]
        self.assertEqual(rig.state()["tasks"][task]["title"], "OWNER-REVIEW-1")
        self.assertNotEqual(task, first["task_id"])
        self.assertEqual(rig.run_state()["owner_gate"]["gate_id"], "gate_1")

        rig.complete("REVIEW-1", report(candidate))
        self.assertEqual(rig.approval()[1]["code"], "OWNER_PENDING")
        for extra in ((), ("--no-review",)):
            self.assertEqual(rig.atlas("deliver", rig.project, *extra).returncode, 2)
        _result, data = rig.json("resume", rig.project, "--json")
        self.assertEqual([g["id"] for g in data["summary"]["gates"]], ["gate_1"])

        rig.answer("gate_1", "no")
        self.assertEqual(rig.approval()[1]["code"], "OWNER_DENIED")
        self.assertEqual(rig.atlas("deliver", rig.project).returncode, 2)

        # Round 2 on a revised candidate needs its own yes.
        (rig.project / "FINAL_DELIVERABLE" / "result.md").write_text("calmer", encoding="utf-8")
        candidate = rig.finish_outcome()
        result = rig.atlas("review", rig.project, "--round", "2")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(len(rig.calls("gate-create")), 2)
        rig.complete("REVIEW-2", report(candidate, round_=2))
        self.assertEqual(rig.approval()[1]["code"], "OWNER_PENDING")
        rig.answer("gate_2", "yes")
        code, data = rig.approval()
        self.assertEqual((code, data["code"]), (0, "APPROVED"), data)
        delivered = rig.atlas("deliver", rig.project)
        self.assertEqual(delivered.returncode, 0, delivered.stdout + delivered.stderr)

    def test_earlier_candidates_yes_does_not_approve(self):
        rig = self.make()
        candidate = rig.ready(checks=GAUGE + OWNER)
        rig.atlas("review", rig.project)
        rig.complete("REVIEW-1", report(candidate, verdict="CHANGES_REQUIRED"))
        rig.answer("gate_1", "yes")
        self.assertEqual(rig.approval()[1]["code"], "CHANGES_REQUIRED")
        (rig.project / "FINAL_DELIVERABLE" / "result.md").write_text("fixed", encoding="utf-8")
        candidate = rig.finish_outcome()
        rig.atlas("review", rig.project, "--round", "2")
        rig.complete("REVIEW-2", report(candidate, round_=2))
        self.assertEqual(rig.approval()[1]["code"], "OWNER_PENDING")


if __name__ == "__main__":
    unittest.main()
