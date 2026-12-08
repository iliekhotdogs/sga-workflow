"""Tests for v5.1 lean 8-role roster, flat dispatch, parallel same-bot safety, curated brief, and tier overrides."""

import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fakebin import write_fake_script
from test_v5_acceptance import FIXTURE_ROLES, FIXTURE_TIERS, pinned_kit

KIT_ROOT = Path(__file__).resolve().parent.parent
ATLAS_BIN = str(KIT_ROOT / "bin" / "atlas")


def run_atlas(args, *, env=None, atlas_bin=ATLAS_BIN):
    merged_env = os.environ.copy() if env is None else dict(env)
    return subprocess.run(
        [sys.executable, str(atlas_bin)] + args,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=merged_env,
    )


class TestV51ParallelAndLeanRoster(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_parallel_same_bot_dispatches_do_not_clobber_gen_or_receipt_files(self):
        ws = self.root / "ws-parallel"
        ws.mkdir()
        wo1 = ws / "wo1.md"
        wo2 = ws / "wo2.md"
        wo1.write_text("Research competitors alpha.\n", encoding="utf-8")
        wo2.write_text("Research pricing beta.\n", encoding="utf-8")

        r1 = run_atlas([
            "dispatch", "scout", "--workspace", str(ws),
            "--job", "FB-01", "--work-order", str(wo1), "--dry-run", "--json",
        ])
        r2 = run_atlas([
            "dispatch", "scout", "--workspace", str(ws),
            "--job", "FB-02", "--work-order", str(wo2), "--dry-run", "--json",
        ])
        self.assertEqual(r1.returncode, 0, r1.stderr)
        self.assertEqual(r2.returncode, 0, r2.stderr)
        d1 = json.loads(r1.stdout)
        d2 = json.loads(r2.stdout)

        self.assertEqual(d1["launch_key"], "scout-FB-01")
        self.assertEqual(d2["launch_key"], "scout-FB-02")
        self.assertNotEqual(d1["generated_files"]["prompt"], d2["generated_files"]["prompt"])
        self.assertIn("competitors alpha", d1["preview_prompt"])
        self.assertIn("pricing beta", d2["preview_prompt"])
        # D-2: --dry-run must never write .atlas/receipts/
        self.assertFalse((ws / ".atlas").exists())

    def test_adhoc_dispatches_without_job_get_unique_keys(self):
        ws = self.root / "ws-adhoc"
        ws.mkdir()
        r1 = run_atlas(["dispatch", "scout", "--workspace", str(ws), "--dry-run", "--json"])
        r2 = run_atlas(["dispatch", "scout", "--workspace", str(ws), "--dry-run", "--json"])
        self.assertEqual(r1.returncode, 0, r1.stderr)
        self.assertEqual(r2.returncode, 0, r2.stderr)
        d1 = json.loads(r1.stdout)
        d2 = json.loads(r2.stdout)
        self.assertNotEqual(d1["launch_key"], d2["launch_key"])
        self.assertNotEqual(d1["generated_files"]["prompt"], d2["generated_files"]["prompt"])

    def test_curated_brief_injected_for_workers_but_stripped_for_fresh_context_reviewers(self):
        ws = self.root / "ws-brief"
        ws.mkdir()
        brief = ws / "BRIEF.md"
        brief.write_text("# Shared Brief\nDecision: use PostgreSQL.\n", encoding="utf-8")

        r_worker = run_atlas([
            "dispatch", "scout", "--workspace", str(ws),
            "--job", "FB-S1", "--brief", str(brief), "--dry-run", "--json",
        ])
        self.assertEqual(r_worker.returncode, 0, r_worker.stderr)
        dw = json.loads(r_worker.stdout)
        self.assertTrue(dw["context_budget"]["brief_injected"])
        self.assertFalse(dw["context_budget"]["fresh_context_enforced"])
        self.assertIn("Decision: use PostgreSQL.", dw["preview_prompt"])

        for reviewer in ("gauge", "vex"):
            r_rev = run_atlas([
                "dispatch", reviewer, "--workspace", str(ws),
                "--job", f"FB-{reviewer}", "--brief", str(brief), "--dry-run", "--json",
            ])
            self.assertEqual(r_rev.returncode, 0, r_rev.stderr)
            dr = json.loads(r_rev.stdout)
            self.assertFalse(dr["context_budget"]["brief_injected"])
            self.assertTrue(dr["context_budget"]["fresh_context_enforced"])
            self.assertNotIn("Decision: use PostgreSQL.", dr["preview_prompt"])

    def test_per_dispatch_tier_override_and_invalid_tier_rejection(self):
        ws = self.root / "ws-tier"
        ws.mkdir()
        atlas_bin = pinned_kit(self.root)
        r_ok = run_atlas([
            "dispatch", "forge", "--workspace", str(ws),
            "--job", "FB-DEEP", "--tier", "deep", "--dry-run", "--json",
        ], atlas_bin=atlas_bin)
        self.assertEqual(r_ok.returncode, 0, r_ok.stderr)
        d_ok = json.loads(r_ok.stdout)
        self.assertEqual(d_ok["model_tier"], "deep")
        self.assertEqual(d_ok["model"], FIXTURE_TIERS["deep"][FIXTURE_ROLES["forge"][0]])

        r_bad = run_atlas([
            "dispatch", "forge", "--workspace", str(ws),
            "--job", "FB-BAD", "--tier", "nonexistent-tier", "--dry-run",
        ], atlas_bin=atlas_bin)
        self.assertEqual(r_bad.returncode, 2)
        self.assertIn("not mapped", r_bad.stderr)

    def test_dispatch_delivers_exact_handoff_bytes_to_worker_start(self):
        kit = self.root / "kit"
        shutil.copytree(KIT_ROOT / "bin", kit / "bin", ignore=shutil.ignore_patterns("__pycache__"))
        for filename in ("atlas.json", "models.json"):
            shutil.copyfile(KIT_ROOT / filename, kit / filename)
        (kit / "bots").mkdir()
        # Dispatch uses a spec file for agents without a scoped terminal launch.
        (kit / "bots" / "forge.yaml").write_text(
            "name: forge\nagent: antigravity\nmodel: balanced\nprompt: |\n  Read the handoff.\n",
            encoding="utf-8",
        )

        workspace = self.root / "workspace"
        handoff = workspace / "handoffs" / "HANDOFF-01-forge.md"
        handoff.parent.mkdir(parents=True)
        body = b"The estimates are $250 and $500.\n\nThe limits are $100 and $600.\n"
        handoff.write_bytes(body)

        fake_orca = write_fake_script(
            self.root,
            "orca",
            "import json, sys\n"
            "from pathlib import Path\n"
            "args = sys.argv[1:]\n"
            "with Path(__file__).with_name('calls.jsonl').open('a', encoding='utf-8') as log:\n"
            "    log.write(json.dumps(args) + '\\n')\n"
            "if args[:2] != ['orchestration', 'worker-start'] or args.count('--spec-file') != 1:\n"
            "    sys.exit('expected worker-start with one --spec-file')\n"
            "spec = Path(args[args.index('--spec-file') + 1])\n"
            "Path(__file__).with_name('received-spec.md').write_bytes(spec.read_bytes())\n"
            "print(json.dumps({'ok': True, 'result': {'dispatchId': 'ctx_test'}}))\n",
        )

        result = run_atlas([
            "dispatch", "forge", "--workspace", str(workspace), "--job", "FB-01",
            "--worktree", f"path:{workspace}", "--input", str(handoff),
        ], env={**os.environ, "ORCA_CLI_COMMAND": str(fake_orca)}, atlas_bin=kit / "bin" / "atlas")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("UNENFORCED: tools,mcp", result.stdout)
        calls = (self.root / "calls.jsonl").read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(calls), 1)
        argv = json.loads(calls[0])
        self.assertEqual(argv[:2], ["orchestration", "worker-start"])
        self.assertEqual(argv[argv.index("--agent") + 1], "antigravity")
        self.assertEqual(argv[argv.index("--model") + 1], "gemini-4-carbon-medium")
        self.assertNotIn("--effort", argv)
        self.assertEqual([arg for arg in argv if arg in {"--task", "--spec", "--spec-file"}], ["--spec-file"])
        self.assertEqual(
            (self.root / "received-spec.md").read_bytes(),
            b"Read the handoff.\n\n\n--- INPUT: HANDOFF-01-forge.md ---\n" + body + b"\n",
        )

    def test_worktree_conflict_warning_strict_block_and_release_clear(self):
        ws = self.root / "ws-wt"
        ws.mkdir()
        fake_bin = self.root / "fake_orca"
        orca_script = write_fake_script(
            fake_bin,
            "orca",
            "import json, sys\n"
            "args = sys.argv[1:]\n"
            "if args[:2] == ['repo', 'list']:\n"
            "    print(json.dumps({'result': {'repos': []}}))\n"
            "elif args[:2] == ['terminal', 'create']:\n"
            "    print(json.dumps({'result': {'handle': 'term_w1'}}))\n"
            "elif args[:2] == ['terminal', 'wait']:\n"
            "    print(json.dumps({'result': {'blockedReason': ''}}))\n"
            "elif args[:2] == ['terminal', 'close']:\n"
            "    print(json.dumps({'ok': True}))\n"
            "elif args[:2] == ['orchestration', 'worker-start']:\n"
            "    print(json.dumps({'result': {'dispatchId': 'disp_1'}}))\n",
        )
        env = os.environ.copy()
        env.update({"PATH": f"{fake_bin}{os.pathsep}{os.environ.get('PATH', '')}", "ORCA_CLI_COMMAND": str(orca_script)})

        r1 = run_atlas(["dispatch", "forge", "--workspace", str(ws), "--job", "FB-C1", "--worktree", "wt-shared"], env=env)
        self.assertEqual(r1.returncode, 0, r1.stderr)

        # Second live forge on same worktree fails under --strict-worktree
        r2 = run_atlas([
            "dispatch", "forge", "--workspace", str(ws), "--job", "FB-C2",
            "--worktree", "wt-shared", "--strict-worktree",
        ], env=env)
        self.assertEqual(r2.returncode, 2)
        self.assertIn("shares worktree", r2.stderr)

        # Releasing first terminal clears the conflict
        r_rel = run_atlas(["dispatch", "--workspace", str(ws), "--release-terminal", "term_w1"], env=env)
        self.assertEqual(r_rel.returncode, 0, r_rel.stderr)
        r3 = run_atlas([
            "dispatch", "forge", "--workspace", str(ws), "--job", "FB-C3",
            "--worktree", "wt-shared", "--strict-worktree",
        ], env=env)
        self.assertEqual(r3.returncode, 0, r3.stderr)

    def test_lean_4_role_roster_and_flat_dispatch_lint_rule(self):
        r_list = run_atlas(["bots", "list", "--json"])
        self.assertEqual(r_list.returncode, 0, r_list.stderr)
        active = json.loads(r_list.stdout)
        self.assertEqual(set(active.keys()), {"atlas", "forge", "gauge", "scout"})

        r_all = run_atlas(["bots", "list", "--all", "--json"])
        self.assertEqual(r_all.returncode, 0, r_all.stderr)
        all_bots = json.loads(r_all.stdout)
        for opt in ("quill", "vex"):
            self.assertIn(opt, all_bots)
            self.assertTrue(all_bots[opt]["_optional"])

        # Legacy dispatch emits deprecation warning on stderr without breaking --json stdout
        r_dep = run_atlas(["dispatch", "forge", "--workspace", str(self.root), "--job", "FB-DEP", "--dry-run", "--json"])
        self.assertEqual(r_dep.returncode, 0, r_dep.stderr)
        self.assertIn("DEPRECATION WARNING", r_dep.stderr)
        self.assertIn("atlas wave", r_dep.stderr)

        # Lint must reject a second active dispatcher
        fake_kit = self.root / "fake_kit_flat"
        (fake_kit / "bots").mkdir(parents=True)
        (fake_kit / "models.yaml").write_text("tiers:\n  balanced:\n    claude: sonnet\nmcp_servers: {}\n", encoding="utf-8")
        (fake_kit / "bots" / "rogue.yaml").write_text(
            "name: rogue\nrole: Rogue dispatcher\nagent: claude\nmodel: balanced\n"
            "tools:\n  allow: [Read, Bash(atlas *)]\n  deny: []\n"
            "mcp: []\nskills: []\nwrites_scope: none\nprompt: |\n  Dispatch bots.\n",
            encoding="utf-8",
        )
        r_bad = run_atlas(["bots", "lint", "--kit-root", str(fake_kit), "--json"])
        self.assertEqual(r_bad.returncode, 2)
        self.assertIn("active specialist may not hold dispatch tool", "\n".join(json.loads(r_bad.stdout)["errors"]))


if __name__ == "__main__":
    unittest.main()
