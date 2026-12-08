"""PR 2: checkout ownership (writer placement, handoff by commit) and local completion vs release."""

import json
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from harness import Rig, board, forge, git, handoff_text

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "bin"))
import atlas_fishbone as fishbone  # noqa: E402

MUTATING = {"worker-start", "worker-stop", "run-create", "run-use", "send", "gate-create", "task-create"}


def scout_board():
    return board(forge("FB-01", owner="Scout", outputs=["artifacts/sources.md"]), forge("FB-02"), forge("FB-03"),
                 forge("FB-04", needs={"FB-01": "sources", "FB-02": "a", "FB-03": "b"}))


class CheckoutTests(unittest.TestCase):
    def tearDown(self):
        self.rig.close()

    def test_staggered_scout_handoff_preserves_unrelated_edits(self):
        self.rig = rig = Rig(scout_board())
        self.assertEqual(rig.atlas("wave", rig.project, "--job", "FB-01").returncode, 0)
        self.assertFalse(rig.ledger()["FB-01"]["isolated"])
        # Live run B: the Scout writes into the shared checkout before the next wave starts.
        early = rig.project / "artifacts" / "sources.md"
        early.parent.mkdir(parents=True, exist_ok=True)
        early.write_text("draft", encoding="utf-8")
        (rig.project / "qa").mkdir(exist_ok=True)
        (rig.project / "qa" / "PLAN-1.md").write_text("plan report", encoding="utf-8")
        rig.set_dispatch(rig.ledger()["FB-01"]["dispatch"], "completed", True)  # done, not yet integrated
        second = rig.atlas("wave", rig.project)
        self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
        ledger = rig.ledger()
        # The Scout is still writing to the shared checkout, so each new Forge gets its own worktree.
        self.assertTrue(ledger["FB-02"]["isolated"] and ledger["FB-03"]["isolated"])
        rig.work("FB-01")  # leaves its declared outputs uncommitted in the shared checkout
        notes = rig.repo / "notes.txt"
        notes.write_text("owner scratch", encoding="utf-8")
        rig.work("FB-02")
        rig.work("FB-03")
        result, data = rig.json("resume", rig.project, "--json")
        self.assertNotEqual(data["status"], "blocked", data["blockers"])
        ledger = rig.ledger()
        for job in ("FB-01", "FB-02", "FB-03"):
            self.assertEqual(ledger[job]["integration"]["state"], "closed", job)
        self.assertEqual(len([c for c in rig.calls("worker-start") if "FB-04" in " ".join(c)]), 1)
        handoff = git(rig.repo, "log", "--format=%s", "--grep", "atlas: FB-01 handoff")
        self.assertEqual(handoff, "atlas: FB-01 handoff")
        committed = git(rig.repo, "show", "--name-only", "--format=", "HEAD^{/atlas: FB-01 handoff}").split()
        rel = rig.project.relative_to(rig.repo).as_posix()
        self.assertEqual(sorted(committed), sorted(f"{rel}/{p}" for p in (
            "artifacts/sources.md", "handoffs/HANDOFF-FB-01.md", "verification/evidence/FB-01.md")))
        self.assertEqual(notes.read_text(), "owner scratch")
        self.assertEqual(git(rig.repo, "status", "--porcelain", "--", "notes.txt"), "?? notes.txt")
        self.assertEqual(git(rig.repo, "diff", "--cached", "--name-only"), "")
        self.assertFalse([call for call in rig.git_calls() if "stash" in call])

    def test_overlapping_dirty_path_blocks_merge(self):
        self.rig = rig = Rig(board(forge("FB-01"), forge("FB-02")))
        rig.atlas("wave", rig.project)
        rig.work("FB-01")
        rig.work("FB-02")
        target = rig.project / rig.job("FB-01")["outputs"][0]
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("owner edit", encoding="utf-8")
        result, data = rig.json("resume", rig.project, "--json")
        self.assertTrue(any("overlap the merge" in why for _job, why in data["blockers"]), data["blockers"])
        self.assertEqual(target.read_text(), "owner edit")

    def test_handoff_may_list_its_own_evidence(self):
        # Live run A: a Scout listed verification/evidence/FB-01.md under its outputs.
        self.rig = rig = Rig(board(forge("FB-01")))
        rig.atlas("wave", rig.project)
        rig.work("FB-01", status="dispatched", live=True)
        # Codex Forges also listed artifacts/FB-0N.md (the work order asks for it) and an evidence screenshot.
        tree = Path(rig.ledger()["FB-01"]["worktree_path"]) if rig.ledger()["FB-01"].get("isolated") else rig.repo
        project = tree / rig.project.relative_to(rig.repo)
        extra = ["verification/evidence/FB-01.md", "artifacts/FB-01.md", "verification/evidence/FB-01-shot.png"]
        for rel in extra[1:]:
            (project / rel).write_text("x", encoding="utf-8")
        outputs = rig.job("FB-01")["outputs"] + extra
        (project / "handoffs" / "HANDOFF-FB-01.md").write_text(handoff_text("FB-01", outputs), encoding="utf-8")
        # An Antigravity Scout wrote its evidence as markdown bullets with a backticked check.
        check = rig.job("FB-01")["check"]
        (project / fishbone.evidence_path("FB-01")).write_text(
            f"# Evidence\n\n- **Check:** `{check}`\n- **Observed:** ok\n- **Result:** PASS\n", encoding="utf-8")
        rig.set_dispatch(rig.ledger()["FB-01"]["dispatch"], "completed", False)
        result, data = rig.json("resume", rig.project, "--json")
        self.assertEqual(data["blockers"], [])
        self.assertEqual(rig.ledger()["FB-01"]["integration"]["state"], "closed")

    def test_isolated_base_pinned_to_sha(self):
        self.rig = rig = Rig(board(forge("FB-01"), forge("FB-02")))
        base = rig.head()
        rig.atlas("wave", rig.project)
        for call in rig.calls("worker-start"):
            self.assertEqual(call[call.index("--base-branch") + 1], base)
        self.assertEqual({rig.ledger()[j]["base_sha"] for j in ("FB-01", "FB-02")}, {base})
        names = {call[call.index("--name") + 1] for call in rig.calls("worker-start")}
        self.assertEqual(len(names), 2)
        self.assertTrue(all(name.startswith(("fb-01-", "fb-02-")) for name in names), names)
        # The branch moves after launch; the workers still descend from the pinned commit.
        (rig.repo / "later.txt").write_text("later", encoding="utf-8")
        rig.commit("owner moves main")
        rig.work("FB-01")
        rig.work("FB-02")
        result, data = rig.json("resume", rig.project, "--json")
        ledger = rig.ledger()
        for job in ("FB-01", "FB-02"):
            sha = ledger[job]["integration"]["worker_sha"]
            self.assertEqual(git(rig.repo, "rev-parse", f"{sha}^"), base)
            self.assertEqual(ledger[job]["integration"]["state"], "closed")

    def test_conflict_paths_use_existing_runbook(self):
        self.rig = rig = Rig(board(forge("FB-01"), forge("FB-02")))
        rig.atlas("wave", rig.project)
        for job in ("FB-01", "FB-02"):
            rig.work(job)
        # The main checkout moves under FB-02's declared output, so only its merge conflicts.
        target = rig.project / rig.job("FB-02")["outputs"][0]
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("main wins", encoding="utf-8")
        rig.commit("conflicting main edit")
        result, data = rig.json("resume", rig.project, "--json")
        ledger = rig.ledger()
        closed = [j for j in ("FB-01", "FB-02") if (ledger[j].get("integration") or {}).get("state") == "closed"]
        self.assertEqual(len(closed), 1)  # the first merge is clean and mechanical
        self.assertEqual(len(data["blockers"]), 1, data["blockers"])
        # The conflict is left exactly as the FORGE-MERGE runbook expects: no worker started for it.
        self.assertTrue((rig.repo / ".git" / "MERGE_HEAD").exists())
        self.assertEqual(len(rig.calls("worker-start")), 2)


