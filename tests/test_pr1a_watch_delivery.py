"""PR 1a: watcher, wake claims, exact-run reattach, crash recovery and the delivery receipt."""

import json
import subprocess
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from harness import ATLAS, Rig, board, forge

FAST = {"ATLAS_WATCH_BACKOFF": "0.01", "ATLAS_NO_WATCH": "0"}


def parallel_board():
    return board(forge("FB-01"), forge("FB-02"), forge("FB-03", needs={"FB-01": "a", "FB-02": "b"}))


class WatchTests(unittest.TestCase):
    def setUp(self):
        self.rig = Rig(parallel_board())

    def tearDown(self):
        self.rig.close()

    def start_parallel(self):
        result, data = self.rig.json("wave", self.rig.project, "--json")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(sorted(r["job"] for r in data["results"]), ["FB-01", "FB-02"])
        return data

    def test_watch_advances_after_dropped_wake(self):
        self.start_parallel()
        self.rig.work("FB-01")
        self.rig.work("FB-02")
        # Nobody calls resume: the worker_done wakes were lost. The watcher alone advances the run.
        result = self.rig.atlas("watch", self.rig.project, env=FAST)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        ledger = self.rig.ledger()
        self.assertEqual(ledger["FB-01"]["integration"]["state"], "closed")
        self.assertEqual(ledger["FB-02"]["integration"]["state"], "closed")
        self.assertIn("FB-03", ledger)
        self.assertEqual(len(self.rig.calls("worker-start")), 3)
        self.assertEqual(self.rig.calls("send"), [])  # nothing needs judgment while FB-03 runs
        model_verbs = {"ask", "reply", "agent"}
        self.assertFalse([c for c in self.rig.calls() if c[1] in model_verbs or c[0] == "agent" and c[1] == "launch"])

    def test_watch_single_instance_and_backoff(self):
        self.start_parallel()
        env = {**FAST, "ATLAS_WATCH_BACKOFF": "0.01,0.02,0.04", "ATLAS_WATCH_TIMEOUT_S": "2"}
        # A live second watcher is refused while the first owns the run.
        first = subprocess.Popen([*ATLAS, "watch", str(self.rig.project)],
                                 env={**self.rig.env, **env}, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        deadline = time.monotonic() + 5
        while not self.rig.run_state().get("watcher") and time.monotonic() < deadline:
            time.sleep(0.01)
        second = self.rig.atlas("watch", self.rig.project, env=env)
        self.assertIn('"duplicate"', second.stdout)
        out, _ = first.communicate(timeout=10)
        self.assertIn('"timeout"', out.decode())
        log = [json.loads(line) for line in (self.rig.project / ".atlas" / "watch.log").read_text().splitlines()
               if line.startswith("{")]
        sleeps = [row["next_sleep"] for row in log if row.get("next_sleep")]
        self.assertEqual(sleeps[:3], [0.01, 0.02, 0.04])
        self.assertTrue(all(s == 0.04 for s in sleeps[3:]))
        self.assertNotIn("watcher", self.rig.run_state())

    def test_watch_exit_conditions_and_installs_nothing(self):
        home_before = sorted(p.name for p in self.rig.home.rglob("*"))
        self.start_parallel()
        # Timeout.
        out = self.rig.atlas("watch", self.rig.project, env={**FAST, "ATLAS_WATCH_TIMEOUT_S": "0.05"})
        self.assertIn('"timeout"', out.stdout)
        # Judgment with nothing active: both workers done, FB-03 started, then FB-03 fails.
        self.rig.work("FB-01")
        self.rig.work("FB-02")
        self.rig.atlas("watch", self.rig.project, env={**FAST, "ATLAS_WATCH_TIMEOUT_S": "0.2"})
        fb3 = self.rig.ledger()["FB-03"]["dispatch"]
        self.rig.set_dispatch(fb3, "failed", live=False)
        out = self.rig.atlas("watch", self.rig.project, env=FAST)
        self.assertIn('"judgment"', out.stdout)
        # Cancel or delivery halts immediately without touching Orca.
        before = len(self.rig.calls())
        run_path = self.rig.project / ".atlas" / "run.json"
        run = json.loads(run_path.read_text())
        run["cancel"] = {"at": "now", "reason": "test"}
        run_path.write_text(json.dumps(run))
        out = self.rig.atlas("watch", self.rig.project, env=FAST)
        self.assertIn('"canceled"', out.stdout)
        self.assertEqual(len(self.rig.calls()), before)
        self.assertEqual(sorted(p.name for p in self.rig.home.rglob("*")), home_before)

    def test_wake_claim_once_and_crash_safe(self):
        self.start_parallel()
        fb1 = self.rig.ledger()["FB-01"]["dispatch"]
        self.rig.set_dispatch(fb1, "failed", live=False)  # a blocker: needs judgment
        for _ in range(5):
            self.rig.atlas("watch", self.rig.project, env={**FAST, "ATLAS_WATCH_TIMEOUT_S": "0.1"})
        self.assertEqual(len(self.rig.state().get("sent", [])), 1)
        self.assertEqual(self.rig.state()["sent"][0]["type"], "handoff")  # Orca never wakes on status
        wakes = self.rig.run_state()["wakes"]
        self.assertEqual([w["state"] for w in wakes.values()], ["sent"])
        # A crash between claim and send never sends that claim later.
        fb2 = self.rig.ledger()["FB-02"]["dispatch"]
        self.rig.set_dispatch(fb2, "failed", live=False)
        self.rig.atlas("resume", self.rig.project, "--ack", next(iter(wakes)))
        crash = self.rig.atlas("watch", self.rig.project,
                               env={**FAST, "ATLAS_TEST": "1", "ATLAS_FAULT_AT": "after_wake_intent"})
        self.assertEqual(crash.returncode, 137)
        self.rig.atlas("watch", self.rig.project, env={**FAST, "ATLAS_WATCH_TIMEOUT_S": "0.1"})
        self.assertEqual(len(self.rig.state().get("sent", [])), 1)
        states = sorted(w["state"] for w in self.rig.run_state()["wakes"].values())
        self.assertEqual(states, ["intent", "sent"])

    def test_wake_fallback_single_resume(self):
        self.start_parallel()
        self.rig.update(lambda s: s.update(send_fails=True))
        fb1 = self.rig.ledger()["FB-01"]["dispatch"]
        self.rig.set_dispatch(fb1, "failed", live=False)
        self.rig.atlas("watch", self.rig.project, env={**FAST, "ATLAS_WATCH_TIMEOUT_S": "0.1"})
        self.assertEqual([w["state"] for w in self.rig.run_state()["wakes"].values()], ["ambiguous"])
        # The owner's next turn needs exactly one resume to see what to do.
        result, data = self.rig.json("resume", self.rig.project, "--json")
        self.assertEqual(data["judgment"]["kind"], "blocker")
        self.assertIn("FB-01", data["judgment"]["key"])


class IdentityAndRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.rig = Rig(parallel_board())

    def tearDown(self):
        self.rig.close()

    def test_exact_run_reattach_and_host_blocker(self):
        self.rig.json("wave", self.rig.project, "--json")
        self.rig.update(lambda s: s.update(bound="run_other", runs=["run_live", "run_other"]))
        self.rig.work("FB-01")
        result, data = self.rig.json("resume", self.rig.project, "--json")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(len(self.rig.calls("run-use")), 1)
        self.assertEqual(self.rig.state()["bound"], "run_live")
        self.assertEqual(self.rig.run_state()["reattach"], [{"from": "run_other", "to": "run_live"}])
        # A different Orca runtime is never reattached.
        self.rig.update(lambda s: s.update(bound="run_other", runtime="rt_elsewhere"))
        self.rig.work("FB-02")
        result, data = self.rig.json("resume", self.rig.project, "--json")
        self.assertTrue(any("rt_elsewhere" in reason and "rt_local" in reason for _, reason in data["blockers"]))
        self.assertEqual(len(self.rig.calls("run-use")), 1)
        self.assertNotIn("FB-03", self.rig.ledger())

    def test_after_launch_accept_one_launch(self):
        crash = self.rig.atlas("wave", self.rig.project, "--job", "FB-01",
                               env={"ATLAS_TEST": "1", "ATLAS_FAULT_AT": "after_launch_accept"})
        self.assertEqual(crash.returncode, 137)
        self.assertNotIn("dispatch", self.rig.ledger()["FB-01"])
        result, data = self.rig.json("resume", self.rig.project, "--json")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.rig.ledger()["FB-01"]["dispatch"], "ctx_1")
        self.assertEqual(len([c for c in self.rig.calls("worker-start") if "FB-01" in " ".join(c)]), 1)

    def test_after_git_merge_no_replay(self):
        self.rig.json("wave", self.rig.project, "--json")
        self.rig.work("FB-01")
        evidence = self.rig.project / "verification" / "evidence"
        crash = self.rig.atlas("resume", self.rig.project, env={"ATLAS_TEST": "1", "ATLAS_FAULT_AT": "after_git_merge"})
        self.assertEqual(crash.returncode, 137)
        merges_before = len(
            subprocess.run(["git", "-C", str(self.rig.repo), "log", "--merges", "--oneline"],
                           capture_output=True, text=True).stdout.splitlines())
        self.assertEqual(merges_before, 1)
        result, data = self.rig.json("resume", self.rig.project, "--json")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        merges = subprocess.run(["git", "-C", str(self.rig.repo), "log", "--merges", "--oneline"],
                                capture_output=True, text=True).stdout.splitlines()
        self.assertEqual(len(merges), 1)
        self.assertEqual(self.rig.ledger()["FB-01"]["integration"]["merged_by"], "already-ancestor")
        self.assertTrue((evidence / "FB-01.md").is_file())

    def test_resume_exit_code_on_partial_progress(self):
        self.rig.json("wave", self.rig.project, "--job", "FB-01", "--json")
        self.rig.update(lambda s: s.update(reject_next_start=True))
        self.rig.atlas("wave", self.rig.project, "--job", "FB-02")  # not_started: a standing blocker
        self.rig.work("FB-01")
        result, data = self.rig.json("resume", self.rig.project, "--json")
        self.assertEqual(data["status"], "progressed")
        self.assertTrue(data["blockers"])
        self.assertEqual(result.returncode, 0)

    def test_fault_hooks_inert_outside_tests(self):
        result = self.rig.atlas("wave", self.rig.project, "--job", "FB-01",
                                env={"ATLAS_FAULT_AT": "after_launch_accept"})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.rig.ledger()["FB-01"]["dispatch"], "ctx_1")


