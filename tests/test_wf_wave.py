"""FB-01: integration hook (C1/C2), retry lineage (C3) and planned reviewer fallback (C5)."""

import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from harness import KIT_ROOT, Rig, board, forge, git

sys.path.insert(0, str(KIT_ROOT / "bin"))
import atlas_fishbone as fishbone  # noqa: E402
import atlas_wave as wave  # noqa: E402


class IntegrationBase(unittest.TestCase):
    jobs = 2  # two Forges are isolated; one shares the checkout

    def setUp(self):
        self.rig = rig = Rig(board(*(forge(f"FB-0{n}") for n in range(1, self.jobs + 1))))
        self.addCleanup(rig.close)
        self.assertEqual(rig.atlas("wave", rig.project).returncode, 0)
        entry = rig.ledger()["FB-01"]
        self.tree = Path(entry["worktree_path"]) if entry.get("isolated") else rig.repo
        self.project = self.tree / rig.project.relative_to(rig.repo)
        self.rel = rig.project.relative_to(rig.repo).as_posix()

    def play(self, **kwargs):
        """The worker writes its files and settles without committing."""
        self.rig.work("FB-01", commit=False, **kwargs)

    def write(self, path, text):
        target = self.project / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")

    def stage_blob(self, path, text):
        """Stage a file through the index only: Windows cannot create a name with a newline."""
        blob = subprocess.run(["git", "-C", str(self.tree), "hash-object", "-w", "--stdin"], input=text.encode(),
                              capture_output=True, check=True).stdout.decode().strip()
        git(self.tree, "-c", "core.protectNTFS=false", "update-index", "--add", "--cacheinfo",
            f"100644,{blob},{self.rel}/{path}")

    def commit(self, message, *paths, trailer=False):
        if trailer:
            message += "\n\nAtlas-Job: FB-01"
        return self.rig.commit(message, self.tree, [f"{self.rel}/{p}" for p in paths])

    def slip(self):
        """Two format slips: a doubled project path and a value on the line below its label."""
        handoff = self.project / fishbone.handoff_path("FB-01")
        handoff.write_text(handoff.read_text(encoding="utf-8").replace("`artifacts/fb-01.md`", f"`{self.rel}/artifacts/fb-01.md`"), encoding="utf-8")
        evidence = self.project / fishbone.evidence_path("FB-01")
        evidence.write_text(evidence.read_text(encoding="utf-8").replace("Observed: ", "Observed:\n"), encoding="utf-8")

    def fail_committed_pass_unstaged(self, *paths, trailer=False):
        """The worker commits Result: FAIL; an unstaged edit then says PASS."""
        evidence = self.project / fishbone.evidence_path("FB-01")
        evidence.write_text(evidence.read_text(encoding="utf-8").replace("Result: PASS", "Result: FAIL"), encoding="utf-8")
        self.commit("work", *paths, trailer=trailer)
        evidence.write_text(evidence.read_text(encoding="utf-8").replace("Result: FAIL", "Result: PASS"), encoding="utf-8")

    def resume(self):
        _result, data = self.rig.json("resume", self.rig.project, "--json")
        return {job: why for job, why in data["blockers"]}

    def assert_closed_with_matching_receipt(self):
        rig = self.rig
        self.assertEqual(rig.ledger()["FB-01"]["integration"]["state"], "closed")
        receipt = json.loads((rig.project / ".atlas-fishbone" / "FB-01.json").read_text())
        for path in (fishbone.handoff_path("FB-01"), fishbone.evidence_path("FB-01")):
            committed = git(rig.repo, "show", f"HEAD:{self.rel}/{path}") + "\n"
            # The receipt binds the checked-out bytes; Git for Windows (core.autocrlf) checks them out as CRLF.
            on_disk = (rig.project / path).read_bytes()
            self.assertEqual(on_disk.replace(b"\r\n", b"\n"), committed.encode())
            self.assertEqual(receipt["files"][path], hashlib.sha256(on_disk).hexdigest())
        evidence = (rig.project / fishbone.evidence_path("FB-01")).read_text()
        self.assertIn("## Auto-fixes", evidence)
        self.assertRegex(evidence, r"(?m)^Observed: 3 passed")

    def assert_rejected(self, text):
        head = self.rig.head()
        blockers = self.resume()
        self.assertIn(text, blockers.get("FB-01", ""), blockers)
        self.assertNotEqual((self.rig.ledger()["FB-01"].get("integration") or {}).get("state"), "closed")
        self.assertFalse((self.rig.repo / ".git" / "MERGE_HEAD").exists())
        return head


