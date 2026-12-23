#!/usr/bin/env python3
"""Would radar have helped? Replays the merge commits of real repos. Read-only.

For every two-parent merge: did the two sides conflict, and how long before the merge had both
sides already committed a change to a conflicting file (the first moment radar could have warned)?
Squash and rebase merges leave no merge commit, so they are not counted.

usage: backtest.py <repo> [<repo> ...]     needs git >= 2.38, Python >= 3.9
"""
import subprocess
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from statistics import median

LIMIT = 1000  # newest merges per repo


def git(repo, *args):
    p = subprocess.run(["git", "-C", repo, *args], capture_output=True, encoding="utf-8", errors="replace")
    return p.returncode, p.stdout, p.stderr


def replay(repo, sha, a, b, when):
    code, mb, _ = git(repo, "merge-base", a, b)
    mb = mb.strip()
    if code or mb in (a, b):
        return None  # unrelated histories, or nothing parallel (--no-ff of a branch that was simply ahead)
    code, out, _ = git(repo, "merge-tree", "--write-tree", "--name-only", "-z", "--no-messages", a, b)
    if code not in (0, 1):
        return "error", [], None
    if code == 0:
        sides = [set(git(repo, "diff", "--name-only", "-z", "--no-renames", mb, s)[1].split("\0")) - {""} for s in (a, b)]
        return ("shared" if sides[0] & sides[1] else "apart"), [], None
    files, starts = [f for f in out.split("\0")[1:] if f], []
    for f in files:
        firsts = []
        for side in (a, b):
            t = git(repo, "log", "--format=%ct", f"{mb}..{side}", "--", f":(top,literal){f}")[1].split()
            if t:
                firsts.append(min(map(int, t)))
        if len(firsts) == 2:
            starts.append(max(firsts))
    return "conflict", files, (max(0, when - min(starts)) / 3600 if starts else None)


def main(repos):
    if not repos:
        print(__doc__)
        return 64
    for repo in repos:
        code, out, err = git(repo, "log", "--all", "--merges", f"-{LIMIT}", "--format=%H %ct %P")
        print(f"\n== {repo}")
        if code:
            print("  cannot read:", err.strip().splitlines()[0] if err.strip() else code)
            continue
        merges = [l.split() for l in out.splitlines()]
        merges = [(m[0], m[2], m[3], int(m[1])) for m in merges if len(m) == 4]
        with ThreadPoolExecutor(8) as pool:
            res = [r for r in pool.map(lambda m: replay(repo, *m), merges) if r]
        kinds = Counter(r[0] for r in res)
        n = len(res)
        wt = git(repo, "worktree", "list")[1].count("\n")
        print(f"  worktrees now: {wt}   commits: {git(repo, 'rev-list', '--all', '--count')[1].strip()}   merge commits: {len(merges)}")
        print(f"  parallel merges: {n}")
        if not n:
            continue
        for key, text in (("conflict", "real conflict"), ("shared", "same file, merged cleanly"), ("apart", "no shared file"), ("error", "could not replay")):
            print(f"    {kinds[key]:4}  {100 * kinds[key] / n:3.0f}%  {text}")
        lead = sorted(r[2] for r in res if r[2] is not None)
        if lead:
            print(f"  radar could have warned earlier by: median {median(lead):.1f} h, max {lead[-1]:.1f} h; "
                  f"at least 10 min in {sum(l >= 1 / 6 for l in lead)} of {len(lead)}")
        top = Counter(f for r in res for f in r[1]).most_common(8)
        if top:
            print("  files that conflicted most:")
            for f, c in top:
                print(f"    {c:4}  {f}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
