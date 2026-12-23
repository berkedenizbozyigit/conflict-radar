"""Plain data shared by every stage. No git, no I/O."""
from dataclasses import dataclass, field

Range = tuple[int, int]  # closed [start, end] in merge-base line numbers; (a, a) = insert after line a

SEVERITY = {"safe": 0, "risk": 1, "unknown": 2, "conflict": 3}


def worst(statuses) -> str:
    return max(statuses, key=SEVERITY.__getitem__, default="safe")


@dataclass(frozen=True)
class FileChange:
    path: str
    change: str                     # git name-status letter: A, M, D, T ...
    source: str                     # committed | staged | unstaged | untracked
    ranges: list[Range] | None      # None = no line info (binary, unparseable header)
    added: int = 0
    deleted: int = 0
    error: str | None = None        # set when the file itself could not be read
    renamed_to: str | None = None   # change "R": `path` is the old name, ranges in its coordinates


@dataclass
class WorktreeChanges:
    name: str
    path: str
    branch: str | None
    head: str | None
    status: str = "ok"              # ok | unknown
    error: str | None = None
    merge_base: str | None = None
    dirty: bool = False
    rev: str | None = None          # commit fed to merge-tree (HEAD, or a `stash create` commit)
    files: dict[str, FileChange] = field(default_factory=dict)
    gone: bool = False              # folder deleted: only its commits are left to compare
    landed: float | None = None     # share of its added lines the base already has; None = too few to tell
    patch: str = field(default="", repr=False)
    ignored: int = 0                # changed paths left out by .radarignore

    @property
    def finished(self) -> bool:
        """All of its work is in the base already, just not through its own commits."""
        return self.landed == 1.0

    @property
    def added(self) -> int:
        return sum(f.added for f in self.files.values())

    @property
    def deleted(self) -> int:
        return sum(f.deleted for f in self.files.values())

    @property
    def diff_lines(self) -> int:
        return self.added + self.deleted


@dataclass(frozen=True)
class MergeResult:
    status: str                     # clean | conflict | unknown
    conflicts: dict[str, str]       # path -> conflict type, e.g. "CONFLICT (contents)"
    error: str | None = None


@dataclass(frozen=True)
class PairFile:
    path: str
    status: str
    overlap: list[Range]
    reason: str
    renamed_to: str | None = None


@dataclass(frozen=True)
class PairResult:
    a: str
    b: str
    merge: str
    ranges_approx: bool
    files: list[PairFile]


@dataclass(frozen=True)
class FileResult:
    path: str
    status: str
    worktrees: list[str]
    reason: str
    renamed_to: str | None = None


@dataclass(frozen=True)
class OrderEntry:
    rank: int
    name: str
    conflicts: int
    risks: int
    unknowns: int
    diff_lines: int
    unknown_worktree: bool
    blocked_by: list[tuple[str, list[str]]]
    base_conflicts: tuple[str, ...] = ()  # conflicts with the base branch as it is now


@dataclass(frozen=True)
class ConnectorResult:
    name: str
    status: str                     # ok | unknown
    error: str | None
    signals: list[dict]


@dataclass(frozen=True)
class Report:
    repo: str
    base_ref: str
    base_commit: str
    worktrees: list[WorktreeChanges]
    pairs: list[PairResult]
    files: list[FileResult]
    order: list[OrderEntry]
    rules: list[str]
    connectors: list[ConnectorResult]
    ignore: tuple[str, ...] = ()    # patterns in effect, defaults first

    def count(self, status: str) -> int:
        return sum(f.status == status for f in self.files)

    @property
    def exit_code(self) -> int:
        if self.count("conflict"):
            return 1
        if (self.count("unknown")
                or any(w.status != "ok" for w in self.worktrees)
                or any(c.status != "ok" for c in self.connectors)):
            return 2
        return 0