class LocalCompletionTests(unittest.TestCase):
    def tearDown(self):
        self.rig.close()

    def test_pending_release_does_not_block_local_delivery(self):
        release = forge("FB-02", needs={"FB-01": "built"}, requires=["release"])
        self.rig = rig = Rig(board(forge("FB-01"), release))
        rig.atlas("wave", rig.project)
        self.assertEqual(len(rig.calls("worker-start")), 1)
        rig.work("FB-01")
        rig.json("resume", rig.project, "--json")
        state = fishbone.inspect(rig.project)
        self.assertEqual((state["complete"], state["local_complete"]), (False, True))
        candidate = rig.finish_outcome()  # finish accepts local completion
        review = rig.atlas("review", rig.project, "--preflight")
        self.assertNotIn("FISHBONE_INCOMPLETE", review.stdout + review.stderr)
        result, data = rig.json("deliver", rig.project, "--no-review", "--json")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(data["candidate"], candidate)
        self.assertEqual(data["pending_remote"], ["FB-02"])
        self.assertEqual(rig.remote_calls(), [])
        self.assertEqual(len(rig.calls("worker-start")), 1)  # the release job never launched

    def test_local_job_cannot_need_remote_job(self):
        jobs = board(forge("FB-01", requires=["deploy"]), forge("FB-02", needs={"FB-01": "deployed"}))
        self.rig = rig = Rig(jobs)
        result, data = rig.json("fishbone", "lint", rig.project, "--json")
        self.assertIn("local job FB-02 depends on remote job FB-01", data["errors"])


class DryRunTests(unittest.TestCase):
    def tearDown(self):
        self.rig.close()

    def assert_read_only(self):
        rig = self.rig
        commands = [("wave", rig.project, "--dry-run", "--json"), ("resume", rig.project, "--dry-run", "--json"),
                    ("review", rig.project, "--preflight"),
                    ("dispatch", "forge", "--workspace", rig.project, "--job", "FB-02", "--dry-run")]
        for args in commands:
            with self.subTest(command=args[0]):
                before = rig.snapshot()
                calls = [c for c in rig.calls() if c[1] in MUTATING]
                rig.atlas(*args)
                self.assertEqual(rig.snapshot(), before)
                self.assertEqual([c for c in rig.calls() if c[1] in MUTATING], calls)
                self.assertFalse((rig.project / ".atlas" / "watch.log").exists())

    def test_dry_runs_are_read_only(self):
        self.rig = Rig(board(forge("FB-01"), forge("FB-02")))
        self.assert_read_only()  # empty ledger
        self.rig.atlas("wave", self.rig.project, "--job", "FB-01")
        self.assert_read_only()  # populated ledger


if __name__ == "__main__":
    unittest.main()
