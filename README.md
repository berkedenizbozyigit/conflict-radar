# Conflict Radar

**Know that two branches will conflict while they are still being written.**

![Two agents edit the same file. Radar holds the second edit, the agent picks another line, and the branches merge cleanly.](docs/demo.gif)

<sub>An animation. Radar's messages come from a real run, shortened.</sub>

GitHub only checks a pull request against `main`, not against the other open ones. Run a few coding agents in
parallel and you find out at merge time. Radar tells you, and the agents, before that:

| When | Who is told |
|---|---|
| A session starts | the agent learns which files others are changing |
| An edit is about to hit contested lines | the agent is stopped once, with the reason |
| Any time | you, with `radar` or in a [Herdr panel](docs/herdr-panel.md) |
| A pull request is opened | the team, in a comment |

Only git. No AI, no account, and it never touches your branches or files.

## Start

Needs [uv](https://docs.astral.sh/uv/) and git 2.38+.

```sh
uv tool install git+https://github.com/berkedenizbozyigit/conflict-radar
cd your-repo && radar       # what collides right now
radar hook install          # warn Claude Code before it edits (asks first)
```

For pull requests, add `.github/workflows/conflict-radar.yml` and get this comment:

![GitHub says a pull request is ready to merge. Below it, Conflict Radar says it conflicts with pull request 1.](docs/pull-request.png)

```yaml
name: conflict radar
on:
  pull_request:
    types: [opened, synchronize, reopened, edited]
permissions:
  contents: read
  pull-requests: write
jobs:
  radar:
    runs-on: ubuntu-latest
    steps:
      - uses: berkedenizbozyigit/conflict-radar@main
```

## Do you need it?

In two of my repositories, 21 of 123 parallel merges had a real conflict. Check yours, it runs locally:

```sh
curl -sO https://raw.githubusercontent.com/berkedenizbozyigit/conflict-radar/main/scripts/backtest.py
python3 backtest.py path/to/repo
```

## More

[How it works](docs/how-it-works.md) · [Claude Code hook](docs/claude-code-hook.md) · [GitHub Action](docs/github-action.md) · [Herdr panel](docs/herdr-panel.md)

It compares lines: two changes that merge cleanly can still break each other. Found a wrong or missing
warning? [Open an issue](https://github.com/berkedenizbozyigit/conflict-radar/issues).

MIT. [![tests](https://github.com/berkedenizbozyigit/conflict-radar/actions/workflows/tests.yml/badge.svg)](https://github.com/berkedenizbozyigit/conflict-radar/actions/workflows/tests.yml)