class ReviewerLaunchTests(unittest.TestCase):
    def setUp(self):
        self.rig = Rig(board(forge("FB-01")), route="Big")
        (self.rig.project / "orders" / "PLAN.md").write_text("Check the plan.", encoding="utf-8")
        self.rig.commit("plan order")

    def tearDown(self):
        self.rig.close()

    def test_plan_and_review_launch_recovery(self):
        first = self.rig.atlas("plan-review", self.rig.project)
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        again = self.rig.atlas("plan-review", self.rig.project)
        self.assertEqual(again.returncode, 0, again.stdout + again.stderr)
        self.assertEqual(len(self.rig.calls("worker-start")), 1)
        self.assertEqual(self.rig.ledger()["PLAN-1"]["report"], "qa/PLAN-1.md")
        # A revision that keeps the board shape needs no second plan review.
        board_path = self.rig.project / "FISHBONE.json"
        data = json.loads(board_path.read_text(encoding="utf-8"))
        data["outcome"] = "Import flow works for CSV."
        board_path.write_text(json.dumps(data), encoding="utf-8")
        self.rig.commit("revise")
        same = self.rig.atlas("plan-review", self.rig.project)
        self.assertEqual(same.returncode, 0, same.stdout + same.stderr)
        self.assertIn("PLAN REVIEW NOT NEEDED", same.stdout)
        self.assertEqual(len(self.rig.calls("worker-start")), 1)
        # A new open contract changes the shape, so it gets its own plan review.
        data["open_contracts"] = [{"contract": "CSV columns", "jobs": ["FB-01"]}]
        board_path.write_text(json.dumps(data), encoding="utf-8")
        self.rig.commit("reshape")
        crash = self.rig.atlas("plan-review", self.rig.project,
                               env={"ATLAS_TEST": "1", "ATLAS_FAULT_AT": "after_review_launch"})
        self.assertEqual(crash.returncode, 137)
        recovered = self.rig.atlas("plan-review", self.rig.project)
        self.assertEqual(recovered.returncode, 0, recovered.stdout + recovered.stderr)
        self.assertEqual(len(self.rig.calls("worker-start")), 2)
        self.assertEqual(self.rig.ledger()["PLAN-2"]["dispatch"], "ctx_2")
        # Its completion becomes one judgment step, resolved by acknowledging it.
        self.rig.set_dispatch("ctx_2", "completed")
        _, data = self.rig.json("resume", self.rig.project, "--json")
        self.assertEqual(data["judgment"]["key"], "plan_done:PLAN-2:ctx_2")

    def test_big_wave_waits_for_plan_review_ack(self):
        blocked = self.rig.atlas("wave", self.rig.project, "--json")
        self.assertEqual(blocked.returncode, 2)
        self.assertIn("plan review required", blocked.stderr)
        self.assertEqual(self.rig.calls("worker-start"), [])
        self.rig.atlas("plan-review", self.rig.project)
        self.rig.atlas("watch", self.rig.project, env={**FAST, "ATLAS_WATCH_TIMEOUT_S": "0.1"})
        self.assertEqual(len(self.rig.calls("worker-start")), 1)  # only the plan Gauge
        self.rig.set_dispatch("ctx_1", "completed")
        _, data = self.rig.json("resume", self.rig.project, "--json")
        self.assertEqual(data["judgment"]["key"], "plan_done:PLAN-1:ctx_1")
        self.assertEqual(len(self.rig.calls("worker-start")), 1)
        self.rig.atlas("resume", self.rig.project, "--ack", "plan_done:PLAN-1:ctx_1")
        self.rig.json("resume", self.rig.project, "--json")
        self.assertEqual(len([c for c in self.rig.calls("worker-start") if "FB-01" in " ".join(c)]), 1)