class IsolatedTests(IntegrationBase):
    WORK = ("artifacts/fb-01.md",)
    HANDOFF = ("handoffs/HANDOFF-FB-01.md", "verification/evidence/FB-01.md")

    def test_work_commit_then_handoff_commit_merges_with_auto_fixes(self):
        self.play()
        self.slip()
        # The evidence lands in the first commit, so HEAD does not touch it.
        self.commit("work", *self.WORK, "verification/evidence/FB-01.md")
        sha = self.commit("handoff", "handoffs/HANDOFF-FB-01.md")
        self.assertEqual(self.resume(), {})
        self.assert_closed_with_matching_receipt()
        self.assertEqual(git(self.rig.repo, "rev-parse", "HEAD^2"), sha)  # fixes ride in the merge commit
        self.assertEqual(git(self.tree, "status", "--porcelain"), "")

    def test_extra_committed_path_is_rejected_even_when_handoff_omits_it(self):
        self.play()
        self.write("artifacts/extra.md", "sneaky")
        self.commit("work", *self.WORK, "artifacts/extra.md")
        (self.project / "artifacts" / "extra.md").unlink()  # reverting later does not hide it
        self.commit("handoff", *self.HANDOFF, "artifacts/extra.md")
        head = self.assert_rejected("artifacts/extra.md")
        self.assertEqual(self.rig.head(), head)

    def test_missing_declared_output_is_rejected(self):
        self.play()
        (self.project / "artifacts" / "fb-01.md").unlink()
        self.commit("work", *self.HANDOFF)
        head = self.assert_rejected("missing or empty declared output")
        self.assertEqual(self.rig.head(), head)

    def test_empty_declared_output_is_rejected(self):
        self.play()
        self.write("artifacts/fb-01.md", "")
        self.commit("work", *self.WORK, *self.HANDOFF)
        head = self.assert_rejected("missing or empty declared output")
        self.assertEqual(self.rig.head(), head)

    def test_failed_verification_leaves_no_merge(self):
        self.play()
        handoff = self.project / fishbone.handoff_path("FB-01")
        handoff.write_text(handoff.read_text(encoding="utf-8").replace("`COMPLETE`", "`BLOCKED`", 1), encoding="utf-8")
        self.commit("work", *self.WORK, *self.HANDOFF)
        head = self.assert_rejected("must be COMPLETE")
        self.assertEqual(self.rig.head(), head)

    def test_only_listed_media_under_evidence_is_allowed(self):
        self.play()
        shot = "verification/evidence/FB-01-shot.png"
        self.write(shot, "png")
        handoff = self.project / fishbone.handoff_path("FB-01")
        handoff.write_text(handoff.read_text(encoding="utf-8").replace("— done", f"— done\n- `{shot}` — screen"), encoding="utf-8")
        self.commit("work", *self.WORK, *self.HANDOFF, shot)
        self.assertEqual(self.resume(), {})
        self.assertEqual(self.rig.ledger()["FB-01"]["integration"]["state"], "closed")

    def test_unlisted_media_is_rejected(self):
        self.play()
        self.write("artifacts/shot.png", "png")
        self.commit("work", *self.WORK, *self.HANDOFF, "artifacts/shot.png")
        self.assert_rejected("artifacts/shot.png")


    def test_hand_merged_branch_is_still_scope_checked(self):
        for fast_forward in (False, True):
            with self.subTest(fast_forward=fast_forward):
                if fast_forward:
                    self.tearDown()
                    self.setUp()
                self.play()
                self.write("artifacts/extra.md", "sneaky")
                self.commit("work", *self.WORK, *self.HANDOFF, "artifacts/extra.md")
                branch = self.rig.ledger()["FB-01"]["branch"]
                git(self.rig.repo, "merge", "-q", "--ff-only" if fast_forward else "--no-ff", "-m", "hand", branch)
                self.assert_rejected("artifacts/extra.md")


    def test_hand_merged_job_is_judged_on_the_committed_evidence(self):
        self.play()
        self.fail_committed_pass_unstaged(*self.WORK, *self.HANDOFF)
        git(self.rig.repo, "merge", "-q", "--no-ff", "-m", "hand", self.rig.ledger()["FB-01"]["branch"])
        evidence = self.rig.project / fishbone.evidence_path("FB-01")
        evidence.write_text(evidence.read_text(encoding="utf-8").replace("Result: FAIL", "Result: PASS"), encoding="utf-8")
        self.assert_rejected("Result: PASS")


