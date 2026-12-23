"""`radar hook`, `radar hook install`, `radar hook uninstall`."""
import argparse
import json
import os
import re
import shlex
import shutil
import sys
import time

USAGE = 64
EVENTS = {
    "SessionStart": "startup|resume|clear|compact",
    "PreToolUse": "Edit|Write|NotebookEdit|Bash",
    "PostToolUse": "Bash",
    "PostToolUseFailure": "Bash",  # `sed -i ... && npm test` fails after the file was written
}
_OURS = re.compile(r"""(^|[/\\'"])radar['"]? hook$""")


def default_settings() -> str:
    return os.path.join(os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude"), "settings.json")


def without_radar(settings: dict) -> dict:
    out = json.loads(json.dumps(settings))
    hooks = out.get("hooks") or {}
    for event in list(hooks):
        groups = []
        for g in hooks[event]:
            kept = [h for h in g.get("hooks", []) if not _OURS.search(h.get("command", ""))]
            if kept or not g.get("hooks"):
                groups.append({**g, "hooks": kept} if "hooks" in g else g)
        if groups:
            hooks[event] = groups
        else:
            del hooks[event]
    if "hooks" in out and not hooks:
        del out["hooks"]
    return out


def with_radar(settings: dict, command: str) -> dict:
    out = without_radar(settings)
    for event, matcher in EVENTS.items():
        out.setdefault("hooks", {}).setdefault(event, []).append(
            {"matcher": matcher, "hooks": [{"type": "command", "command": command, "timeout": 10}]})
    return out


def _load(path: str) -> dict:
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except FileNotFoundError:
        return {}
    if not isinstance(data, dict) or not isinstance(data.get("hooks", {}), dict):
        raise ValueError("not a settings object")
    return data


def _save(path: str, data: dict) -> str | None:
    """Atomic, keeps the file mode, follows a symlinked settings file, leaves a backup."""
    path, backup = os.path.realpath(path), None
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f"{path}.radar.tmp"
    if os.path.exists(path):
        backup = f"{path}.bak-radar-{time.strftime('%Y%m%d-%H%M%S')}"
        shutil.copy2(path, backup)
        shutil.copy2(path, tmp)  # same permissions
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2, ensure_ascii=False)
        fh.write("\n")
    os.replace(tmp, path)
    return backup


def main(argv: list[str]) -> int:
    if not argv and not sys.stdin.isatty():
        from radar.hook import main as run
        return run()

    p = argparse.ArgumentParser(prog="radar hook", description=(
        "Claude Code hook: when an edit lands on lines another worktree changed, hold it once and tell the agent. "
        "Without arguments it reads one hook event from stdin."))
    sub = p.add_subparsers(dest="action", required=True)
    for name, text in (("install", "add the hook to Claude Code settings"), ("uninstall", "remove it again")):
        s = sub.add_parser(name, help=text)
        s.add_argument("--settings", default=default_settings(), help="settings file (default: %(default)s)")
        s.add_argument("--yes", action="store_true", help="do not ask")
    try:
        args = p.parse_args(argv)
    except SystemExit as e:
        return USAGE if e.code else 0

    try:
        old = _load(args.settings)
    except (OSError, ValueError) as e:
        print(f"radar hook: cannot use {args.settings}: {e}. Nothing was changed.", file=sys.stderr)
        return USAGE
    if args.action == "install":
        exe = shutil.which("radar")
        if not exe:
            print("radar hook: `radar` is not on PATH. Run: uv tool install --editable <path to conflict-radar>", file=sys.stderr)
            return USAGE
        new = with_radar(old, f"{shlex.quote(os.path.abspath(exe))} hook")
        what = "add to"
    else:
        new, what = without_radar(old), "remove from"
    if new == old:
        print(f"Nothing to do: {args.settings} is already up to date.")
        return 0

    print(f"This will {what} {args.settings} (every Claude Code session that reads this file):")
    for event, matcher in EVENTS.items():
        print(f"  {event}  {matcher}  ->  radar hook")
    if not args.yes:
        if not sys.stdin.isatty():
            print("radar hook: not a terminal; add --yes to confirm.", file=sys.stderr)
            return USAGE
        if input("Continue? [y/N] ").strip().lower() not in ("y", "yes"):
            print("Nothing was changed.")
            return 0
    backup = _save(args.settings, new)
    print("Done." + (f" Backup: {backup}" if backup else ""))
    print("New Claude Code sessions use it; running ones may need a restart.")
    return 0
