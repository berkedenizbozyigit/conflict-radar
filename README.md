[![tests](https://github.com/berkedenizbozyigit/conflict-radar/actions/workflows/tests.yml/badge.svg)](https://github.com/berkedenizbozyigit/conflict-radar/actions/workflows/tests.yml)

# Conflict Radar — pre-merge conflict radar for parallel coding agents

`radar` scans every git worktree in a repository and shows which files will collide
before anything is merged. It only calls git, has no external dependencies, and is
read-only: it never touches refs, the index or working trees. Requires git ≥ 2.38
(`git merge-tree --write-tree`).

## Usage

```sh
uv run radar                          # repo in the current directory, base: main
uv run radar --repo /tmp/radar-demo   # path to any worktree of the repo
uv run radar --base develop           # when the merge target is not main
uv run radar --json                   # machine-readable JSON (schema_version 1)
```

For each worktree, radar collects the files changed since its merge-base with `main`,
including uncommitted (staged, unstaged, untracked) changes. It then runs a trial merge
for every pair of worktrees and classifies each file:

- `conflict`: the trial merge conflicts on this file.
- `risk`: both worktrees changed the file and the merge is clean. Untracked files shared by two worktrees also land here, because they are not part of the trial merge.
- `safe`: only one worktree changed the file.
- `unknown`: a source could not be read (deleted worktree, failed git command, an untracked file that is not a regular file or is larger than 32 MiB). Never treated as `safe`.

Renames are matched to edits of the old path and shown as `old → new` (`renamed_to` in
JSON); the trial merge decides between `conflict` and `risk`, and the pair's
`ranges_approx` is set because rename detection is a similarity guess.

Suggested merge order: fewest conflicts first, then smallest diff, ties broken by
branch name.

The table output escapes control characters in file names and git messages; the JSON
output is ASCII-only. Untracked symlinks are never followed.

To build a demo repo: `tests/make_fixture.sh [target-dir]` (default `/tmp/radar-demo`).

## Exit codes

- `0`: no conflict and no unknown source.
- `1`: at least one file is `conflict`.
- `2`: no `conflict`, but at least one source is `unknown`.
- `64`: usage or setup error, e.g. bad argument, not a git repository, base ref not found, git < 2.38.

`1` takes precedence over `2`: when there are both conflicts and unknowns, the exit code is `1`.

## Tests

```sh
uv run python -m unittest discover -s tests
```

## License

MIT, see [LICENSE](LICENSE).
