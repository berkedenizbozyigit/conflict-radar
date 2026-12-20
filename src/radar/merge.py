"""Trial merges with `git merge-tree --write-tree` (no ref, index or working-tree writes)."""
from radar import git
from radar.model import MergeResult


def parse_merge_tree(code: int, out: str, err: str = "") -> MergeResult:
    """Parse `--write-tree --name-only -z` output: <tree>\\0<path>\\0...\\0\\0<messages>."""
    if code not in (0, 1):
        return MergeResult("unknown", {}, git.GitResult(code, out, err).err_line)
    fields = out.split("\0")
    paths, i = [], 1
    while i < len(fields) and fields[i]:
        paths.append(fields[i])
        i += 1
    if code == 0:
        return MergeResult("clean", {})
    if not paths:
        return MergeResult("unknown", {}, "merge-tree reported a conflict but listed no paths")

    reasons = {p: "CONFLICT" for p in paths}
    i += 1  # messages: <n>\0<path>*n\0<type>\0<text>\0 ...
    try:
        while i < len(fields) and fields[i]:
            n = int(fields[i])
            msg_paths, kind = fields[i + 1:i + 1 + n], fields[i + 1 + n]
            if kind.startswith("CONFLICT"):
                for p in msg_paths:
                    if reasons.get(p) == "CONFLICT":
                        reasons[p] = kind
            i += n + 3
    except (ValueError, IndexError):
        pass  # messages are informational; the conflicted path list above is authoritative
    return MergeResult("conflict", reasons)


def trial_merge(repo: str, a_rev: str, b_rev: str) -> MergeResult:
    r = git.run(["merge-tree", "--write-tree", "--name-only", "-z", a_rev, b_rev], repo)
    return parse_merge_tree(r.code, r.out, r.err)