class DeliveryTests(unittest.TestCase):
    def setUp(self):
        self.rig = Rig(board(forge("FB-01")), route="Focused")

    def tearDown(self):
        self.rig.close()

    def test_delivery_once_then_noop(self):
        self.rig.json("wave", self.rig.project, "--json")
        self.rig.work("FB-01")
        self.rig.json("resume", self.rig.project, "--json")
        _, data = self.rig.json("resume", self.rig.project, "--json")
        self.assertEqual(data["judgment"]["kind"], "outcome_ready")
        candidate = self.rig.finish_outcome()
        crash = self.rig.atlas("deliver", self.rig.project, "--no-review",
                               env={"ATLAS_TEST": "1", "ATLAS_FAULT_AT": "before_delivery_receipt"})
        self.assertEqual(crash.returncode, 137)
        self.assertNotIn("delivery", self.rig.run_state())
        result, data = self.rig.json("deliver", self.rig.project, "--no-review", "--json")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(data["candidate"], candidate)
        self.assertEqual(data["cleanup_deferred"], [])
        again, data2 = self.rig.json("deliver", self.rig.project, "--no-review", "--json")
        self.assertEqual(data2["at"], data["at"])
        # Late or duplicate events: zero Orca calls and zero writes.
        calls = len(self.rig.calls())
        snapshot = self.rig.snapshot()
        for args in (["resume", "--json"], ["wave", "--json"], ["watch"], ["review"], ["plan-review"]):
            out = self.rig.atlas(args[0], self.rig.project, *args[1:], env=FAST)
            self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
            self.assertIn("delivered", out.stdout.lower())
        self.assertEqual(len(self.rig.calls()), calls)
        self.assertEqual(self.rig.snapshot(), snapshot)


if __name__ == "__main__":
    unittest.main()
