# How radar works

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
