"""conflict / risk / safe / unknown per file. Pure: takes collected changes and merge results."""
from collections import defaultdict

from radar.model import SEVERITY, FileResult, MergeResult, PairFile, PairResult, WorktreeChanges
from radar.ranges import fmt_ranges, overlaps
from radar.rules import FileContext


def _builtin(path, a, b, merge: MergeResult):
    fa, fb = a.files.get(path), b.files.get(path)
    ov = overlaps(fa.ranges, fb.ranges) if fa and fb and fa.ranges is not None and fb.ranges is not None else []
    if a.status != "ok" or b.status != "ok":
        return "unknown", ov, "; ".join(f"{w.name}: {w.error}" for w in (a, b) if w.status != "ok")
    if merge.status == "unknown":
        return "unknown", ov, f"trial merge failed: {merge.error}"
    unreadable = next((f.error for f in (fa, fb) if f and f.error), None)
    if unreadable:
        return "unknown", ov, f"unreadable: {unreadable}"
    if path in merge.conflicts:
        where = f"lines {fmt_ranges(ov)} overlap; " if ov else ""
        return "conflict", ov, f"{where}merge-tree {merge.conflicts[path]}"
    untracked = [w.name for w, f in ((a, fa), (b, fb)) if f and f.source == "untracked"]
    if untracked:
        return "risk", ov, f"untracked in {', '.join(untracked)}; not in trial merge"
    if ov:
        return "risk", ov, f"lines {fmt_ranges(ov)} overlap; merged cleanly"
    return "risk", ov, f"lines {fmt_ranges(fa.ranges)} vs {fmt_ranges(fb.ranges)}; merged cleanly"


def classify_pair(a: WorktreeChanges, b: WorktreeChanges, merge: MergeResult, rules=()) -> PairResult:
    if a.status != "ok" or b.status != "ok":
        paths = sorted(a.files.keys() | b.files.keys())  # an unknown side contributes none
        merge_status = "unknown"
    else:
        paths = sorted((a.files.keys() & b.files.keys()) | merge.conflicts.keys())
        merge_status = merge.status

    files = []
    for path in paths:
        status, ov, reason = _builtin(path, a, b, merge)
        ctx = FileContext(path, a.name, b.name, a.files.get(path), b.files.get(path), status, reason)
        for rule in rules:
            found = rule.evaluate(ctx)
            if found and SEVERITY.get(found.status, -1) > SEVERITY[status]:  # escalate only
                status, reason = found.status, f"{reason}; rule {rule.id}: {found.reason}"
        files.append(PairFile(path, status, ov, reason))
    files.sort(key=lambda f: (-SEVERITY[f.status], f.path))
    return PairResult(a.name, b.name, merge_status, a.merge_base != b.merge_base, files)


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
        if seen[path]:
            pr, f = max(seen[path], key=lambda e: SEVERITY[e[1].status])
            out.append(FileResult(path, f.status, sorted(touched[path] | {pr.a, pr.b}), f.reason))
        else:
            names = sorted(touched[path])
            errors = [w.files[path].error for w in participants if path in w.files and w.files[path].error]
            if errors:  # unreadable is never safe, even when only one worktree touched it
                out.append(FileResult(path, "unknown", names, f"unreadable: {errors[0]}"))
            else:
                out.append(FileResult(path, "safe", names, f"only {', '.join(names)}"))
    return sorted(out, key=lambda r: (-SEVERITY[r.status], r.path))
