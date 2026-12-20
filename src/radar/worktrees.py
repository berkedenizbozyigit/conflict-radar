"""Parse `git worktree list --porcelain -z`."""
import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Worktree:
    path: str                   # realpath-normalised (macOS: /tmp -> /private/tmp)
    head: str | None = None
    branch: str | None = None   # short name, None when detached or bare
    bare: bool = False
    detached: bool = False
    locked: bool = False
    prunable: str | None = None  # git's reason when the worktree dir is gone

    @property
    def name(self) -> str:
        if self.branch:
            return self.branch
        return f"detached@{(self.head or '')[:7]}" if self.head else os.path.basename(self.path)


def parse_porcelain_z(text: str) -> list[Worktree]:
    records, fields = [], {}
    for item in text.split("\0") + [""]:
        if not item:  # empty field ends a record
            if fields:
                records.append(fields)
            fields = {}
            continue
        key, _, value = item.partition(" ")
        fields[key] = value

    out = []
    for f in records:
        branch = f.get("branch")
        out.append(Worktree(
            path=os.path.realpath(f["worktree"]),
            head=f.get("HEAD"),
            branch=branch.removeprefix("refs/heads/") if branch else None,
            bare="bare" in f,
            detached="detached" in f,
            locked="locked" in f,
            prunable=(f["prunable"] or "prunable") if "prunable" in f else None,
        ))
    return out
