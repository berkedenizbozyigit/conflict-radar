import dataclasses
import json
import unittest

from builders import demo_merges, demo_worktrees, wt
from radar.report import render_table, to_dict
from radar.scan import assemble

STATUSES = {"conflict", "risk", "safe", "unknown"}

# Expected table for /tmp/radar-demo (approved in the plan), whitespace-normalised.
EXPECTED = """\
radar /r base main (6c5f325)

WORKTREES
main . base, clean (skipped)
agent/auth .worktrees/auth 2 files +14 -14
agent/export .worktrees/export 2 files +14 -14

FILES
conflict src/routes.ts agent/auth <> agent/export lines 40-52 overlap; merge-tree CONFLICT (contents)
risk package.json agent/auth <> agent/export lines 3 vs 16; merged cleanly

MERGE ORDER
1. agent/auth 1 conflict, 1 risk, 28 lines (tie broken by name)
2. agent/export 1 conflict, 1 risk, 28 lines -> after #1: src/routes.ts conflicts

1 conflict · 1 risk · 0 safe · 0 unknown (exit 1)"""


def demo_report():
    commit = "6c5f3254f715"
    return assemble("/r", "main", commit, [dataclasses.replace(w, merge_base=commit) for w in demo_worktrees()], demo_merges)


def norm(text):
    return "\n".join(" ".join(line.split()) for line in text.splitlines())


class Table(unittest.TestCase):
    def test_demo_table(self):
        self.assertEqual(norm(render_table(demo_report())), EXPECTED)

    def test_columns_align(self):
        lines = render_table(demo_report()).splitlines()
        files = [l for l in lines if l.startswith("  conflict") or l.startswith("  risk")]
        self.assertEqual(len({l.index("src/routes.ts" if "routes" in l else "package.json") for l in files}), 1)

    def test_exit_code(self):
        self.assertEqual(demo_report().exit_code, 1)

    def test_control_chars_are_escaped(self):
        evil = "evil\x1b[2J\x9b.txt"  # ESC clear-screen + C1 CSI in a file name
        wts = [wt("main"), wt("agent/x", {evil: [(1, 1)]})]
        r = assemble("/r", "main", "base", wts, lambda a, b: None)
        table = render_table(r)
        self.assertNotIn("\x1b", table)
        self.assertNotIn("\x9b", table)
        self.assertIn("evil\\x1b[2J\\x9b.txt", table)
        self.assertTrue(json.dumps(to_dict(r)).isascii())  # JSON escapes it too


class Json(unittest.TestCase):
    def test_schema(self):
        d = json.loads(json.dumps(to_dict(demo_report())))
        self.assertEqual(d["schema_version"], 1)
        self.assertEqual(
            set(d),
            {"schema_version", "repo", "base", "worktrees", "pairs", "files", "merge_order",
             "summary", "ignore", "rules", "connectors"},
        )
        self.assertEqual(d["base"], {"ref": "main", "commit": "6c5f3254f715"})
        self.assertEqual(d["summary"], {"conflict": 1, "risk": 1, "safe": 0, "unknown": 0})
        self.assertTrue(all(f["status"] in STATUSES for f in d["files"]))
        [pair] = d["pairs"]
        self.assertEqual((pair["a"], pair["b"], pair["merge"]), ("agent/auth", "agent/export", "conflict"))
        self.assertEqual(pair["files"][0]["overlap"], [[40, 52]])
        auth = d["worktrees"][1]
        self.assertEqual(
            set(auth),
            {"path", "name", "branch", "head", "merge_base", "dirty", "status", "error", "added", "deleted", "gone", "landed", "ignored", "files"},
        )
        self.assertEqual(
            auth["files"][0],
            {"path": "package.json", "change": "M", "source": "committed", "ranges": [[3, 3]]},
        )
        self.assertEqual([o["branch"] for o in d["merge_order"]], ["agent/auth", "agent/export"])
        self.assertEqual(d["merge_order"][1]["blocked_by"], [{"branch": "agent/auth", "paths": ["src/routes.ts"]}])
        self.assertEqual((d["rules"], d["connectors"]), ([], []))


if __name__ == "__main__":
    unittest.main()
