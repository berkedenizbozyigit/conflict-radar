"""The only place radar starts a process."""
import os
import re
import subprocess
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

MIN_VERSION = (2, 38)  # merge-tree --write-tree


@dataclass(frozen=True)
class GitResult:
    code: int
    out: str
    err: str

    @property
    def ok(self) -> bool:
        return self.code == 0

    @property
    def err_line(self) -> str:
        return next((l for l in self.err.splitlines() if l.strip()), f"git exited {self.code}")


def _env() -> dict:
    return {
        **os.environ,
        "LC_ALL": "C", "LANG": "C",   # stable, parseable messages
        "GIT_OPTIONAL_LOCKS": "0",    # read-only: no opportunistic index refresh writes
        "GIT_TERMINAL_PROMPT": "0",
    }


def run(args: list[str], cwd: str, stdin: str = "") -> GitResult:
    """Never raises on git failure: callers turn failures into `unknown`."""
    try:
        p = subprocess.run(
            ["git", *args], cwd=cwd, env=_env(), input=stdin, capture_output=True,
            encoding="utf-8", errors="replace",
        )
    except OSError as e:  # git missing, cwd gone
        return GitResult(127, "", str(e))
    return GitResult(p.returncode, p.stdout, p.stderr)


def version(cwd: str) -> tuple[int, int] | None:
    m = re.search(r"git version (\d+)\.(\d+)", run(["version"], cwd).out)
    return (int(m[1]), int(m[2])) if m else None


def parallel(fn, items) -> list:
    """map() in threads, in order: radar mostly waits for git processes."""
    items = list(items)
    if len(items) < 2:
        return [fn(i) for i in items]
    with ThreadPoolExecutor(min(len(items), max(4, os.cpu_count() or 4))) as pool:
        return list(pool.map(fn, items))


def nul_split(text: str) -> list[str]:
    return [p for p in text.split("\0") if p]
