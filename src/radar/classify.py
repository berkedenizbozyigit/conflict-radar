"""conflict / risk / safe / unknown per file. Pure: takes collected changes and merge results."""
from collections import defaultdict

from radar.model import SEVERITY, FileResult, MergeResult, PairFile, PairResult, WorktreeChanges
from radar.ranges import fmt_ranges, overlaps
from radar.rules import FileContext


def _builtin(path, a, b, merge: MergeResult, conflicts: dict[str, str]):
    fa, fb = a.files.get(path), b.files.get(path)
    ov = overlaps(fa.ranges, fb.ranges) if fa and fb and fa.ranges is not None and fb.ranges is not None else []
    shown = [r for r in ov if r != (0, 0)]  # (0, 0) = both sides created the file; not a line number
    if a.status != "ok" or b.status != "ok":
        return "unknown", ov, "; ".join(f"{w.name}: {w.error}" for w in (a, b) if w.status != "ok")
    if merge.status == "unknown":
        return "unknown", ov, f"trial merge failed: {merge.error}"
    unreadable = next((f.error for f in (fa, fb) if f and f.error), None)
    if unreadable:
        return "unknown", ov, f"unreadable: {unreadable}"
    if path in conflicts:
        where = f"lines {fmt_ranges(shown)} overlap; " if shown else ""
        return "conflict", ov, f"{where}merge-tree {conflicts[path]}"
    untracked = [w.name for w, f in ((a, fa), (b, fb)) if f and f.source == "untracked"]
    if untracked:
        return "risk", ov, f"untracked in {', '.join(untracked)}; not in trial merge"
    if fa.change == fb.change == "A":
        return "risk", ov, "added on both sides; merged cleanly"
    if shown:
        return "risk", ov, f"lines {fmt_ranges(shown)} overlap; merged cleanly"
    return "risk", ov, f"lines {fmt_ranges(fa.ranges)} vs {fmt_ranges(fb.ranges)}; merged cleanly"


def classify_base(w: WorktreeChanges, base_ref: str, merge: MergeResult) -> PairResult:
    """The worktree against what the base branch got since it forked. Only trouble is listed."""
    if merge.status == "unknown":
        files = [PairFile(p, "unknown", [], f"trial merge with {base_ref} failed: {merge.error}") for p in sorted(w.files)]
    else:
        old = {f.renamed_to: f.path for f in w.files.values() if f.renamed_to}
        files = [PairFile(p, "conflict", [], f"{base_ref} changed it too, already merged; merge-tree {kind}",
                          w.files[p].renamed_to if p in w.files else None)
                 for p, kind in sorted({old.get(p, p): k for p, k in merge.conflicts.items()}.items())]
    return PairResult(w.name, base_ref, merge.status, True, files)


def classify_pair(a: WorktreeChanges, b: WorktreeChanges, merge: MergeResult, rules=(),
                  with_base: frozenset[str] = frozenset()) -> PairResult:
    """`with_base`: paths where a or b already conflicts with the base branch. When the other side did
    not change such a path itself, it only carries the base's version: not a conflict of this pair."""
    # merge-tree reports a rename/edit conflict under the new name; we key renames by the old one.
    alias = {f.renamed_to: f.path for w in (a, b) for f in w.files.values() if f.renamed_to}
    conflicts = {}
    for p, kind in merge.conflicts.items():
        p = alias.get(p, p)
        if p not in with_base or (p in a.files and p in b.files):
            conflicts.setdefault(p, kind)
    if merge.status == "conflict" and not conflicts:
        merge = MergeResult("clean", {})

    if a.status != "ok" or b.status != "ok":
        paths = sorted(a.files.keys() | b.files.keys())  # an unknown side contributes none
        merge_status = "unknown"
    else:
        paths = sorted((a.files.keys() & b.files.keys()) | conflicts.keys())
        merge_status = merge.status

    files = []
    for path in paths:
        status, ov, reason = _builtin(path, a, b, merge, conflicts)
        renamed = [(w.name, w.files[path].renamed_to) for w in (a, b) if path in w.files and w.files[path].renamed_to]
        if renamed:
            reason = "; ".join(f"renamed to {new} in {who}" for who, new in renamed) + f"; {reason}"
        ctx = FileContext(path, a.name, b.name, a.files.get(path), b.files.get(path), status, reason)
        for rule in rules:
            found = rule.evaluate(ctx)
            if found and SEVERITY.get(found.status, -1) > SEVERITY[status]:  # escalate only
                status, reason = found.status, f"{reason}; rule {rule.id}: {found.reason}"
        files.append(PairFile(path, status, ov, reason, renamed[0][1] if renamed else None))
    files.sort(key=lambda f: (-SEVERITY[f.status], f.path))
    # Rename detection is a similarity guess, so line ranges across a rename are approximate.
    approx = a.merge_base != b.merge_base or any(f.renamed_to for f in files)
    return PairResult(a.name, b.name, merge_status, approx, files)


def aggregate_files(participants: list[WorktreeChanges], pairs: list[PairResult]) -> list[FileResult]:
    """One row per path: the worst status over every pair that saw it."""
    touched = defaultdict(set)
    for w in participants:
        for p in w.files:
            touched[p].add(w.name)
    seen = defaultdict(list)
    for pr in pairs:
        for f in pr.files:
            seen[f.path].append((pr, f))

    out = []
    for path in touched.keys() | seen.keys():
        changes = [w.files[path] for w in participants if path in w.files]
        renamed = next((f.renamed_to for f in changes if f.renamed_to), None)
        if seen[path]:
            pr, f = max(seen[path], key=lambda e: SEVERITY[e[1].status])
            out.append(FileResult(path, f.status, sorted(touched[path] | {pr.a, pr.b}), f.reason, renamed))
        else:
            names = sorted(touched[path])
            errors = [f.error for f in changes if f.error]
            if errors:  # unreadable is never safe, even when only one worktree touched it
                out.append(FileResult(path, "unknown", names, f"unreadable: {errors[0]}", renamed))
            else:
                out.append(FileResult(path, "safe", names, f"only {', '.join(names)}", renamed))
    return sorted(out, key=lambda r: (-SEVERITY[r.status], r.path))
