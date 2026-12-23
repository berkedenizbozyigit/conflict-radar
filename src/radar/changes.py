"""What each worktree changed since its merge-base with the base, uncommitted work included."""
import errno
import os
import stat

from radar import git
from radar.model import FileChange, WorktreeChanges
from radar.ranges import parse_unified_zero
from radar.worktrees import Worktree

DIFF = ["diff", "--no-ext-diff", "--no-textconv", "--no-color"]
RENAMES = [*DIFF, "-M"]           # what changed: renames detected, so they can be matched to edits of the old path
NO_RENAMES = [*DIFF, "--no-renames"]  # which layer it is in: plain path lists, old and new names both listed


def _parse_name_status(text: str) -> dict[str, tuple[str, str | None]]:
    """-z name-status -> {path: (letter, renamed_to)}; renames are keyed by their old path."""
    out, f, i = {}, git.nul_split(text), 0
    while i < len(f):
        letter = f[i][:1]
        if letter in "RC":
            old, new = f[i + 1], f[i + 2]
            if letter == "R":
                out[old] = ("R", new)
            else:  # copy (only with -C): the old file is untouched
                out[new] = ("A", None)
            i += 3
        else:
            out[f[i + 1]] = (letter, None)
            i += 2
    return out


def _parse_numstat(text: str) -> dict[str, tuple[int, int]]:
    """-z numstat -> {path: (added, deleted)}; a rename is '<a>\\t<d>\\t' then old and new path."""
    out, f, i = {}, git.nul_split(text), 0
    while i < len(f):
        added, deleted, path = f[i].split("\t", 2)
        if path:
            i += 1
        else:
            path, i = f[i + 1], i + 3
        out[path] = (int(added) if added != "-" else 0, int(deleted) if deleted != "-" else 0)
    return out


def _committed_only(c: WorktreeChanges, repo: str, fail) -> WorktreeChanges:
    span = [c.merge_base, c.head]
    res = [git.run([*RENAMES, *a, *span], repo) for a in (["--name-status", "-z"], ["--numstat", "-z"], ["-U0"])]
    bad = next((r for r in res if not r.ok), None)
    if bad:
        return fail(bad.err_line)
    stats, ranges = _parse_numstat(res[1].out), parse_unified_zero(res[2].out)
    c.patch = res[2].out
    for path, (letter, renamed_to) in _parse_name_status(res[0].out).items():
        added, deleted = stats.get(path, (0, 0))
        c.files[path] = FileChange(path, letter, "committed", ranges.get(path), added, deleted, renamed_to=renamed_to)
    c.rev = c.head
    return c


MAX_COUNT_BYTES = 32 << 20  # bigger untracked files become `unknown` instead of being read whole


def _count_lines(path: str) -> int:
    """Lines in an untracked file. Never follows symlinks, never blocks on FIFOs or devices."""
    if stat.S_ISLNK(os.lstat(path).st_mode):
        return 1  # git stores a symlink as a one-line blob holding its target
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0))
    with os.fdopen(fd, "rb") as fh:
        if not stat.S_ISREG(os.fstat(fh.fileno()).st_mode):
            raise OSError(errno.EINVAL, "not a regular file")
        n, last, total = 0, b"\n", 0
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            total += len(chunk)
            if total > MAX_COUNT_BYTES:
                raise OSError(errno.EFBIG, f"larger than {MAX_COUNT_BYTES} bytes, not counted")
            n += chunk.count(b"\n")
            last = chunk[-1:]
    return n + (last != b"\n")


def _is_clean(wt: Worktree) -> bool:
    r = git.run(["status", "--porcelain", "-z"], wt.path)
    return r.ok and not r.out


def collect(wt: Worktree, base_commit: str, repo: str, merged: bool = False) -> WorktreeChanges:
    """`merged`: the base already has every commit of this worktree."""
    c = WorktreeChanges(name=wt.name, path=wt.path, branch=wt.branch, head=wt.head)

    def fail(msg):
        c.status, c.error, c.files = "unknown", msg, {}
        return c

    if not wt.head:
        return fail("worktree has no HEAD")
    # A deleted folder has no uncommitted work left, so its commits are the whole story. A locked
    # worktree may just be on a drive that is not mounted: git does not call it prunable, nor do we.
    c.gone = wt.prunable is not None
    if not c.gone and not os.path.isdir(wt.path):
        return fail("worktree missing (path not found)")
    if merged and (c.gone or _is_clean(wt)):
        c.merge_base, c.rev = wt.head, wt.head
        return c
    mb = git.run(["merge-base", base_commit, wt.head], repo)
    if not mb.ok:
        return fail(f"no merge-base with base: {mb.err_line}")
    c.merge_base = mb.out.strip()

    if c.gone:
        return _committed_only(c, repo, fail)

    runs = {
        "status": [*RENAMES, "--name-status", "-z", c.merge_base],   # merge-base -> working tree
        "numstat": [*RENAMES, "--numstat", "-z", c.merge_base],
        "patch": [*RENAMES, "-U0", c.merge_base],
        "committed": [*NO_RENAMES, "--name-only", "-z", c.merge_base, wt.head],
        "staged": [*NO_RENAMES, "--cached", "--name-only", "-z"],
        "unstaged": [*NO_RENAMES, "--name-only", "-z"],
        "untracked": ["ls-files", "--others", "--exclude-standard", "-z"],
    }
    res = {k: git.run(args, wt.path) for k, args in runs.items()}
    bad = next((r for r in res.values() if not r.ok), None)
    if bad:
        return fail(bad.err_line)

    stats = _parse_numstat(res["numstat"].out)
    ranges = parse_unified_zero(res["patch"].out)
    c.patch = res["patch"].out
    layers = {k: set(git.nul_split(res[k].out)) for k in ("unstaged", "staged")}

    for path, (letter, renamed_to) in _parse_name_status(res["status"].out).items():
        names = {path, renamed_to} - {None}
        source = next((k for k in ("unstaged", "staged") if names & layers[k]), "committed")
        added, deleted = stats.get(path, (0, 0))
        c.files[path] = FileChange(path, letter, source, ranges.get(path), added, deleted, renamed_to=renamed_to)

    untracked = [p for p in git.nul_split(res["untracked"].out) if not p.endswith("/")]  # skip nested repos
    for path in untracked:
        try:
            c.files[path] = FileChange(path, "A", "untracked", [(0, 0)], _count_lines(os.path.join(wt.path, path)))
        except OSError as e:
            c.files[path] = FileChange(path, "A", "untracked", None, error=e.strerror or str(e))

    c.dirty = bool(layers["unstaged"] or layers["staged"] or untracked)
    c.rev = wt.head
    if layers["unstaged"] or layers["staged"]:
        # A commit of the tracked working state, without touching refs, index or files.
        snap = git.run(["stash", "create"], wt.path)
        if not snap.ok:
            return fail(f"cannot snapshot uncommitted changes: {snap.err_line}")
        c.rev = snap.out.strip() or wt.head
    return c
