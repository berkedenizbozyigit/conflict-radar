"""Rule packs plug in here (empty in v0.1).

A rule sees one file of one worktree pair after the built-in classification and may
return a Finding. Findings can only raise the severity (safe < risk < unknown < conflict);
a rule can never mark anything safer than git's evidence says.
"""
from dataclasses import dataclass
from typing import Protocol

from radar.model import FileChange


@dataclass(frozen=True)
class FileContext:
    path: str
    a: str                          # worktree names
    b: str
    a_change: FileChange | None
    b_change: FileChange | None
    status: str                     # built-in classification
    reason: str


@dataclass(frozen=True)
class Finding:
    status: str
    reason: str


class Rule(Protocol):
    id: str

    def evaluate(self, ctx: FileContext) -> Finding | None: ...


RULES: list[Rule] = []
