import argparse
import json
import sys

from radar import __version__
from radar.report import _safe, render_table, to_dict
from radar.scan import ScanError, scan

EXIT_USAGE = 64  # 2 already means "unknown", so argparse's default usage code is remapped


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        self.print_usage(sys.stderr)
        self.exit(EXIT_USAGE, f"{self.prog}: error: {message}\n")


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["hook"]:
        from radar.hookinstall import main as hook_main  # not loaded for a normal scan
        return hook_main(argv[1:])
    if argv[:1] == ["pr"]:
        from radar.pulls import main as pr_main
        return pr_main(argv[1:])
    p = _Parser(
        prog="radar",
        description="Pre-merge conflict radar for parallel git worktrees. Read-only.",
        epilog="`radar hook --help`: warn Claude Code before it edits contested lines. "
               "exit codes: 0 no conflict, 1 conflict, 2 unknown (unreadable source), 64 usage/setup error",
    )
    p.add_argument("--repo", default=".", help="any worktree of the repository (default: .)")
    p.add_argument("--base", help="branch the worktrees merge into (default: `git config radar.base`, "
                   "else the one of main/master/dev/develop/trunk that already holds most of their commits)")
    p.add_argument("--json", action="store_true", help="print the JSON report (schema_version 1)")
    p.add_argument("--no-ignore", action="store_true",
                   help="show every changed path: no .radarignore, no built-in defaults, "
                        "and worktrees whose work is already in the base are compared too")
    p.add_argument("--version", action="version", version=f"radar {__version__}")
    try:
        args = p.parse_args(argv)
    except SystemExit as e:  # --help/--version/usage errors: return instead of exiting the caller
        return e.code if isinstance(e.code, int) else 0

    try:
        report = scan(args.repo, args.base, use_ignore=not args.no_ignore)
    except ScanError as e:
        print(f"radar: {_safe(str(e))}", file=sys.stderr)  # may echo paths and git stderr
        return EXIT_USAGE

    if args.json:
        print(json.dumps(to_dict(report), indent=2))  # ASCII-only: C1 controls are escaped too
    else:
        sys.stdout.write(render_table(report))
    return report.exit_code