class SharedTests(IntegrationBase):
    jobs = 1

    def test_shared_job_is_judged_on_the_committed_evidence(self):
        self.play()
        self.fail_committed_pass_unstaged("artifacts/fb-01.md", "handoffs/HANDOFF-FB-01.md",
                                          "verification/evidence/FB-01.md", trailer=True)
        self.assert_rejected("Result: PASS")

    def test_unrelated_coordinator_commit_is_not_attributed_to_the_worker(self):
        base = self.rig.ledger()["FB-01"]["base_sha"]
        self.assertEqual(base, self.rig.head())
        self.play()
        self.slip()
        self.commit("work", "artifacts/fb-01.md", "verification/evidence/FB-01.md", trailer=True)
        (self.rig.repo / "coordinator.txt").write_text("notes", encoding="utf-8")
        self.rig.commit("coordinator edit", paths=["coordinator.txt"])
        self.commit("handoff", "handoffs/HANDOFF-FB-01.md", trailer=True)
        self.assertEqual(self.resume(), {})
        self.assert_closed_with_matching_receipt()

    def test_committed_handoff_without_the_trailer_is_rejected(self):
        self.play()
        self.write("artifacts/extra.md", "sneaky")
        self.commit("work", "artifacts/fb-01.md", "artifacts/extra.md", "handoffs/HANDOFF-FB-01.md",
                    "verification/evidence/FB-01.md")
        self.assert_rejected("Atlas-Job: FB-01")

    def test_partly_committed_handoff_without_the_trailer_is_rejected(self):
        self.play()
        self.commit("work", "artifacts/fb-01.md")
        self.assert_rejected("Atlas-Job: FB-01")

    def test_untagged_commit_is_scope_checked_beside_a_tagged_one(self):
        self.play()
        self.write("artifacts/extra.md", "sneaky")
        self.commit("work", "artifacts/fb-01.md", "artifacts/extra.md")
        self.commit("handoff", "handoffs/HANDOFF-FB-01.md", "verification/evidence/FB-01.md", trailer=True)
        self.assert_rejected("artifacts/extra.md")

    def test_merge_commit_adding_an_undeclared_file_is_rejected(self):
        """The output arrives from one parent, so a combined diff of the merge omits it."""
        self.play()
        repo = self.rig.repo
        git(repo, "checkout", "-q", "-b", "side")
        self.commit("output", "artifacts/fb-01.md")
        git(repo, "checkout", "-q", "main")
        git(repo, "merge", "-q", "--no-ff", "--no-commit", "side")
        self.write("artifacts/extra.md", "sneaky")
        git(repo, "add", f"{self.rel}/artifacts/extra.md")
        git(repo, "commit", "-qm", "merge")
        self.commit("handoff", "handoffs/HANDOFF-FB-01.md", "verification/evidence/FB-01.md", trailer=True)
        self.assert_rejected("artifacts/extra.md")

    def test_declared_name_plus_a_newline_is_another_file(self):
        for trailer in (True, False):
            with self.subTest(trailer=trailer):
                if not trailer:
                    self.setUp()
                self.play()
                self.stage_blob("artifacts/fb-01.md\n", "sneaky")
                if not trailer:
                    self.commit("work", "artifacts/fb-01.md")
                self.commit("handoff", "handoffs/HANDOFF-FB-01.md", "verification/evidence/FB-01.md",
                            *(["artifacts/fb-01.md"] if trailer else []), trailer=True)
                self.assert_rejected("outside the declared outputs")

    def test_undeclared_worker_commit_is_rejected(self):
        self.play()
        self.write("artifacts/extra.md", "sneaky")
        self.commit("work", "artifacts/fb-01.md", "artifacts/extra.md", trailer=True)
        self.assert_rejected("artifacts/extra.md")

    def test_uncommitted_handoff_is_fixed_and_committed(self):
        self.play()
        self.slip()
        self.assertEqual(self.resume(), {})
        self.assert_closed_with_matching_receipt()
        self.assertEqual(git(self.rig.repo, "log", "-1", "--format=%s"), "atlas: FB-01 handoff")

    def test_rejected_attempt_keeps_the_original_files(self):
        self.play()
        self.slip()
        handoff = self.project / fishbone.handoff_path("FB-01")
        handoff.write_text(handoff.read_text(encoding="utf-8").replace("`COMPLETE`", "`BLOCKED`", 1), encoding="utf-8")
        before = handoff.read_text(encoding="utf-8")
        self.assert_rejected("must be COMPLETE")
        self.assertEqual(handoff.read_text(encoding="utf-8"), before)


