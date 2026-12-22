"""Glue: git facts in (scan), pure classification out (assemble)."""
import dataclasses
import os
from itertools import combinations

from radar import git
from radar.base import find_base
from radar.changes import collect
from radar.classify import aggregate_files, classify_base, classify_pair
from radar.connectors import CONNECTORS
from radar.connectors import collect as collect_signals
from radar.ignore import NONE, Ignore, IgnoreError
from radar.ignore import load as load_ignore
from radar.merge import trial_merge
from radar.model import MergeResult, Report, WorktreeChanges
from radar.order import merge_order
from radar.rules import RULES
from radar.worktrees import parse_porcelain_z


class ScanError(Exception):
    """Setup problem (not a repo, missing base, old git): exit 64, no report."""


def _without_ignored(w: WorktreeChanges, hidden) -> WorktreeChanges:
    kept = {p: f for p, f in w.files.items() if not hidden(p)}
    return dataclasses.replace(w, files=kept, ignored=len(w.files) - len(kept))


def _filter_merge(merge: MergeResult, hidden) -> MergeResult:
    if merge.status != "conflict":
        return merge
    left = {p: k for p, k in merge.conflicts.items() if not hidden(p)}
    return MergeResult("conflict", left) if left else MergeResult("clean", {})


def assemble(repo, base_ref, base_commit, worktrees: list[WorktreeChanges], merge_fn,
             rules=None, connectors=None, ignore: Ignore = NONE) -> Report:
    rules = RULES if rules is None else rules
    connectors = CONNECTORS if connectors is None else connectors
    if ignore.patterns:
        # Never hide a real path: when any worktree renames between an ignored and a visible
        # name, both names stay visible in every worktree, so git's rename conflicts still show.
        renames = [(f.path, f.renamed_to) for w in worktrees for f in w.files.values() if f.renamed_to]
        keep = {p for pair in renames if not all(map(ignore, pair)) for p in pair}
        hidden = lambda p: p not in keep and ignore(p)
        raw_merge = merge_fn
        merge_fn = lambda a, b: _filter_merge(raw_merge(a, b), hidden)
        worktrees = [_without_ignored(w, hidden) for w in worktrees]
    participants = [w for w in worktrees if w.status != "ok" or w.files]  # clean worktrees can't collide
    skipped = MergeResult("unknown", {}, "worktree unknown")
    # Behind the base: compare with it once, and do not blame other worktrees for what it changed.
    base = WorktreeChanges(name=base_ref, path=repo, branch=base_ref, head=base_commit, rev=base_commit)
    behind = [w for w in participants if w.status == "ok" and w.merge_base != base_commit]
    base_pairs = [classify_base(w, base_ref, m) for w, m in zip(behind, git.parallel(lambda w: merge_fn(w, base), behind))]
    with_base = {p.a: frozenset(f.path for f in p.files if f.status == "conflict") for p in base_pairs}
    base_pairs = [p for p in base_pairs if p.files]
    none = frozenset()
    couples = list(combinations(participants, 2))
    merges = git.parallel(lambda p: merge_fn(*p) if p[0].status == p[1].status == "ok" else skipped, couples)
    pairs = [classify_pair(a, b, m, rules, with_base.get(a.name, none) | with_base.get(b.name, none)) for (a, b), m in zip(couples, merges)]
    pairs = base_pairs + pairs
    return Report(
        repo=repo, base_ref=base_ref, base_commit=base_commit, worktrees=worktrees, pairs=pairs,
        files=aggregate_files(participants, pairs), order=merge_order(participants, pairs, base_ref),
        rules=[r.id for r in rules], connectors=collect_signals(connectors, worktrees),
        ignore=tuple(ignore.lines),
    )


def scan(repo_dir: str, base: str | None = None, rules=None, connectors=None, use_ignore: bool = True) -> Report:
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
    found = find_base(repo_dir, [w.head for w in all_wts if w.head], base)
    if not found:
        raise ScanError(f"base ref not found: {base}" if base else "no main, master, dev, develop or trunk branch: "
                        "pass --base or run `git config radar.base <branch>`")
    base, base_commit = found.ref, found.commit

    try:
        ignore = load_ignore(all_wts[0].path) if use_ignore else NONE
    except IgnoreError as e:
        raise ScanError(str(e)) from e

    changes = git.parallel(lambda w: collect(w, base_commit, repo_dir, found.has(w.head)), [w for w in all_wts if not w.bare])
    return assemble(all_wts[0].path, base, base_commit, changes,
                    lambda a, b: trial_merge(repo_dir, a.rev, b.rev), rules, connectors, ignore)
