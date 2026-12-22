#!/usr/bin/env bash
# Try `radar hook` from this checkout with a real Claude Code session, without touching your own
# settings: builds the demo repo and enables the hook in its agent/auth worktree only.
set -euo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
TARGET="${1:-/tmp/radar-hook-exp}"

(cd "$REPO" && uv sync -q --locked)
bash "$REPO/tests/make_fixture.sh" "$TARGET"
echo ".claude/" >> "$TARGET/.git/info/exclude"
AUTH="$TARGET/.worktrees/auth"
PATH="$REPO/.venv/bin:$PATH" radar hook install --yes --settings "$AUTH/.claude/settings.local.json"
echo
echo "next: cd $AUTH && claude --setting-sources project,local"
