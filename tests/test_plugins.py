"""rules/ and connectors/ are empty today; these pin the contract they must keep."""
import unittest

from builders import CLEAN, demo_merges, demo_worktrees
from radar.report import to_dict
from radar.rules import Finding
from radar.scan import assemble


class Escalate:
    id = "lockfile-both-sides"

    def evaluate(self, ctx):
        if ctx.path == "package.json":
            return Finding("conflict", "manifest changed on both sides")
        return None


class Downgrade:
    id = "wishful"

    def evaluate(self, ctx):
        return Finding("safe", "trust me")


class Up:
    name = "ok-conn"

    def fetch(self, worktrees):
        return [{"kind": "pr", "count": len(worktrees)}]


class Down:
    name = "boom"

    def fetch(self, worktrees):
        raise ConnectionError("down")


def files(report):
    return {f.path: f for f in report.files}


class Rules(unittest.TestCase):
    def test_empty_registry_changes_nothing(self):
        from radar.rules import RULES

        self.assertEqual(RULES, [])
        r = assemble("/r", "main", "c", demo_worktrees(), demo_merges)
        self.assertEqual(files(r)["package.json"].status, "risk")

    def test_rule_can_escalate(self):
        r = assemble("/r", "main", "c", demo_worktrees(), demo_merges, rules=[Escalate()])
        f = files(r)["package.json"]
        self.assertEqual(f.status, "conflict")
        self.assertIn("lockfile-both-sides", f.reason)
        self.assertEqual(to_dict(r)["rules"], ["lockfile-both-sides"])

    def test_rule_cannot_downgrade(self):
        r = assemble("/r", "main", "c", demo_worktrees(), demo_merges, rules=[Downgrade()])
        self.assertEqual(files(r)["src/routes.ts"].status, "conflict")
        self.assertEqual(files(r)["package.json"].status, "risk")


class Connectors(unittest.TestCase):
    def test_empty_registry(self):
        from radar.connectors import CONNECTORS

        self.assertEqual(CONNECTORS, [])

    def test_signals_and_unreachable_is_unknown(self):
        r = assemble("/r", "main", "c", demo_worktrees(), lambda a, b: CLEAN, connectors=[Up(), Down()])
        self.assertEqual(
            to_dict(r)["connectors"],
            [
                {"name": "ok-conn", "status": "ok", "error": None, "signals": [{"kind": "pr", "count": 3}]},
                {"name": "boom", "status": "unknown", "error": "down", "signals": []},
            ],
        )
        self.assertEqual(r.exit_code, 2)  # only risks, but a source was unreachable


if __name__ == "__main__":
    unittest.main()
