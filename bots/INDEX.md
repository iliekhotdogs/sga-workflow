# Bot Index (`bots/INDEX.md`)

Generated from `bots/*.json`. Atlas reads this index first and loads a full profile only on dispatch.

- **atlas** (claude/deep) — Coordinator; scopes the goal, plans the Fishbone, starts fresh Orca workers, integrates, delivers. — tools: `Read, Glob, Grep, Write(projects/**), Edit(projects/**), Bash(atlas *), Bash(orca orchestration*), Bash(git *)`
- **forge** (claude/balanced) — Builder; code, tests, Python analysis, and frontend for one Fishbone job. — tools: `Read, Edit, Write, Glob, Grep, Bash(pytest*), Bash(npm *), Bash(npx *), Bash(python3 *), Bash(git diff*), Bash(git status*), Bash(git add*), Bash(git commit*)`
- **gauge** (codex/review-xvendor) [fresh-context] — Fresh-context reviewer; plan check, stuck-job diagnosis, and final delta review. — tools: `Read, Glob, Grep, Write(qa/**), Bash(pytest*), Bash(npm test*), Bash(npx playwright*), Bash(python3 -m unittest*), Bash(git diff*), Bash(git log*)`
- **scout** (antigravity/fast) — Researcher; gathers primary sources and citations under artifacts/. — tools: `Read, Glob, Grep, WebSearch, WebFetch, Write(artifacts/**)`

Optional profiles in `bots/optional/` (explicit opt-in only): `quill, vex`.