class FakeNative:
    """Answers the read-only Orca verbs recover_dispatch uses."""

    def __init__(self, current=None, report=None, done="2099-01-01T00:00:00Z", **dispatches):
        self.current, self.dispatches = current, dispatches  # id -> (start time, predecessor)
        self.report, self.done = report, done

    def __call__(self, orca, verb, *args):
        if verb == "inbox":
            return {"messages": [{
                "id": f"msg_{d}", "type": "worker_done", "run_id": "run_1", "from_handle": f"term_{d}",
                "created_at": self.done, "payload": json.dumps({
                    "dispatchId": d, "taskId": "task_1", "outcome": "succeeded", "reportPath": str(self.report)})}
                for d in self.dispatches]}
        if verb == "task-list":
            return {"runId": "run_1", "tasks": [{"id": "task_1", "task_title": "T", "run_id": "run_1",
                                                 "dispatch_id": self.current, "spec": "order"}]}
        if verb == "worker-list":
            return {"scope": {"run": "run_1"}, "page": {},
                    "workers": [{"dispatchId": d, "taskId": "task_1", "runId": "run_1"} for d in self.dispatches]
                    + [{"dispatchId": "ctx_other", "taskId": "task_2", "runId": "run_1"}]}
        ident = args[args.index("--dispatch") + 1]
        started, previous = self.dispatches[ident]
        return {"dispatch": {"id": ident, "runId": "run_1", "taskId": "task_1", "status": "completed",
                             "dispatchedAt": started, "retryOfDispatchId": previous,
                             "assigneeHandle": f"term_{ident}"},
                "projection": {"outcome": "succeeded", "liveness": {"verdict": "exited"},
                               "provider": {"id": "codex" if previous else "claude", "model": None}}}


class LineageTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.project = Path(tmp.name).resolve()
        (self.project / "qa").mkdir()
        self.report = self.project / "qa" / "report.md"

    def recover(self, native, entry, settle=True):
        """One settlement sweep: observe the attempt, then handle its worker_done."""
        with mock.patch.object(wave, "read_orca", native):
            found = wave.recover_dispatch("orca", self.project, "REVIEW-1", entry)
            if settle:
                merged = {**entry, **found}
                wave.settle_report("orca", self.project, merged, found)
                found.update({k: merged[k] for k in ("report_sha256", "report_message", "report_settled")
                              if k in merged})
            return found

    def entry(self, **extra):
        return {"run_id": "run_1", "task_id": "task_1", "title": "T", **extra}

    def test_cleared_pointer_picks_newest_by_start_time(self):
        native = FakeNative(ctx_b=("2026-12-07 10:00:00", None), ctx_c=("2026-12-07 11:00:00", "ctx_b"),
                            ctx_a=("2026-12-07 09:00:00", None))
        found = self.recover(native, self.entry())
        self.assertEqual(found["dispatch"], "ctx_c")
        self.assertEqual(found["chosen_dispatch"]["dispatch"], "ctx_c")
        self.assertIn("newest", found["chosen_dispatch"]["reason"])

    def test_native_retry_is_reconciled_with_cleared_or_live_pointer(self):
        for current in (None, "ctx_b"):
            with self.subTest(current=current):
                native = FakeNative(current, ctx_a=("2026-12-07 09:00:00", None),
                                    ctx_b=("2026-12-07 10:00:00", "ctx_a"))
                entry = self.entry(dispatch="ctx_a", completion_message="msg", report_digest="old",
                                   verdict="APPROVED")
                found = self.recover(native, entry)
                self.assertEqual((found["dispatch"], found["previous_dispatches"]), ("ctx_b", ["ctx_a"]))
                for key in ("completion_message", "report_digest", "verdict"):
                    self.assertIsNone(entry.get(key), key)
                    self.assertIsNone(found[key], key)

    def test_unrelated_newer_dispatch_still_conflicts(self):
        for current in (None, "ctx_b"):
            native = FakeNative(current, ctx_a=("2026-12-07 09:00:00", None), ctx_b=("2026-12-07 10:00:00", None))
            with self.subTest(current=current), self.assertRaisesRegex(ValueError, "conflicting native identity"):
                self.recover(native, self.entry(dispatch="ctx_a"))

    def test_unchanged_retired_report_gets_the_same_hash(self):
        self.report.write_text("verdict", encoding="utf-8")
        digest = hashlib.sha256(b"verdict").hexdigest()
        entry = self.entry(dispatch="ctx_a", report="qa/report.md")
        entry.update(self.recover(FakeNative(report=self.report, ctx_a=("2026-12-07 09:00:00", None)), entry))
        self.assertEqual(entry["report_sha256"], {"ctx_a": digest})
        self.assertEqual(entry["report_message"], {"ctx_a": "msg_ctx_a"})
        native = FakeNative(report=self.report, ctx_a=("2026-12-07 09:00:00", None),
                            ctx_b=("2026-12-07 10:00:00", "ctx_a"))
        entry.update(self.recover(native, entry))
        self.assertEqual(entry["report_sha256"], {"ctx_a": digest, "ctx_b": digest})

    def test_observing_an_attempt_never_pins_its_report(self):
        self.report.write_text("verdict", encoding="utf-8")
        native = FakeNative(report=self.report, ctx_a=("2026-12-07 09:00:00", None))
        found = self.recover(native, self.entry(dispatch="ctx_a", report="qa/report.md"), settle=False)
        self.assertNotIn("report_sha256", found)

    def test_settlement_is_handled_once_per_attempt(self):
        native = FakeNative(report=self.report, ctx_a=("2026-12-07 09:00:00", None))
        entry = self.entry(dispatch="ctx_a", report="qa/report.md")
        entry.update(self.recover(native, entry))  # no report yet
        self.report.write_text("written later", encoding="utf-8")
        self.assertNotIn("report_sha256", self.recover(native, entry))

    def test_report_written_after_worker_done_is_not_pinned(self):
        self.report.write_text("edited later", encoding="utf-8")
        native = FakeNative(report=self.report, done="2020-01-01T00:00:00Z", ctx_a=("2019-12-31 09:00:00", None))
        found = self.recover(native, self.entry(dispatch="ctx_a", report="qa/report.md"))
        self.assertNotIn("ctx_a", found.get("report_sha256") or {})

    def test_unobserved_predecessor_report_stays_unknown(self):
        self.report.write_text("verdict", encoding="utf-8")
        # Successor start times, old or new, never decide who wrote the bytes.
        for started in ("2020-01-01 00:00:00", "2099-01-01 00:00:00"):
            native = FakeNative(report=self.report, ctx_a=("2019-01-01 00:00:00", None), ctx_b=(started, "ctx_a"))
            found = self.recover(native, self.entry(dispatch="ctx_a", report="qa/report.md"))
            self.assertEqual(set(found["report_sha256"]), {"ctx_b"})

    def test_predecessor_without_a_report_is_known_to_have_none(self):
        native = FakeNative(report=self.report, ctx_a=("2026-12-07 09:00:00", None),
                            ctx_b=("2026-12-07 10:00:00", "ctx_a"))
        found = self.recover(native, self.entry(dispatch="ctx_a", report="qa/report.md"))
        self.assertEqual(found["report_sha256"], {"ctx_a": None})

    def test_native_retry_reports_the_replacement_provider(self):
        native = FakeNative(ctx_a=("2026-12-07 09:00:00", None), ctx_b=("2026-12-07 10:00:00", "ctx_a"))
        found = self.recover(native, self.entry(dispatch="ctx_a", agent="claude", model="claude-opus-5-5"))
        self.assertEqual((found["agent"], found["model"]), ("codex", None))


