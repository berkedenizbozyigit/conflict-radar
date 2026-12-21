import os
import tempfile
import unittest

from builders import CLEAN, conflict, demo_merges, demo_worktrees, wt
from radar.ignore import DEFAULTS, Ignore, IgnoreError, load
from radar.model import FileChange, MergeResult
from radar.report import render_table, to_dict
from radar.scan import assemble


class Matching(unittest.TestCase):
    def check(self, lines, yes, no):
        ig = Ignore(lines)
        for p in yes:
            self.assertTrue(ig(p), f"{lines} should ignore {p}")
        for p in no:
            self.assertFalse(ig(p), f"{lines} should keep {p}")

    def test_defaults(self):
        self.check(DEFAULTS,
                   [".claude-flow/secaudit-mod/status.json", ".swarm/x", "pkg/.swarm/state.db"],
                   [".claude-flow", ".claude/settings.json", "src/swarm.ts", "a.claude-flow/x"])

    def test_folder_only_vs_any(self):
        self.check(["build/"], ["build/a.js", "web/build/a.js"], ["build", "builder/a.js"])
        self.check(["build"], ["build", "build/a.js", "web/build"], ["builder"])

    def test_slash_anchors_to_root(self):
        self.check(["docs/*.md"], ["docs/a.md"], ["docs/sub/a.md", "x/docs/a.md", "docs/a.mdx"])
        self.check(["/notes.txt"], ["notes.txt"], ["sub/notes.txt"])

    def test_globs(self):
        self.check(["*.log"], ["a.log", "x/y/b.log"], ["a.log.txt"])
        self.check(["docs/**/*.png"], ["docs/a.png", "docs/x/y/a.png"], ["a.png", "docs/a.jpg"])
        self.check(["a?.txt"], ["ab.txt"], ["a/.txt", "abc.txt"])
        self.check(["[x].md"], ["[x].md"], ["x.md"])  # brackets are literal

    def test_comments_blanks_and_last_match_wins(self):
        self.check(["# comment", "", "*.log", "!keep.log"], ["a.log"], ["keep.log", "# comment"])
        self.check([*DEFAULTS, "!.swarm/"], [".claude-flow/x"], [".swarm/x"])
        self.check(["!a.log", "*.log"], ["a.log"], [])

    def test_lines_skip_comments(self):
        self.assertEqual(Ignore(["# c", "", " x/ ", "!"]).lines, ["x/"])


