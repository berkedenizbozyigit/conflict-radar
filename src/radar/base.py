"""Which branch do the worktrees merge into? And which of them are already in it?"""
from dataclasses import dataclass

from radar import git

USUAL = ("main", "master", "dev", "develop", "trunk")  # on a tie the first one wins


@dataclass(frozen=True)
class Base:
    ref: str
    commit: str
    open_heads: frozenset[str]  # worktree HEADs with commits the base does not have

    def has(self, head: str) -> bool:
        return head not in self.open_heads


def _missing(commit: str, heads: list[str], cwd: str) -> set[str] | None:
    """Commits reachable from the heads but not from `commit`."""
    r = git.run(["rev-list", "--stdin"], cwd, stdin="\n".join([*heads, f"^{commit}"]) + "\n")
    return set(r.out.split()) if r.ok else None


def find_base(cwd: str, heads: list[str], ref: str | None = None) -> Base | None:
    """`ref`, else `git config radar.base`, else the usual branch that already holds most of the
    worktrees' commits: a repo whose agents merge into dev is measured against dev, not main."""
    heads = sorted(set(heads))
    ref = ref or git.run(["config", "--get", "radar.base"], cwd).out.strip() or None
    if ref:
        if ref.startswith("-"):
            return None
        r = git.run(["rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}"], cwd)
        names = [(ref, r.out.strip())] if r.ok else []
    else:
        r = git.run(["for-each-ref", "--format=%(refname:short) %(objectname)", *(f"refs/heads/{n}" for n in USUAL)], cwd)
        found = dict(l.rsplit(" ", 1) for l in r.out.splitlines())
        names = [(n, found[n]) for n in USUAL if n in found]
    best = None
    for (name, commit), missing in zip(names, git.parallel(lambda n: _missing(n[1], heads, cwd), names)):
        if missing is not None and (best is None or len(missing) < best[0]):
            best = (len(missing), Base(name, commit, frozenset(missing & set(heads))))
    return best[1] if best else None
