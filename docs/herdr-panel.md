# Herdr panel

<img src="panel.png" width="278" alt="Panel: 1 conflict, 1 risk, the files with both worktrees, and a suggested merge order">

An add-on for the [Herdr](https://herdr.dev/) desktop app. It does not come with Herdr; you add it once.

## Set up

Paste this to an agent running in Herdr:

> Read ~/.config/herdr-app/AGENTS.md, then add this mod:
> https://github.com/berkedenizbozyigit/conflict-radar/tree/main/herdr
> Also install the command it needs: uv tool install git+https://github.com/berkedenizbozyigit/conflict-radar

Or do it yourself:

```sh
uv tool install git+https://github.com/berkedenizbozyigit/conflict-radar
git clone https://github.com/berkedenizbozyigit/conflict-radar && cd conflict-radar
scripts/install-herdr.sh
```

The panel then appears on the right of the Herdr window. Open a repository with at least two worktrees to see
something in it.

**Not there?** Herdr places a new mod only once. Add this block to the `children` of a column in your own layout:

```json
{ "id": "conflict-radar", "type": "block", "size": { "px": 260 }, "min": 120, "content": { "mod": "conflict-radar" } }
```

## What it does

It runs `radar --json` in the focused space's repository every 10 seconds while visible (and on ↻). It shows the
conflict, risk and unknown counts, the files with both worktrees and the reason, and the merge order. Each file can
open a diff of the two working trees, or draft a message to the agent in one worktree; nothing is sent until you
press Send.

> **Notify costs tokens.** The message lands in the agent's terminal as a new prompt, so the agent starts working on
> it with your account. In the first test, one Notify to Claude Code cost about $0.90.
