"""Is a worktree's work already in the base branch, through other commits (squash, cherry-pick, redo)?

Compares content, not commits: the share of the lines a worktree added that the base has in the same
file, or had at some point since the worktree forked (landed work keeps being edited). It is evidence, not proof, so only a complete match of enough lines counts as finished; anything
less is shown as a percentage and still compared.
"""
import os

from radar import git
from radar.model import WorktreeChanges
from radar.ranges import _header_path

MIN_LINES = 5       # fewer matching lines could be a coincidence
MAX_READ = 2 << 20


def _tells(line: str) -> bool:
    """Lines like `}` or `else {` are in every file and prove nothing."""
    return sum(c.isalnum() for c in line) >= 6


def touched_lines(patch: str) -> dict[str, tuple[set[str], set[str]]]:
    """`git diff -M -U0` -> old path -> (added lines, removed lines), stripped, telling ones only."""
    out: dict[str, tuple[set[str], set[str]]] = {}
    cur, body = None, False
    for line in patch.split("\n"):
        if line.startswith("diff --git "):
            path, body = _header_path(line), False
            cur = out.setdefault(path, (set(), set())) if path else None
        elif not body and line.startswith("rename from "):
            cur = out.setdefault(line[len("rename from "):], (set(), set()))
        elif line.startswith("@@ "):
            body = True
        elif body and cur is not None and line[:1] in "+-" and line:
            if _tells(line[1:]):
                cur[line[0] == "-"].add(line[1:].strip())
    return out


def score(w: WorktreeChanges, lines: dict[str, tuple[set[str], set[str]]], base_file, before=None) -> tuple[int, int]:
    """(lines found in the base, lines looked for). `base_file(path)` -> its stripped lines, or None."""
    found = total = 0
    for path, f in w.files.items():
        added, removed = lines.get(path, (set(), set()))
        there = base_file(f.renamed_to or path)
        if there is None and f.renamed_to:
            there = base_file(path)
        if f.change == "D":
            total, found = total + 1, found + (there is None)
        elif added:
            total, found = total + len(added), found + len(added & ((there or set()) | (before or {}).get(f.renamed_to or path, set())))
        elif removed:
            total, found = total + 1, found + (there is None or not removed & there)
        elif f.error or f.ranges is None or f.change == "A":  # binary, unreadable, or nothing to go by
            total += 1
    return found, total


def ever_added(merge_base: str, base_commit: str, paths: list[str], repo: str) -> dict[str, set[str]]:
    """path -> lines the base's commits added to it since the fork, also those changed again later."""
    if not paths or merge_base == base_commit:
        return {}
    r = git.run(["-c", "core.quotePath=false", "log", "-p", "-U0", "--format=", "--no-renames", "--no-ext-diff",
                 "--no-textconv", "--no-color", f"{merge_base}..{base_commit}", "--", *(f":(top,literal){p}" for p in paths)], repo)
    return {p: added for p, (added, _) in touched_lines(r.out).items()} if r.ok else {}


def file_landed(path: str, patch: str, base_text: str, before: set[str] = frozenset()) -> bool:
    """One changed file: the base has, or had since the fork, everything this patch adds."""
    added, _ = touched_lines(patch).get(path, (set(), set()))
    return len(added) >= MIN_LINES and added <= {l.strip() for l in base_text.split("\n")} | before


def measure(worktrees: list[WorktreeChanges], base_commit: str, repo: str) -> None:
    """Fills in `landed` (0.0-1.0). Reads each base file once."""
    todo = [w for w in worktrees if w.status == "ok" and w.files]
    paths = sorted({p for w in todo for f in w.files.values() for p in (f.path, f.renamed_to) if p})

    def show(path):
        r = git.run(["cat-file", "blob", f"{base_commit}:{path}"], repo)
        return {l.strip() for l in r.out.split("\n")} if r.ok else None

    base = dict(zip(paths, git.parallel(show, paths)))
    history = git.parallel(lambda w: ever_added(w.merge_base, base_commit, [f.renamed_to or f.path for f in w.files.values()], repo), todo)
    for w, before in zip(todo, history):
        lines = touched_lines(w.patch)
        for f in w.files.values():
            if f.source == "untracked" and not f.error:
                lines[f.path] = (_read(os.path.join(w.path, f.path)), set())
        found, total = score(w, lines, base.get, before)
        if total >= MIN_LINES:
            w.landed = found / total


def _read(path: str) -> set[str]:
    try:
        if os.path.islink(path) or not os.path.isfile(path) or os.path.getsize(path) > MAX_READ:
            return set()
        with open(path, encoding="utf-8", errors="replace") as fh:
            return {l.strip() for l in fh.read().split("\n") if _tells(l)}
    except OSError:
        return set()