class RetryLaunchTests(unittest.TestCase):
    def test_retry_records_its_predecessor_at_launch(self):
        rig = Rig(board(forge("FB-01")))
        self.addCleanup(rig.close)
        rig.atlas("wave", rig.project)
        first = rig.ledger()["FB-01"]["dispatch"]
        rig.set_dispatch(first, "failed", live=False)
        result = rig.atlas("wave", rig.project, "--retry")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        entry = rig.ledger()["FB-01"]
        self.assertNotEqual(entry["dispatch"], first)
        self.assertEqual(entry["previous_dispatches"], [first])

    def test_review_relaunch_retires_the_old_report(self):
        rig = Rig(board(forge("FB-01")))
        self.addCleanup(rig.close)
        (rig.project / "qa").mkdir()
        (rig.project / "qa" / "r.md").write_text("old", encoding="utf-8")

        def relaunch(entries):
            return [{"job": "REVIEW-1", "role": "gauge", "agent": "codex", "model": None,
                     "worktree": ["--worktree", f"path:{rig.repo}"], "review_binding": {"report": "qa/r.md"}}], []

        with mock.patch.dict("os.environ", rig.env):
            orca = rig.env["ORCA_CLI_COMMAND"]
            (rig.project / "orders" / "REVIEW-1.md").write_text("review", encoding="utf-8")
            wave.run_wave(rig.project, KIT_ROOT, orca, review=relaunch)
            first = rig.ledger()["REVIEW-1"]["dispatch"]
            wave.run_wave(rig.project, KIT_ROOT, orca, review=relaunch)
        entry = rig.ledger()["REVIEW-1"]
        self.assertEqual(entry["previous_dispatches"], [first])
        self.assertEqual(entry["report_sha256"], {first: hashlib.sha256(b"old").hexdigest()})
        self.assertNotIn("completion_message", entry)


class PlanVendorTests(unittest.TestCase):
    def plan(self, agents, installed):
        jobs = [{"owner": "Forge", "agent": agent} for agent in agents]
        return wave.plan_vendors(KIT_ROOT, set(installed), jobs=jobs)

    def test_gemini_author_excludes_gemini(self):
        plan = self.plan(["antigravity", "codex"], ["gemini", "claude", "codex", "antigravity"])
        self.assertEqual(plan["reviewer"]["agent"], "claude")
        self.assertIsNone(self.plan(["antigravity", "codex", "claude"], ["gemini", "claude", "codex"])["reviewer"])

    def test_author_vendors_are_skipped_in_fallback_order(self):
        with mock.patch("atlas_vendors.load_models", return_value={"review_fallback": ["codex", "gemini", "claude"]}), \
                mock.patch.object(wave.bots, "load_all_bots", return_value={"gauge": {"agent": "codex"}}):
            plan = self.plan(["codex"], ["gemini", "claude", "codex"])
        self.assertEqual(plan["reviewer"]["agent"], "gemini")


if __name__ == "__main__":
    unittest.main()
