# Herdr panel

<img src="panel.png" width="278" alt="Panel: 1 conflict, 1 risk, the files with both worktrees, and a suggested merge order">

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
