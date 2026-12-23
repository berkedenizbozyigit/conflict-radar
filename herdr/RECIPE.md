# Conflict Radar

See which parallel agents are about to conflict, before anything is merged. A panel for the right column:
counts, the files with both worktrees, and the order to merge in.

![Conflict radar panel](preview.png)

## What you see

- Three tiles: conflict, risk, unknown.
- One row per file and pair of worktrees, for example `src/routes.ts`, `agent/auth <-> agent/export`.
- A suggested merge order, with what will conflict after each step.
- Notes for paths left out by `.radarignore` and for worktrees whose work is already in the base branch.
- Calm one-line messages when there is only one worktree, or when `radar` is not installed.

## How it behaves

- Runs `radar --json` in the focused space's repository every 10 seconds while visible, and on the refresh button.
- **Open diff** shows both working copies of the file in a pane.
- **Notify** drafts a message to the agent in one of the worktrees. You edit it and press Send; nothing is sent by itself.
- Palette command: `Conflict radar: refresh`.

## Built from

- The mod: `mods/conflict-radar/` next to this file (`mod.json`, `main.js`, `logic.js`).
- The `radar` command, which the mod runs: `uv tool install git+https://github.com/berkedenizbozyigit/conflict-radar`
- `mod.json` has `"place": "right"`: Herdr docks the panel on the right the first time it sees the mod.
- To put it somewhere else, use this block in your own layout, never in one that ships with Herdr:

```json
{ "id": "conflict-radar", "type": "block", "size": { "px": 260 }, "min": 120, "content": { "mod": "conflict-radar" } }
```

## Watch out

- Needs git 2.38 or newer and `radar` in `~/.local/bin`.
- Notify starts a turn in that agent, on your account. It costs tokens.
- It compares text. Two changes that merge cleanly can still break each other.
- The mod is copied, not linked: Herdr does not hot-reload a linked mod. Copy it again after an update.
- Herdr docks a mod only the first time it sees the folder. If the panel was removed, add the block above.

## Done when

- `herdr-app check` passes.
- In a repository with two worktrees that changed the same lines, the panel shows 1 conflict and names both.
  `tests/make_fixture.sh` in the repository builds such a repository in `/tmp/radar-demo`.
- In a folder that is not a git repository, the panel shows a calm message and no error.
