# GitHub Action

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
