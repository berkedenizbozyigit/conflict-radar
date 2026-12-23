# CLAUDE.md

## Purpose
`radar` is a CLI that scans every git worktree of a repo (one per coding agent) and reports,
before anything is merged, which files will conflict, which are risky, and a merge order.

## Architecture (`src/radar/`)
- `cli.py`: argparse entry point (`hook` goes to `hookinstall.py`; `--repo`, `--base`, `--json`); exit codes 0/1/2/64.
- `git.py`: the only place a process is started; never raises on git failure.
- `base.py`: finds the base branch and which worktrees are already merged into it.
- `worktrees.py`: parses `git worktree list --porcelain -z`, realpath-normalised.
- `changes.py`: per-worktree changes since the merge-base (committed, staged, unstaged, untracked; renames keyed by old path).
- `ranges.py`: line ranges from `git diff -U0`, overlap checks.
- `merge.py`: trial merges via `git merge-tree --write-tree`.
- `ignore.py`: `.radarignore` patterns plus built-in defaults (`.claude-flow/`, `.swarm/`); `--no-ignore` turns it off.
- `landed.py`: is the work in the base already, through other commits? Content evidence, only 100% counts.
- `migrations.py`: two migrations with the same number.
- `classify.py`: conflict / risk / safe / unknown per file and pair.
- `order.py`: suggested merge order.
- `report.py`: JSON dict and text table.
- `model.py`: shared dataclasses. `scan.py`: glue (`scan` reads git, `assemble` is pure).
- `hook.py`: `radar hook`, run by Claude Code around Edit/Write/Bash. `hunks.py` (half-open line spans, pure) and
  `shellwrites.py` (which files a command writes, pure) feed it; `hookinstall.py` edits the settings file.
- `pulls.py`: `radar pr`, the GitHub Action (`action.yml`): this pull request against the other open ones.
- `briefing.py`: the text an agent gets at session start.
- `rules/`, `connectors/`: plugin interfaces, intentionally empty.
- `herdr/mods/conflict-radar/`: Herdr panel (`logic.js` pure and tested, `main.js` the view); install with `scripts/install-herdr.sh`.

## Commands
- Run: `uv run radar --repo <path>` (add `--json` for machine output)
- Test: `uv run python -m unittest discover -s tests`
- Panel tests: `node --test herdr/tests/logic.test.mjs`
- Demo repo: `tests/make_fixture.sh [target-dir]` (default `/tmp/radar-demo`)

## Rules
- `unknown` is never `safe`: anything unreadable or unreachable is reported as `unknown`.
- radar is read-only: no ref, index or working-tree writes. Hook state lives in `~/.local/state/radar` (`RADAR_STATE_DIR`).
- `radar hook` always exits 0 (2 would block the agent), never returns `allow`, and words messages as facts, not orders.
- No runtime dependencies; only the stdlib and the `git` binary (>= 2.38).
- Everything is in English: code, comments, docs, commit messages.
- Test first, then code: write the failing test, show it red, then fix.

## JSON schema
Defined by `to_dict()` in `src/radar/report.py` (`SCHEMA_VERSION`), built from the dataclasses
in `src/radar/model.py`. Pinned by `tests/test_report.py`.

## Herdr notes
- `herdr-app` is not on PATH; use `/Applications/Herdr.app/Contents/MacOS/Herdr`.
- Mods live under `~/.config/herdr-app/mods`.
- Never edit shipped files.
- The active layout is `agentic`.
- A mod's `init` receives `undefined` as its first argument: read overlay props with `props()`.

## Next
- `.radarignore` is done (`src/radar/ignore.py`, filtered in `scan.assemble`). Defaults: `.claude-flow/`,
  `.swarm/`. `.claude/` is deliberately not a default: repos commit shared config there.
