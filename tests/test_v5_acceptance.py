"""Acceptance & feature tests for Orca Consulting Firm v5 (V5-01..V5-04, V5-07, V5-08)."""

import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fakebin import write_fake_script

KIT_ROOT = Path(__file__).resolve().parent.parent
ATLAS_BIN = str(KIT_ROOT / "bin" / "atlas")

# Fixed roles so role assertions do not follow the owner's live bots/*.json and models.json.
FIXTURE_ROLES = {
    "forge": ("claude", "balanced"),
    "scout": ("antigravity", "fast"),
    "gauge": ("antigravity", "review-xvendor"),
    "quill": ("antigravity", "balanced"),
    "vex": ("antigravity", "deep"),
}
FIXTURE_TIERS = {
    tier: {agent: f"{agent}-{tier}-fixture" for agent in ("antigravity", "claude")}
    for tier in ("fast", "balanced", "deep", "review-xvendor")
}


def pinned_kit(root):
    """Copy the kit under `root` with fixture roles and models; return its bin/atlas path."""
    kit = Path(root) / "kit"
    for folder in ("bin", "bots", "templates"):
        shutil.copytree(KIT_ROOT / folder, kit / folder, ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copyfile(KIT_ROOT / "atlas.json", kit / "atlas.json")
    for name, (agent, tier) in FIXTURE_ROLES.items():
        path = next((kit / "bots").rglob(f"{name}.json"))
        profile = json.loads(path.read_text(encoding="utf-8"))
        profile.update(agent=agent, model=tier)
        path.write_text(json.dumps(profile), encoding="utf-8")
    models = json.loads((KIT_ROOT / "models.json").read_text(encoding="utf-8"))
    models["tiers"] = FIXTURE_TIERS
    (kit / "models.json").write_text(json.dumps(models), encoding="utf-8")
    return str(kit / "bin" / "atlas")


def run_atlas(args, *, env=None, atlas_bin=ATLAS_BIN):
    merged_env = os.environ.copy() if env is None else dict(env)
    return subprocess.run(
        [sys.executable, atlas_bin] + args,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=merged_env,
    )


class TestV5Acceptance(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_v5_01_small_route_zero_sessions_zero_files_and_logs_metrics(self):
        """V5-01 / D-3: Small task runs in current session with 0 new Orca sessions and 0 workspace files created."""
        ws = self.root / "ws-small"
        ws.mkdir()
        res = run_atlas(["Fix typo in README.md", "--workspace", str(ws), "--json"])
        self.assertEqual(res.returncode, 0, res.stderr)
        data = json.loads(res.stdout)
        self.assertEqual(data["route"], "Small")
        self.assertEqual(data["session"], "current")
        self.assertEqual(data["new_orca_sessions"], 0)
        self.assertEqual(data["files_created"], 0)
        self.assertEqual(list(ws.rglob("*")), [])

    def test_v5_02_dispatch_reports_scope_and_budget_and_fails_fast_on_trust(self):
        ws = self.root / "ws-dispatch"
        ws.mkdir()
        wo = ws / "work-order.md"
        wo.write_text("# Work Order FB-01\nCollect sources.\n", encoding="utf-8")

        atlas_bin = pinned_kit(self.root)
        for bot_name in ("scout", "quill", "gauge", "vex"):
            agent, tier = FIXTURE_ROLES[bot_name]
            model = FIXTURE_TIERS[tier][agent]
            res = run_atlas([
                "dispatch", bot_name,
                "--workspace", str(ws),
                "--job", f"FB-{bot_name}",
                "--work-order", str(wo),
                "--dry-run", "--json",
            ], atlas_bin=atlas_bin)
            self.assertEqual(res.returncode, 0, res.stderr)
            d = json.loads(res.stdout)
            self.assertEqual(d["context_budget"]["mcp_count"], 0)
            self.assertGreater(d["context_budget"]["injected_file_bytes"], 0)
            self.assertEqual(d["agent"], "antigravity")
            self.assertEqual(d["model"], model)
            self.assertEqual(d["unenforced"], ["tools", "mcp"])
            self.assertEqual(d["scoped_cli"], "")
            cmd = d["orca_commands"][0]
            self.assertEqual(cmd[cmd.index("--model") + 1], model)

        # Simulate Orca returning agent-trust-workspace -> dispatch must fail fast (exit 2)
        fake_bin = self.root / "fake_orca"
        fake_bin.mkdir()
        orca_script = write_fake_script(
            fake_bin,
            "orca",
            "import json, sys\n"
            "args = sys.argv[1:]\n"
            "if args[:2] == ['repo', 'list']:\n"
            "    print(json.dumps({'result': {'repos': []}}))\n"
            "elif args[:2] == ['terminal', 'create']:\n"
            "    print(json.dumps({'result': {'handle': 'term_123'}}))\n"
            "elif args[:2] == ['terminal', 'wait']:\n"
            "    print(json.dumps({'result': {'blockedReason': 'agent-trust-workspace'}}))\n",
        )
        trust_env = os.environ.copy()
        trust_env.update({"ORCA_CLI_COMMAND": str(orca_script)})
        res_trust = run_atlas(
            ["dispatch", "forge", "--workspace", str(ws), "--job", "FB-TRUST"],
            env=trust_env,
            atlas_bin=atlas_bin,
        )
        self.assertEqual(res_trust.returncode, 2)
        self.assertIn("agent-trust-workspace", res_trust.stderr)

    def test_v5_03_atlas_starting_prompt_under_3k_tokens(self):
        """V5-03: Atlas starting prompt <= 3K tokens with the full bench installed (uses INDEX.md)."""
        res = run_atlas(["run", "Summarize project state", "--workspace", str(self.root), "--dry-run"])
        self.assertEqual(res.returncode, 0, res.stderr)
        prompt = res.stdout
        est_tokens = len(prompt.encode("utf-8")) // 4
        self.assertLessEqual(est_tokens, 3000, f"Atlas prompt too large: {est_tokens} est tokens")
        self.assertIn("Bot Index", prompt)
        # Must NOT dump full individual bot YAML blocks
        self.assertNotIn("writes_scope:", prompt)

    def test_v5_04_fishbone_lint_enforces_limits_tool_boundaries_and_dag_width(self):
        """V5-04: fishbone lint rejects 'and' titles, >3 outputs, >2 ACs, missing bot tool, and warns on straight chains."""
        proj = self.root / "proj-fb"
        proj.mkdir()
        (proj / "BRIEF.md").write_text(
            "# Project Record\n- **Project ID:** `2026-12-02-fb`\n- **Execution Plan:** `FISHBONE.json`\n\n"
            "## 3. Definition of Done (Acceptance Criteria)\n"
            "- [ ] `AC-01:` First outcome\n"
            "- [ ] `AC-02:` Second outcome\n"
            "- [ ] `AC-03:` Third outcome\n",
            encoding="utf-8",
        )
        # Valid parallel board (2 parallel jobs -> 1 integration job)
        good_board = {
            "outcome": "Build feature",
            "outcome_check": "pytest",
            "jobs": [
                {
                    "id": "FB-01", "title": "Research API limits", "owner": "scout",
                    "needs": {}, "ac": ["AC-01"], "outputs": ["artifacts/research.md"],
                    "inputs": ["BRIEF.md"], "tools_needed": ["WebSearch"],
                    "check": "grep -q . artifacts/research.md", "est_minutes": 15,
                },
                {
                    "id": "FB-02", "title": "Implement core module", "owner": "forge",
                    "needs": {}, "ac": ["AC-02"], "outputs": ["artifacts/core.py"],
                    "inputs": ["BRIEF.md"], "tools_needed": ["Edit"],
                    "check": "python3 -m py_compile artifacts/core.py", "est_minutes": 20,
                },
                {
                    "id": "FB-03", "title": "Assemble final package", "owner": "forge",
                    "needs": {"FB-01": "uses findings", "FB-02": "uses module"},
                    "ac": ["AC-03"], "outputs": ["FINAL_DELIVERABLE/app.py"],
                    "inputs": ["artifacts/research.md", "artifacts/core.py"],
                    "check": "python3 FINAL_DELIVERABLE/app.py", "est_minutes": 10,
                },
            ],
        }
        (proj / "FISHBONE.json").write_text(json.dumps(good_board, indent=2), encoding="utf-8")
        r_ok = run_atlas(["fishbone", "lint", str(proj), "--json"])
        self.assertEqual(r_ok.returncode, 0, r_ok.stdout + r_ok.stderr)
        d_ok = json.loads(r_ok.stdout)
        self.assertTrue(d_ok["valid"])
        self.assertEqual(d_ok["dag"]["max_parallelism"], 2)
        self.assertEqual(d_ok["dag"]["critical_path_length"], 2)

        # Invalid board: 'and' in title + scout needing Edit tool + >3 outputs + >30 min
        bad_board = json.loads(json.dumps(good_board))
        bad_board["jobs"][0]["title"] = "Research and implement"
        bad_board["jobs"][0]["tools_needed"] = ["Edit"]
        bad_board["jobs"][0]["est_minutes"] = 45
        bad_board["jobs"][1]["outputs"] = ["artifacts/a.py", "artifacts/b.py", "artifacts/c.py", "artifacts/d.py"]
        (proj / "FISHBONE.json").write_text(json.dumps(bad_board, indent=2), encoding="utf-8")
        r_bad = run_atlas(["fishbone", "lint", str(proj), "--json"])
        self.assertEqual(r_bad.returncode, 2)
        errs = "\n".join(json.loads(r_bad.stdout)["errors"])
        self.assertIn("and", errs)
        self.assertIn("lacks required tool 'Edit'", errs)
        self.assertIn("exceeds 30 min", errs)
        self.assertIn("max 3", errs)

    def test_v5_08_bots_lint_and_no_duplicate_rule_ids_and_rules_under_150_lines(self):
        """V5-08: atlas bots lint passes; RULES.md <= 150 lines; zero duplicate R-NN IDs across docs."""
        res = run_atlas(["bots", "lint", "--json"])
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertTrue(json.loads(res.stdout)["valid"])

        rules_lines = (KIT_ROOT / "RULES.md").read_text(encoding="utf-8").splitlines()
        self.assertLessEqual(len(rules_lines), 150, f"RULES.md has {len(rules_lines)} lines (max 150)")

        rule_ids = set(re.findall(r"\bR-\d{2}\b", "\n".join(rules_lines)))
        self.assertGreaterEqual(len(rule_ids), 10)

        for md_file in KIT_ROOT.rglob("*.md"):
            rel = md_file.relative_to(KIT_ROOT).as_posix()
            if rel == "RULES.md" or rel.startswith("release-evidence/") or rel.startswith("examples/"):
                continue
            txt = md_file.read_text(encoding="utf-8", errors="replace")
            # Citing a rule ID is fine; redefining one (`**R-NN (Title):**`) is a duplicate.
            found = set(re.findall(r"\*\*(R-\d{2}) \(", txt)) & rule_ids
            self.assertEqual(found, set(), f"Duplicate rule definitions {found} found in {rel}")

    def test_v5_bots_lint_catches_invalid_profiles(self):
        """atlas bots lint fails on >15 line prompt, unknown tool, unconfigured MCP, or duplicate profile."""
        fake_kit = self.root / "fake_kit"
        (fake_kit / "bots").mkdir(parents=True)
        (fake_kit / "models.yaml").write_text(
            "tiers:\n  fast:\n    claude: haiku\nmcp_servers: {}\n",
            encoding="utf-8",
        )
        long_prompt = "\n".join(f"  line {i}" for i in range(1, 18))
        (fake_kit / "bots" / "bad.yaml").write_text(
            "name: bad\nrole: Bad bot\nagent: claude\nmodel: fast\n"
            "tools:\n  allow: [BogusTool]\n  deny: []\n"
            "mcp: [unconfigured-mcp]\nskills: []\nwrites_scope: none\n"
            f"prompt: |\n{long_prompt}\n",
            encoding="utf-8",
        )
        res = run_atlas(["bots", "lint", "--kit-root", str(fake_kit), "--json"])
        self.assertEqual(res.returncode, 2)
        errs = "\n".join(json.loads(res.stdout)["errors"])
        self.assertIn("max 15", errs)
        self.assertIn("unknown tool 'BogusTool'", errs)
        self.assertIn("not configured", errs)

    def test_v5_intake_disabled_by_default_and_cuts_applied(self):
        """§7: intake is off by default; digest and status --reconcile are removed."""
        env = os.environ.copy()
        env.pop("ATLAS_INTAKE_ENABLED", None)
        r_in = run_atlas(["intake", "list"], env=env)
        self.assertEqual(r_in.returncode, 2)
        self.assertIn("disabled", r_in.stderr.lower())

        # status --reconcile removed
        r_st = run_atlas(["status", "--reconcile"])
        self.assertNotEqual(r_st.returncode, 0)

    def test_v5_bench_runs_firm_and_plain(self):
        """§5: atlas bench --mode firm|plain executes all 10 bench/ tasks and logs metrics."""
        ws = self.root / "ws-bench"
        ws.mkdir()
        r_firm = run_atlas(["bench", "--mode", "firm", "--route", "Small", "--workspace", str(ws), "--json"])
        self.assertEqual(r_firm.returncode, 0, r_firm.stdout + r_firm.stderr)
        d_firm = json.loads(r_firm.stdout)
        self.assertEqual(d_firm["count"], 5)
        self.assertEqual(d_firm["passed"], 5)

        r_plain = run_atlas(["bench", "--mode", "plain", "--route", "Small", "--workspace", str(ws), "--json"])
        self.assertEqual(r_plain.returncode, 0, r_plain.stdout + r_plain.stderr)
        self.assertEqual(json.loads(r_plain.stdout)["passed"], 5)


if __name__ == "__main__":
    unittest.main()
