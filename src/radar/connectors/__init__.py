"""Connectors to outside sources (PRs, agent sessions...) plug in here (empty in v0.1).

A connector that fails is reported as `unknown` and makes radar exit 2: an unreachable
source is never treated as "nothing to report".
"""
from typing import Protocol

from radar.model import ConnectorResult, WorktreeChanges


class Connector(Protocol):
    name: str

    def fetch(self, worktrees: list[WorktreeChanges]) -> list[dict]: ...


CONNECTORS: list[Connector] = []


def collect(connectors, worktrees) -> list[ConnectorResult]:
    out = []
    for c in connectors:
        try:
            out.append(ConnectorResult(c.name, "ok", None, list(c.fetch(worktrees))))
        except Exception as e:  # plugin boundary: any failure = source unreachable = unknown
            out.append(ConnectorResult(c.name, "unknown", str(e) or type(e).__name__, []))
    return out
