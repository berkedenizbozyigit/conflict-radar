"""What each worktree changed since its merge-base with the base, uncommitted work included."""
import errno
import os
import stat

from radar import git
from radar.model import FileChange, WorktreeChanges
from radar.ranges import parse_unified_zero
from radar.worktrees import Worktree

DIFF = ["diff", "--no-renames", "--no-ext-diff", "--no-textconv", "--no-color"]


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


def collect(wt: Worktree, base_commit: str, repo: str) -> WorktreeChanges:
    c = WorktreeChanges(name=wt.name, path=wt.path, branch=wt.branch, head=wt.head)

    def fail(msg):
        c.status, c.error, c.files = "unknown", msg, {}
        return c

    if wt.prunable or not os.path.isdir(wt.path):
        return fail(f"worktree missing ({wt.prunable or 'path not found'})")
    if not wt.head:
        return fail("worktree has no HEAD")
    mb = git.run(["merge-base", base_commit, wt.head], repo)
    if not mb.ok:
        return fail(f"no merge-base with base: {mb.err_line}")
    c.merge_base = mb.out.strip()

    runs = {
        "status": [*DIFF, "--name-status", "-z", c.merge_base],   # merge-base -> working tree
        "numstat": [*DIFF, "--numstat", "-z", c.merge_base],
        "patch": [*DIFF, "-U0", c.merge_base],
        "committed": [*DIFF, "--name-only", "-z", c.merge_base, wt.head],
        "staged": [*DIFF, "--cached", "--name-only", "-z"],
        "unstaged": [*DIFF, "--name-only", "-z"],
        "untracked": ["ls-files", "--others", "--exclude-standard", "-z"],
    }
    res = {k: git.run(args, wt.path) for k, args in runs.items()}
    bad = next((r for r in res.values() if not r.ok), None)
    if bad:
        return fail(bad.err_line)

    names = git.nul_split(res["status"].out)
    letters = dict(zip(names[1::2], names[0::2]))
    stats = {}
    for rec in git.nul_split(res["numstat"].out):
        added, deleted, path = rec.split("\t", 2)
        stats[path] = (int(added) if added != "-" else 0, int(deleted) if deleted != "-" else 0)
    ranges = parse_unified_zero(res["patch"].out)
    layers = {k: set(git.nul_split(res[k].out)) for k in ("unstaged", "staged")}

    for path, letter in letters.items():
        source = next((k for k in ("unstaged", "staged") if path in layers[k]), "committed")
        added, deleted = stats.get(path, (0, 0))
        c.files[path] = FileChange(path, letter[:1], source, ranges.get(path), added, deleted)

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
