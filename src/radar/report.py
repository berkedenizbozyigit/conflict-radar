"""Report -> JSON-ready dict (schema_version 1) or a plain-text table."""
import os

from radar.model import Report

SCHEMA_VERSION = 1
STATUSES = ("conflict", "risk", "safe", "unknown")


def _ranges(rs):
    return None if rs is None else [list(r) for r in rs]


def _file(f):
    d = {"path": f.path, "change": f.change, "source": f.source, "ranges": _ranges(f.ranges)}
    if f.error:
        d["error"] = f.error
    return _with_rename(d, f)


def _with_rename(d: dict, item) -> dict:
    """`renamed_to` appears only on renamed paths (`path` stays the old name)."""
    if item.renamed_to:
        d["renamed_to"] = item.renamed_to
    return d


def _shown_path(f) -> str:
    return f"{f.path} → {f.renamed_to}" if f.renamed_to else f.path


def to_dict(r: Report) -> dict:
    return {
        "schema_version": SCHEMA_VERSION,
        "repo": r.repo,
        "base": {"ref": r.base_ref, "commit": r.base_commit},
        "worktrees": [
            {"path": w.path, "name": w.name, "branch": w.branch, "head": w.head, "merge_base": w.merge_base,
             "dirty": w.dirty, "status": w.status, "error": w.error, "added": w.added, "deleted": w.deleted,
             "gone": w.gone, "landed": None if w.landed is None else round(w.landed, 3),
             "ignored": w.ignored, "files": [_file(f) for f in sorted(w.files.values(), key=lambda f: f.path)]}
            for w in r.worktrees
        ],
        "pairs": [
            {"a": p.a, "b": p.b, "merge": p.merge, "ranges_approx": p.ranges_approx,
             "files": [_with_rename({"path": f.path, "status": f.status, "overlap": _ranges(f.overlap),
                                     "reason": f.reason}, f)
                       for f in p.files]}
            for p in r.pairs
        ],
        "files": [_with_rename({"path": f.path, "status": f.status, "worktrees": f.worktrees, "reason": f.reason}, f)
                  for f in r.files],
        "merge_order": [
            {"rank": o.rank, "branch": o.name, "conflicts": o.conflicts, "risks": o.risks,
             "unknowns": o.unknowns, "diff_lines": o.diff_lines,
             "base_conflicts": list(o.base_conflicts),
             "blocked_by": [{"branch": b, "paths": ps} for b, ps in o.blocked_by]}
            for o in r.order
        ],
        "summary": {s: r.count(s) for s in STATUSES},
        "ignore": list(r.ignore),
        "rules": r.rules,
        "connectors": [{"name": c.name, "status": c.status, "error": c.error, "signals": c.signals}
                       for c in r.connectors],
    }


def _safe(s: str) -> str:
    """Escape control chars (C0, C1, ESC) so file names or git messages can't drive the terminal."""
    return s if s.isprintable() else "".join(c if c.isprintable() else repr(c)[1:-1] for c in s)


def _some(paths, limit: int = 3) -> str:
    more = f" +{len(paths) - limit} more" if len(paths) > limit else ""
    return ", ".join(paths[:limit]) + more


def _cols(rows: list[list[str]]) -> list[str]:
    if not rows:
        return ["  (none)"]
    rows = [[_safe(c) for c in row] for row in rows]
    widths = [max(len(row[i]) for row in rows) for i in range(len(rows[0]) - 1)]
    return ["  " + "  ".join([c.ljust(w) for c, w in zip(row, widths)] + [row[-1]]).rstrip() for row in rows]


def render_table(r: Report) -> str:
    def loc(p):
        if p == r.repo:
            return "."
        return os.path.relpath(p, r.repo) if p.startswith(r.repo + os.sep) else p

    out = [f"radar  {_safe(r.repo)}  base {_safe(r.base_ref)} ({r.base_commit[:7]})", "", "WORKTREES"]
    rows = []
    for w in r.worktrees:
        if w.status != "ok":
            desc = f"unknown: {w.error}"
        elif not w.files:
            desc = ("base, " if w.branch == r.base_ref else "") + "clean (skipped)"
        else:
            desc = f"{len(w.files)} files  +{w.added} -{w.deleted}" + ("  (dirty)" if w.dirty else "")
        if w.finished:
            desc = f"already in {r.base_ref} (skipped)" + ("  (dirty)" if w.dirty else "")
        elif w.landed and w.landed >= 0.8:
            desc += f"  ({int(w.landed * 100)}% already in {r.base_ref})"
        if w.gone:
            desc += "  (folder deleted, commits only)"
        if w.status == "ok" and w.ignored:
            desc += f"  ({w.ignored} ignored)"
        rows.append([w.name, loc(w.path), desc])
    out += _cols(rows)

    out += ["", "FILES"]
    out += _cols([[f.status, _shown_path(f), " <> ".join(f.worktrees), f.reason] for f in r.files])

    out += ["", "MERGE ORDER"]
    rank_of = {o.name: o.rank for o in r.order}
    key = lambda o: (o.unknown_worktree, o.conflicts, o.unknowns, o.risks, o.diff_lines)
    rows = []
    for i, o in enumerate(r.order):
        stats = f"{o.conflicts} conflict, {o.risks} risk"
        stats += f", {o.unknowns} unknown" if o.unknowns else ""
        stats += f", {o.diff_lines} lines"
        notes = []
        if o.unknown_worktree:
            notes.append("worktree unknown: check before merging")
        if i + 1 < len(r.order) and key(o) == key(r.order[i + 1]):
            notes.append("(tie broken by name)")
        if o.base_conflicts:
            notes.append(f"-> now, with {r.base_ref}: {_some(o.base_conflicts)} conflicts")
        if o.blocked_by:
            notes.append("-> " + "; ".join(f"after #{rank_of[b]}: {_some(ps)} conflicts" for b, ps in o.blocked_by))
        rows.append([f"{o.rank}.", o.name, stats, "  ".join(notes)])
    out += _cols(rows)

    counts = " · ".join(f"{r.count(s)} {s}" for s in STATUSES)
    out += ["", f"{counts}  (exit {r.exit_code})"]
    return "\n".join(out) + "\n"
