#!/usr/bin/env bash
# Builds a throwaway repo at /tmp/radar-demo with two agent worktrees whose
# edits collide: both rewrite src/routes.ts lines 40-52 (real conflict) and
# touch opposite ends of package.json (clean merge).
set -euo pipefail

# Usage: make_fixture.sh [target-dir]   (default /tmp/radar-demo; it is rm -rf'd)
DEMO="${1:-/tmp/radar-demo}"
case "$DEMO" in
  /|/*/..|*/../*) echo "refusing unsafe target: $DEMO" >&2; exit 64 ;;
  /*) ;;
  *) echo "target must be an absolute path: $DEMO" >&2; exit 64 ;;
esac
# Only wipe an empty dir or an earlier fixture (has .worktrees), never arbitrary data.
if [ -d "$DEMO" ] && [ -n "$(ls -A "$DEMO")" ] && [ ! -d "$DEMO/.worktrees" ]; then
  echo "refusing to wipe non-fixture dir: $DEMO" >&2; exit 64
fi
WT="$DEMO/.worktrees"

# Fixed identity so the fixture does not depend on the user's git config.
export GIT_AUTHOR_NAME="radar-fixture" GIT_AUTHOR_EMAIL="fixture@example.invalid"
export GIT_COMMITTER_NAME="$GIT_AUTHOR_NAME" GIT_COMMITTER_EMAIL="$GIT_AUTHOR_EMAIL"

rm -rf "$DEMO"
mkdir -p "$DEMO/src"
cd "$DEMO"
git init -q -b main
echo ".worktrees/" >> .git/info/exclude   # keep worktrees out of main's status

# --- main: routes.ts (60 lines) -------------------------------------------
{
  echo 'import { Router } from "express";'
  echo 'const router = Router();'
  for i in $(seq 3 59); do
    echo "router.get(\"/r$i\", (_req, res) => res.json({ route: $i }));"
  done
  echo 'export default router;'
} > src/routes.ts

cat > package.json <<'EOF'
{
  "name": "radar-demo",
  "version": "0.1.0",
  "private": true,
  "scripts": {
    "build": "tsc",
    "test": "vitest"
  },
  "dependencies": {
    "express": "^4.19.2"
  },
  "devDependencies": {
    "typescript": "^5.4.0",
    "vitest": "^1.6.0"
  },
  "license": "MIT"
}
EOF

echo "# radar-demo" > README.md
printf 'node_modules/\ndist/\n' > .gitignore
echo '{ "compilerOptions": { "strict": true, "outDir": "dist" } }' > tsconfig.json
echo 'import router from "./routes";
export { router };' > src/index.ts
echo 'export const slug = (s: string) => s.toLowerCase().replace(/\s+/g, "-");' > src/utils.ts

git add -A
git commit -q -m "init: routes, package.json, scaffolding"

# --- agent worktrees -------------------------------------------------------
# rewrite_routes <file> <tag>: replace lines 40-52, keep total at 60 lines.
rewrite_routes() {
  awk -v tag="$2" 'NR>=40 && NR<=52 { printf "router.post(\"/%s/%d\", (_req, res) => res.json({ %s: %d }));\n", tag, NR, tag, NR; next } { print }' \
    "$1" > "$1.tmp" && mv "$1.tmp" "$1"
}

git worktree add -q -b agent/auth "$WT/auth" main
(
  cd "$WT/auth"
  rewrite_routes src/routes.ts auth
  sed -i.bak 's/"version": "0.1.0"/"version": "0.2.0-auth"/' package.json && rm package.json.bak   # top; .bak form works on BSD and GNU sed
  git commit -qam "auth: new login routes, bump version"
)

git worktree add -q -b agent/export "$WT/export" main
(
  cd "$WT/export"
  rewrite_routes src/routes.ts export
  sed -i.bak 's/"license": "MIT"/"license": "Apache-2.0"/' package.json && rm package.json.bak   # bottom
  git commit -qam "export: CSV export routes, relicense"
)

# --- self-check ------------------------------------------------------------
for b in auth export; do
  n=$(wc -l < "$WT/$b/src/routes.ts")
  [ "$n" -eq 60 ] || { echo "FAIL: $b routes.ts has $n lines" >&2; exit 1; }
done
[ "$(git diff --name-only main agent/auth | sort | tr '\n' ' ')" = "package.json src/routes.ts " ] \
  || { echo "FAIL: agent/auth changed unexpected files" >&2; exit 1; }
echo "fixture ready: $DEMO"
