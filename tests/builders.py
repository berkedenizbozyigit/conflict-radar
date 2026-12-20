"""Hand-built radar inputs for pure (git-free) tests."""
from radar.model import FileChange, MergeResult, WorktreeChanges

CLEAN = MergeResult("clean", {}, None)


def conflict(*paths: str) -> MergeResult:
    return MergeResult("conflict", {p: "CONFLICT (contents)" for p in paths}, None)


def wt(name, files=None, status="ok", error=None, sources=None, mb="base", root="/r"):
    """files: {path: ranges}; each range counts as that many added and deleted lines."""
    sources = sources or {}
    fc = {}
    for path, ranges in (files or {}).items():
        n = sum(e - s + 1 for s, e in ranges or [])
        fc[path] = FileChange(path, "M", sources.get(path, "committed"), ranges, added=n, deleted=n)
    path = root if name == "main" else f"{root}/.worktrees/{name.split('/')[-1]}"
    return WorktreeChanges(
        name=name, path=path, branch=name, head="h" + name, status=status, error=error,
        merge_base=mb, rev="h" + name, files=fc,
    )


def demo_worktrees():
    """Mirror of tests/make_fixture.sh: same files, ranges and line counts."""
    return [
        wt("main"),
        wt("agent/auth", {"src/routes.ts": [(40, 52)], "package.json": [(3, 3)]}),
        wt("agent/export", {"src/routes.ts": [(40, 52)], "package.json": [(16, 16)]}),
    ]


def demo_merges(a, b):
    return conflict("src/routes.ts")
