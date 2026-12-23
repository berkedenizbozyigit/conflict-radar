[![tests](https://github.com/berkedenizbozyigit/conflict-radar/actions/workflows/tests.yml/badge.svg)](https://github.com/berkedenizbozyigit/conflict-radar/actions/workflows/tests.yml)

# Conflict Radar

**Know that two branches will conflict while they are still being written.**

![GitHub says a pull request is ready to merge. Below it, Conflict Radar says it conflicts with pull request 1.](docs/pull-request.png)

GitHub is right: this pull request does not conflict with `main`. It conflicts with the *other* open
one, and nobody tells you until the first of them is merged. With several coding agents working in
parallel worktrees, that happens a lot.

Radar merges every pair of open branches on trial, uncommitted work included, and speaks up in four places:

| When | Who is told | How |
|---|---|---|
| A session starts | the agent | which files other worktrees are changing, before it plans |
| An edit is about to land on contested lines | the agent | the edit is held once, with the reason |
| All the time | you | `radar` in a terminal, or a [Herdr](https://herdr.dev) panel |
| A pull request is opened | the team | the comment above |

It is read-only: it never touches your branches, index or files. No AI, no account, no
dependencies, only git.

## Start

Needs [uv](https://docs.astral.sh/uv/) and git 2.38 or newer.

```sh
uv tool install git+https://github.com/berkedenizbozyigit/conflict-radar
cd your-repo && radar       # what collides right now
radar hook install          # tell Claude Code before it edits (asks first, keeps a backup)
```

For pull requests see [GitHub Action](#github-action), for the panel see [Herdr panel](#herdr-panel).

**Is it worth it for you?** Replay your own merges, nothing leaves your machine:

```sh
curl -sO https://raw.githubusercontent.com/berkedenizbozyigit/conflict-radar/main/scripts/backtest.py
python3 backtest.py path/to/repo
```

In two repositories built with parallel agents, 21 of 123 parallel merges (17%) had a real conflict. For 15 of
those 21, both sides had committed the clash at least 10 minutes before the merge.

## Usage

```sh
radar                          # repo in the current directory
radar --repo /tmp/radar-demo   # path to any worktree of the repo
radar --base release           # when radar picks the wrong merge target
radar --json                   # machine-readable JSON (schema_version 1)
radar --no-ignore              # show every path, .radarignore and defaults included
```

For each worktree, radar collects the files changed since its merge-base with the base branch,
including uncommitted (staged, unstaged, untracked) changes. It then runs a trial merge
for every pair of worktrees and classifies each file:

- `conflict`: the trial merge conflicts on this file.
- `conflict` is also used for two different new migrations with the same number (`migrations/0021_a.sql` and `0021_b.sql`, in two worktrees or in a worktree and the base). Git merges them cleanly; the database does not.
- `risk`: both worktrees changed the file and the merge is clean. Untracked files shared by two worktrees also land here, because they are not part of the trial merge.
- `safe`: only one worktree changed the file.
- `unknown`: a source could not be read (a locked worktree whose folder is missing, a failed git command, an untracked file that is not a regular file or is larger than 32 MiB). Never treated as `safe`.

The base branch is `--base`, else `git config radar.base`, else whichever of `main`, `master`, `dev`,
`develop` and `trunk` already holds most of the worktrees' commits. Worktrees whose work is already in
the base and that have no new edits are skipped. For a worktree whose folder was deleted, its commits
are compared.

Work often reaches the base through other commits (squash merge, cherry-pick, a redo). When the base
has, or had since the worktree forked, every line a worktree added, and at least five telling ones, radar marks it
`already in dev (skipped)`. Below 100% it is still compared and the share is shown. This compares
content and is not proof: look before you delete such a worktree. `--no-ignore` compares them anyway.

Renames are matched to edits of the old path and shown as `old → new` (`renamed_to` in
JSON); the trial merge decides between `conflict` and `risk`, and the pair's
`ranges_approx` is set because rename detection is a similarity guess.

A worktree that is behind is also merged with the base branch on trial. A conflict there is reported
once, against the base, and not blamed on other worktrees that merely contain the newer base.

Suggested merge order: fewest conflicts first, then smallest diff, ties broken by
branch name.

The table output escapes control characters in file names and git messages; the JSON
output is ASCII-only. Untracked symlinks are never followed.

## Ignoring paths: `.radarignore`

Agent tools write their own state into worktrees (`.claude-flow/`, `.swarm/`). Those files are
not project code, but they can still change the merge order. radar leaves these two folders out by
default. A `.radarignore` file in the root of the main worktree adds more patterns:

```gitignore
# also leave out the shared .claude folder
.claude/
*.log
docs/**/*.png
# take a default back in
!.swarm/
```

The syntax is a subset of `.gitignore`: `dir/` matches only a folder; a pattern with a `/` in the
middle (or a leading `/`) is anchored to the repo root; `*` and `?` stay within one path segment,
`**` crosses folders; `!` takes a path back in, and the last matching line wins. Character classes
(`[abc]`) are not supported.

Ignored paths are left out of every worktree before classification, so they never add a conflict,
a risk or diff lines. The table shows how many were left out (`(3 ignored)`); JSON has `ignored`
per worktree and the patterns in effect under `ignore`. One exception keeps renames honest: if a
worktree moves a file between an ignored and a visible path, both names stay visible everywhere.
An unreadable `.radarignore` stops the scan with exit code 64 instead of being skipped.

`.claude/` is not ignored by default, because many repos commit shared commands and settings
there, and two agents editing the same file is a real conflict.

To build a demo repo: `tests/make_fixture.sh [target-dir]` (default `/tmp/radar-demo`).

## Exit codes

- `0`: no conflict and no unknown source.
- `1`: at least one file is `conflict`.
- `2`: no `conflict`, but at least one source is `unknown`.
- `64`: usage or setup error, e.g. bad argument, not a git repository, base ref not found, git < 2.38.

`1` takes precedence over `2`: when there are both conflicts and unknowns, the exit code is `1`.

## Claude Code hook

`radar hook` tells an agent about an overlap *before* it writes, so it can pick other lines or go
ahead knowingly, without a person or a Notify in between.

```sh
radar hook install      # shows what it adds to ~/.claude/settings.json, asks, keeps a backup
radar hook uninstall
scripts/try-hook.sh     # or try it first in a throwaway repo, your settings untouched
```

- **Session start**: the agent gets a short list of the other worktrees with open work, the files they
  changed and how long ago, plus conflicts its own worktree already has. Nothing is added when no one
  else has open work.
- **Edit, Write, NotebookEdit**: when the lines it is about to change were also changed in another
  worktree (committed or not), the call is held once with the facts. The same edit sent again goes
  through. An edit to other lines of such a file is not held; the agent gets one short note.
- **Bash**: a command that seems to write such a file (`sed -i`, `>`, `tee`, a Python or Node one-liner)
  is held once. After every command that is not read-only, radar compares the files and reports
  changes that really landed on the other worktree's lines, also when the command failed.
- radar never approves a call, so your permission rules stay in force, and it never blocks twice for
  the same lines in one session.
- If radar itself fails, the edit goes ahead; the error is logged and shown to you once per session.
- Decisions are logged to `~/.local/state/radar/hook.jsonl` (paths and timings, never command text).

Limits: Claude Code only. Files written by a background command, or in a worktree other than the
command's own, are not reported. It compares lines, so it does not see two changes that merge
cleanly but break each other.

## GitHub Action

GitHub warns about conflicts with the base branch, not about two open pull requests that will
conflict with each other. This action comments on a pull request when that is the case, and also
when two of them add a migration with the same number.

```yaml
# .github/workflows/conflict-radar.yml
name: conflict radar
on:
  pull_request:
    types: [opened, synchronize, reopened, edited]  # edited: the base branch was changed
permissions:
  contents: read
  pull-requests: write
jobs:
  radar:
    runs-on: ubuntu-latest
    steps:
      - uses: berkedenizbozyigit/conflict-radar@main
```

It keeps one comment up to date and writes nothing when there is nothing to report. It checks a pull
request when that one changes, so the other side's comment can be older. Pull requests from forks get
a read-only token: their result is in the job summary instead. Inputs: `comment: false` for the
summary only, `fail-on-conflict: true` to fail the check. No code from a pull request is run.

## Herdr panel

<img src="docs/panel.png" width="278" alt="Panel: 1 conflict, 1 risk, the files with both worktrees, and a suggested merge order">

`herdr/mods/conflict-radar/` is a panel for the Herdr desktop app. It runs
`radar --json` in the focused space's repo every 10 seconds while the panel is visible (and on ↻),
shows the conflict / risk / unknown counts, the files with both worktrees and the reason, and the
merge order. Each file can open a diff of the two working trees in a pane, or preview a message to
the agent in one worktree and send it with `hc send` once you confirm.

> **Notify costs tokens.** The message lands in the agent's terminal as a new prompt, so the
> agent starts working on it with your account. In the first test, one Notify to Claude Code cost
> about $0.90. Read the preview before you press Send.

```sh
uv tool install --editable .   # puts radar in ~/.local/bin, where Herdr finds it
scripts/install-herdr.sh       # copies the mod to ~/.config/herdr-app/mods and runs herdr-app check
```

The script copies rather than symlinks: Herdr loads a symlinked mod but does not hot-reload it.
To place the panel under Changes in a personal layout, add this block after `panel-body` in the
`panel` column's `children`:

```json
{ "id": "conflict-radar", "type": "block", "size": { "px": 260 }, "min": 120, "content": { "mod": "conflict-radar" } }
```

## Tests

```sh
uv run python -m unittest discover -s tests
node --test herdr/tests/logic.test.mjs
```

## License

MIT, see [LICENSE](LICENSE).
