"""Paths radar leaves out of every worktree's changes: built-in defaults plus `.radarignore`.

Syntax is a small subset of .gitignore, one pattern per line:
  # comment          blank lines and lines starting with # are skipped
  name               matches a file or folder called `name` at any depth
  dir/               trailing slash: only a folder (and everything under it)
  docs/*.md          a slash inside: anchored to the repo root (a leading / does the same)
  *  ?  **           * and ? stay inside one path segment; ** crosses folders
  !pattern           takes a path back in; the last matching line wins
Character classes ([abc]) are not supported; brackets match themselves.
"""
import os
import re
from dataclasses import dataclass

FILENAME = ".radarignore"
DEFAULTS = (".claude-flow/", ".swarm/")  # agent tool state, never project code
MAX_BYTES = 64 << 10


class IgnoreError(Exception):
    """.radarignore exists but cannot be used."""


def _glob_to_regex(glob: str) -> str:
    out, i = [], 0
    while i < len(glob):
        if glob.startswith("**/", i):
            out.append("(?:.*/)?")
            i += 3
        elif glob.startswith("**", i):
            out.append(".*")
            i += 2
        else:
            c = glob[i]
            out.append("[^/]*" if c == "*" else "[^/]" if c == "?" else re.escape(c))
            i += 1
    return "".join(out)


@dataclass(frozen=True)
class Pattern:
    text: str
    negate: bool
    regex: re.Pattern


def compile_pattern(line: str) -> Pattern | None:
    text = line.strip()
    if not text or text.startswith("#"):
        return None
    body, negate = (text[1:], True) if text.startswith("!") else (text, False)
    dir_only = body.endswith("/")
    body = body.strip("/") if dir_only else body.lstrip("/")
    anchored = text.lstrip("!").startswith("/") or "/" in body
    if not body:
        return None
    head = "" if anchored else "(?:.*/)?"
    tail = "/.+" if dir_only else "(?:/.+)?"
    return Pattern(text, negate, re.compile(f"^{head}{_glob_to_regex(body)}{tail}$"))


class Ignore:
    def __init__(self, lines=()):
        self.patterns = [p for p in map(compile_pattern, lines) if p]

    @property
    def lines(self) -> list[str]:
        return [p.text for p in self.patterns]

    def __call__(self, path: str) -> bool:
        ignored = False
        for p in self.patterns:
            if p.regex.match(path):
                ignored = not p.negate
        return ignored


NONE = Ignore()


def load(repo_root: str) -> Ignore:
    """Defaults, then `<repo_root>/.radarignore` if present. Unreadable -> IgnoreError, never a silent skip."""
    path = os.path.join(repo_root, FILENAME)
    try:
        with open(path, "rb") as fh:
            raw = fh.read(MAX_BYTES + 1)
    except FileNotFoundError:
        return Ignore(DEFAULTS)
    except OSError as e:
        raise IgnoreError(f"cannot read {FILENAME}: {e.strerror or e}") from e
    if len(raw) > MAX_BYTES:
        raise IgnoreError(f"{FILENAME} is larger than {MAX_BYTES} bytes")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as e:
        raise IgnoreError(f"{FILENAME} is not UTF-8") from e
    return Ignore([*DEFAULTS, *text.splitlines()])
