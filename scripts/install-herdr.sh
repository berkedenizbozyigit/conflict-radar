#!/bin/sh
# Copy the Herdr panel mod into Herdr's home and check it.
# Copies, not symlinks: Herdr loads a symlinked mod but does not hot-reload it.
# Usage: scripts/install-herdr.sh   (HERDR_APP_HOME and HERDR_APP override the defaults)
set -eu

repo=$(cd "$(dirname "$0")/.." && pwd)
src="$repo/herdr/mods/conflict-radar"
app_home="${HERDR_APP_HOME:-$HOME/.config/herdr-app}"
dest="$app_home/mods/conflict-radar"
marker="$dest/.installed-by-conflict-radar"
herdr="${HERDR_APP:-$(command -v herdr-app || echo /Applications/Herdr.app/Contents/MacOS/Herdr)}"

[ -d "$app_home/mods" ] || { echo "install-herdr: $app_home/mods not found; start Herdr once first" >&2; exit 64; }
if [ -L "$dest" ] || { [ -e "$dest" ] && [ ! -f "$marker" ]; }; then
  echo "install-herdr: $dest exists and was not installed by this script; not touching it" >&2
  exit 64
fi

mkdir -p "$dest"
touch "$marker"
# Helpers first, main.js last: Herdr reloads on each save, so main.js never sees an old logic.js.
cp "$src/logic.js" "$src/mod.json" "$dest/"
cp "$src/main.js" "$dest/"
echo "installed: $dest"

"$herdr" check "$dest"
