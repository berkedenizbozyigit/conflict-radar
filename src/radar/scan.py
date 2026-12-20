"""Glue: git facts in (scan), pure classification out (assemble)."""
import os
from itertools import combinations

from radar import git
from radar.changes import collect
from radar.classify import aggregate_files, classify_pair
from radar.connectors import CONNECTORS
from radar.connectors import collect as collect_signals
from radar.merge import trial_merge
from radar.model import MergeResult, Report, WorktreeChanges
from radar.order import merge_order
from radar.rules import RULES
from radar.worktrees import parse_porcelain_z


class ScanError(Exception):
    """Setup problem (not a repo, missing base, old git): exit 64, no report."""


def assemble(repo, base_ref, base_commit, worktrees: list[WorktreeChanges], merge_fn,
             rules=None, connectors=None) -> Report:
    rules = RULES if rules is None else rules
    connectors = CONNECTORS if connectors is None else connectors
    participants = [w for w in worktrees if w.status != "ok" or w.files]  # clean worktrees can't collide
    skipped = MergeResult("unknown", {}, "worktree unknown")
    pairs = [
        classify_pair(a, b, merge_fn(a, b) if a.status == b.status == "ok" else skipped, rules)
        for a, b in combinations(participants, 2)
    ]
    return Report(
        repo=repo, base_ref=base_ref, base_commit=base_commit, worktrees=worktrees, pairs=pairs,
        files=aggregate_files(participants, pairs), order=merge_order(participants, pairs),
        rules=[r.id for r in rules], connectors=collect_signals(connectors, worktrees),
    )


def scan(repo_dir: str, base: str = "main", rules=None, connectors=None) -> Report:
    if not os.path.isdir(repo_dir):
        raise ScanError(f"not a directory: {repo_dir}")
    v = git.version(repo_dir)
    if v is None:
        raise ScanError("git not found")
    if v < git.MIN_VERSION:
        raise ScanError(f"git >= {'.'.join(map(str, git.MIN_VERSION))} required, found {v[0]}.{v[1]}")
    listing = git.run(["worktree", "list", "--porcelain", "-z"], repo_dir)
    if not listing.ok:
        raise ScanError(f"not a git repository: {repo_dir} ({listing.err_line})")
    all_wts = parse_porcelain_z(listing.out)
    if base.startswith("-"):
        raise ScanError(f"invalid base ref: {base}")
    resolved = git.run(["rev-parse", "--verify", "--quiet", f"{base}^{{commit}}"], repo_dir)
    if not resolved.ok:
        raise ScanError(f"base ref not found: {base}")
    base_commit = resolved.out.strip()

    changes = [collect(w, base_commit, repo_dir) for w in all_wts if not w.bare]
    return assemble(all_wts[0].path, base, base_commit, changes,
                    lambda a, b: trial_merge(repo_dir, a.rev, b.rev), rules, connectors)
