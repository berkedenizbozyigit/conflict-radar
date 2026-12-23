"""What an agent should know before it plans: who else is changing what, right now. Pure except last_active."""
import os
import time

from radar.model import Report, WorktreeChanges

MAX_WORKTREES = 6
MAX_FILES = 8


def last_active(w: WorktreeChanges, commit_time: int = 0) -> float:
    """Newest of the last commit and the last write to a file that is not committed."""
    times = [commit_time]
    for f in w.files.values():
        if f.source != "committed" and not w.gone:
            try:
                times.append(os.lstat(os.path.join(w.path, f.renamed_to or f.path)).st_mtime)
            except OSError:  # deleted: its time is unknown
                pass
    return max(times)


def ago(seconds: float) -> str:
    for size, unit in ((86400, "day"), (3600, "hour"), (60, "minute")):
        if seconds >= size:
            n = int(seconds // size)
            return f"{n} {unit}{'s' if n > 1 else ''} ago"
    return "just now"


def _files(paths: list[str]) -> str:
    more = f" and {len(paths) - MAX_FILES} more" if len(paths) > MAX_FILES else ""
    return ", ".join(paths[:MAX_FILES]) + more


def text(report: Report, me: str, active: dict[str, float], now: float | None = None) -> str | None:
    """None when no other worktree has open work: silence costs nothing."""
    now = time.time() if now is None else now
    others = [w for w in report.worktrees if w.path != me and w.status == "ok" and w.files and not w.finished]
    if not others:
        return None
    others.sort(key=lambda w: (-active.get(w.name, 0), w.name))
    out = [f"Conflict radar: other worktrees of this repository have work that is not in {report.base_ref} yet."]
    for w in others[:MAX_WORKTREES]:
        when = f", last change {ago(max(0, now - active[w.name]))}" if active.get(w.name) else ""
        out.append(f"- {w.name}{when}: {_files(sorted(f.renamed_to or f.path for f in w.files.values()))}")
    if len(others) > MAX_WORKTREES:
        out.append(f"- and {len(others) - MAX_WORKTREES} more worktrees")
    mine = next((w.name for w in report.worktrees if w.path == me), None)
    clash = {}
    for p in report.pairs:
        if mine in (p.a, p.b) and p.a != p.b:
            paths = [f.path for f in p.files if f.status == "conflict"]
            if paths:
                clash.setdefault(p.b if p.a == mine else p.a, []).extend(paths)
    for other, paths in clash.items():
        out.append(f"This worktree already conflicts with {other} in: {_files(sorted(set(paths)))}")
    unknown = [w.name for w in report.worktrees if w.status != "ok"]
    if unknown:
        out.append(f"Could not be read, so unknown: {', '.join(unknown[:MAX_WORKTREES])}")
    out.append("This is the state at the start of the session; the command `radar` shows the current one.")
    return "\n".join(out)
