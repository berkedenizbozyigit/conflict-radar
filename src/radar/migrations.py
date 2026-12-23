"""Two migrations with one number: git merges them cleanly, the database does not. Pure."""
import re
from collections import defaultdict

from radar.model import PairFile, PairResult, WorktreeChanges

_FILE = re.compile(r"^(?P<dir>(?:.*/)?(?:migrations?|migrate)/(?:.*/)?)(?P<num>\d{3,})(?P<stem>[_\-. ][^/]*?)(?P<ext>(?:\.(?:up|down))?\.\w+)$")


def parse(path: str) -> tuple[str, str] | None:
    """-> ((folder, number), name without extension); None when it is not a numbered migration."""
    m = _FILE.match(path)
    return ((m["dir"], m["num"]), m["stem"]) if m else None


def clashes(worktrees: list[WorktreeChanges], base_ref: str, base_paths: list[str]) -> list[PairResult]:
    """A new migration against the base's and the other worktrees' new ones with the same number."""
    taken = defaultdict(dict)  # (folder, number) -> stem -> path
    for p in base_paths:
        if key := parse(p):
            taken[key[0]].setdefault(key[1], p)
    mine = []
    for w in worktrees:
        new = {}
        for f in w.files.values():
            path = f.renamed_to or (f.path if f.change == "A" else None)
            if path and (key := parse(path)) and key[1] not in taken[key[0]]:  # already in the base: not new
                new.setdefault(key, path)
        mine.append((w, new))

    out = []
    for i, (w, new) in enumerate(mine):
        hits = [PairFile(p, "conflict", [], f"migration number {k[1]} is already used in {base_ref} by {next(iter(taken[k].values()))}")
                for (k, _), p in new.items() if taken[k]]
        if hits:
            out.append(PairResult(w.name, base_ref, "clean", False, hits))
        for other, theirs in mine[i + 1:]:
            hits = [PairFile(p, "conflict", [], f"migration number {k[1]} is also used in {other.name} by {q}")
                    for (k, stem), p in new.items() for (k2, stem2), q in theirs.items() if k == k2 and stem != stem2]
            if hits:
                out.append(PairResult(w.name, other.name, "clean", False, hits))
    return out