class Loading(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        self.root = self._td.name
        self.file = os.path.join(self.root, ".radarignore")

    def test_missing_file_means_defaults(self):
        self.assertEqual(load(self.root).lines, list(DEFAULTS))

    def test_file_adds_after_defaults(self):
        with open(self.file, "w") as fh:
            fh.write("# local\n.claude/\n!.swarm/\n")
        self.assertEqual(load(self.root).lines, [*DEFAULTS, ".claude/", "!.swarm/"])

    def test_not_utf8_is_an_error(self):
        with open(self.file, "wb") as fh:
            fh.write(b"\xff\xfe")
        with self.assertRaises(IgnoreError):
            load(self.root)

    def test_too_big_is_an_error(self):
        with open(self.file, "w") as fh:
            fh.write("x\n" * 40000)
        with self.assertRaises(IgnoreError):
            load(self.root)

    def test_folder_named_radarignore_is_an_error(self):
        os.mkdir(self.file)
        with self.assertRaises(IgnoreError):
            load(self.root)


class Assemble(unittest.TestCase):
    """The bug from the first usage session: a tool's untracked file flipped the merge order."""

    def worktrees(self):
        ws = demo_worktrees()
        tool = FileChange(".claude-flow/secaudit-mod/status.json", "A", "untracked", [(0, 0)], added=40)
        ws[1].files[tool.path] = tool  # agent/auth gets the tool file
        return ws

    def test_without_ignore_the_tool_file_changes_the_order(self):
        r = assemble("/r", "main", "c0", self.worktrees(), demo_merges)
        self.assertEqual(r.order[0].name, "agent/export")
        self.assertIn(".claude-flow/secaudit-mod/status.json", [f.path for f in r.files])

    def test_defaults_hide_it_and_restore_the_order(self):
        r = assemble("/r", "main", "c0", self.worktrees(), demo_merges, ignore=Ignore(DEFAULTS))
        self.assertEqual([o.name for o in r.order], ["agent/auth", "agent/export"])
        self.assertNotIn(".claude-flow/secaudit-mod/status.json", [f.path for f in r.files])
        auth = next(w for w in r.worktrees if w.name == "agent/auth")
        self.assertEqual((auth.ignored, auth.added), (1, 14))
        d = to_dict(r)
        self.assertEqual(d["ignore"], list(DEFAULTS))
        self.assertEqual([w["ignored"] for w in d["worktrees"]], [0, 1, 0])
        self.assertIn("2 files  +14 -14  (1 ignored)", render_table(r))

    def test_conflict_only_in_ignored_path_is_clean(self):
        a, b = wt("a", {".swarm/db": [(1, 1)]}), wt("b", {".swarm/db": [(1, 1)]})
        r = assemble("/r", "main", "c0", [a, b], lambda x, y: conflict(".swarm/db"), ignore=Ignore(DEFAULTS))
        self.assertEqual((r.files, r.pairs, r.exit_code), ([], [], 0))

    def test_real_conflict_survives_next_to_an_ignored_one(self):
        a = wt("a", {".swarm/db": [(1, 1)], "src/x.ts": [(1, 3)]})
        b = wt("b", {".swarm/db": [(1, 1)], "src/x.ts": [(2, 2)]})
        r = assemble("/r", "main", "c0", [a, b], lambda x, y: conflict(".swarm/db", "src/x.ts"),
                     ignore=Ignore(DEFAULTS))
        self.assertEqual([(f.path, f.status) for f in r.files], [("src/x.ts", "conflict")])
        self.assertEqual(r.pairs[0].merge, "conflict")

    def test_rename_out_of_an_ignored_folder_stays_visible(self):
        moved = FileChange(".swarm/plan.md", "R", "committed", [(1, 2)], 2, 2, renamed_to="docs/plan.md")
        a, b = wt("a"), wt("b", {"docs/other.md": [(1, 1)]})
        a.files[moved.path] = moved
        r = assemble("/r", "main", "c0", [a, b], lambda x, y: CLEAN, ignore=Ignore(DEFAULTS))
        self.assertEqual([(f.path, f.renamed_to) for f in r.files if f.renamed_to], [(".swarm/plan.md", "docs/plan.md")])

    def test_conflict_reported_under_new_name_of_kept_rename(self):
        moved = FileChange(".swarm/plan.md", "R", "committed", [(1, 2)], 2, 2, renamed_to="docs/plan.md")
        a, b = wt("a"), wt("b", {".swarm/plan.md": [(1, 1)]})
        a.files[moved.path] = moved
        merge = MergeResult("conflict", {"docs/plan.md": "CONFLICT (rename/modify)"})
        r = assemble("/r", "main", "c0", [a, b], lambda x, y: merge, ignore=Ignore(DEFAULTS))
        self.assertEqual(r.pairs[0].merge, "conflict")
        self.assertEqual(r.exit_code, 1)

    def test_worktree_with_only_ignored_changes_drops_out(self):
        a, b = wt("a", {".swarm/db": [(1, 1)]}), wt("b", {"f": [(1, 1)]})
        r = assemble("/r", "main", "c0", [a, b], lambda x, y: CLEAN, ignore=Ignore(DEFAULTS))
        self.assertEqual([o.name for o in r.order], ["b"])
        self.assertIn("clean (skipped)  (1 ignored)", render_table(r))


if __name__ == "__main__":
    unittest.main()
