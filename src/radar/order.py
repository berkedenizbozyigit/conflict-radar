"""Suggested merge order: fewest conflicts, then smallest diff. Pure and deterministic."""
from collections import defaultdict

from radar.model import OrderEntry, PairResult, WorktreeChanges, worst


def merge_order(participants: list[WorktreeChanges], pairs: list[PairResult]) -> list[OrderEntry]:
    status = {w.name: {} for w in participants}              # name -> path -> worst status
    clashes = defaultdict(lambda: defaultdict(set))           # name -> other -> conflicting paths
    for w in participants:
        for path, f in w.files.items():
            if f.error:
                status[w.name][path] = "unknown"
    for pr in pairs:
        for f in pr.files:
            for me, other in ((pr.a, pr.b), (pr.b, pr.a)):
                status[me][f.path] = worst([status[me].get(f.path, "safe"), f.status])
                if f.status == "conflict":
                    clashes[me][other].add(f.path)

    def counts(w):
        s = list(status[w.name].values())
        return s.count("conflict"), s.count("unknown"), s.count("risk")

    def key(w):
        c, u, r = counts(w)
        return (w.status != "ok", c, u, r, w.diff_lines, w.name)

    out, earlier = [], []
    for rank, w in enumerate(sorted(participants, key=key), 1):
        c, u, r = counts(w)
        blocked = [(o, sorted(clashes[w.name][o])) for o in earlier if clashes[w.name].get(o)]
        out.append(OrderEntry(rank, w.name, c, r, u, w.diff_lines, w.status != "ok", blocked))
        earlier.append(w.name)
    return out
