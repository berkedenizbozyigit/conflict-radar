"""Work that reached the base through other commits, and migrations that share a number."""
import os
import unittest

from gitfixture import add_worktree, commit_all, edit_line, git, lines, make_repo, run_cli, write
from radar.migrations import parse
from test_integration import Base

FEATURE = "".join(f"const feature{i} = compute(value{i});\n" for i in range(8))


class Landed(Base):
    def setUp(self):
        super().setUp()
        self.repo = make_repo(self.tmp, {"a.ts": lines(20, "original line"), "old.ts": lines(9, "legacy code")})
        self.w = add_worktree(self.repo, "agent/x")
        self.other = add_worktree(self.repo, "agent/y")
        edit_line(self.other, "a.ts", 1, "y works at the top")
        write(self.w, "a.ts", FEATURE + lines(20, "original line"))
        write(self.w, "new.ts", FEATURE)   # untracked, never committed here

    def land(self, extra=""):
        """The same work reaches main as someone else's commit, and main moves on."""
        write(self.repo, "a.ts", "// header added later\n" + FEATURE + extra + lines(20, "original line"))
        write(self.repo, "new.ts", "// moved on\n" + FEATURE)
        commit_all(self.repo, "squash")

    def wt(self, d, name="agent/x"):
        return next(w for w in d["worktrees"] if w["name"] == name)

    def test_finished_work_is_skipped(self):
        self.assertEqual(self.wt(self.scan_json(self.repo)[1])["landed"], 0.0)
        self.land()
        d = self.scan_json(self.repo)[1]
        self.assertEqual(self.wt(d)["landed"], 1.0)
        self.assertNotIn("agent/x", [n for f in d["files"] for n in f["worktrees"]])
        self.assertEqual([o["branch"] for o in d["merge_order"]], ["agent/y"])
        self.assertIn("already in main (skipped) (dirty)", " ".join(run_cli("--repo", self.repo)[1].split()))
        self.assertIn("agent/x", [o["branch"] for o in self.scan_json(self.repo, "--no-ignore")[1]["merge_order"]])

    def test_landed_then_changed_again_still_counts(self):
        """framefoundry: dev kept editing merged work, so its current text alone said 83%."""
        self.land()
        write(self.repo, "a.ts", FEATURE.replace("compute(", "computeFaster(") + lines(20, "original line"))
        os.unlink(os.path.join(self.repo, "new.ts"))
        commit_all(self.repo, "rewritten")
        self.assertEqual(self.wt(self.scan_json(self.repo)[1])["landed"], 1.0)
        write(self.w, "new.ts", FEATURE + "const unfinished = true;\n")
        self.assertLess(self.wt(self.scan_json(self.repo)[1])["landed"], 1)

    def test_one_new_line_keeps_it_in(self):
        self.land()
        write(self.w, "new.ts", FEATURE + "const unfinished = true;\n")
        d = self.scan_json(self.repo)[1]
        self.assertTrue(0.8 < self.wt(d)["landed"] < 1)
        self.assertIn("agent/x", [o["branch"] for o in d["merge_order"]])
        self.assertIn("% already in main)", run_cli("--repo", self.repo)[1])

    def test_open_deletion_keeps_it_in(self):
        self.land()
        os.unlink(os.path.join(self.w, "old.ts"))
        self.assertLess(self.wt(self.scan_json(self.repo)[1])["landed"], 1)
        os.unlink(os.path.join(self.repo, "old.ts"))
        commit_all(self.repo, "deleted there too")
        self.assertEqual(self.wt(self.scan_json(self.repo)[1])["landed"], 1.0)

    def test_open_removal_of_lines_keeps_it_in(self):
        self.land()
        write(self.w, "old.ts", lines(5, "legacy code"))
        self.assertLess(self.wt(self.scan_json(self.repo)[1])["landed"], 1)

    def test_binary_and_unreadable_never_count_as_landed(self):
        self.land()
        write(self.w, "x.bin", b"\0\1\2" * 40)
        self.assertLess(self.wt(self.scan_json(self.repo)[1])["landed"], 1)

    def test_a_few_common_lines_prove_nothing(self):
        edit_line(self.other, "a.ts", 1, "original line 7")  # one line main has elsewhere
        self.assertIsNone(self.wt(self.scan_json(self.repo)[1], "agent/y")["landed"])


class Migrations(Base):
    def setUp(self):
        super().setUp()
        self.repo = make_repo(self.tmp, {"db/migrations/0020_init.sql": "x\n", "README.md": "x\n"})
        self.a, self.b = add_worktree(self.repo, "agent/a"), add_worktree(self.repo, "agent/b")

    def files(self):
        code, d = self.scan_json(self.repo)
        return code, {f["path"]: (f["status"], f["worktrees"]) for f in d["files"]}

    def test_same_number_in_two_worktrees(self):
        write(self.a, "db/migrations/0021_password_signups.sql", "a\n")
        write(self.b, "db/migrations/0021_tenants.sql", "b\n")
        code, files = self.files()
        self.assertEqual(code, 1)
        self.assertEqual(files["db/migrations/0021_password_signups.sql"], ("conflict", ["agent/a", "agent/b"]))
        self.assertIn("migration number 0021 is also used in agent/b", run_cli("--repo", self.repo)[1])

    def test_number_already_taken_in_the_base(self):
        """framefoundry auth-otp: radar called this file safe."""
        write(self.a, "db/migrations/0021_password_signups.sql", "a\n")
        write(self.repo, "db/migrations/0021_tenants.sql", "b\n")
        commit_all(self.repo, "0021")
        self.assertEqual(self.files()[1]["db/migrations/0021_password_signups.sql"], ("conflict", ["agent/a", "main"]))

    def test_finder_copy(self):
        write(self.repo, "db/migrations/0020_init 2.sql", "x\n")  # untracked in main itself
        self.assertEqual(self.files()[1]["db/migrations/0020_init 2.sql"][0], "conflict")

    def test_no_false_alarm(self):
        write(self.a, "db/migrations/0021_x.up.sql", "a\n")
        write(self.a, "db/migrations/0021_x.down.sql", "a\n")
        write(self.a, "docs/0021_notes.md", "a\n")
        write(self.b, "other/migrations/0021_y.sql", "b\n")
        write(self.b, "docs/0021_other.md", "b\n")
        write(self.b, "db/migrations/0020_init.sql", "edited\n")
        code, files = self.files()
        self.assertEqual((code, {s for s, _ in files.values()}), (0, {"safe"}))

    def test_same_file_is_git_business(self):
        for w, text in ((self.a, "a\n"), (self.b, "b\n")):
            write(w, "db/migrations/0021_same.sql", text)
            commit_all(w, "m")
        d = self.scan_json(self.repo)[1]
        self.assertIn("merge-tree", d["files"][0]["reason"])

    def test_parse(self):
        self.assertEqual(parse("supabase/migrations/20261201120000_a.sql"), (("supabase/migrations/", "20261201120000"), "_a"))
        self.assertEqual(parse("app/migrations/0002_auto.py"), (("app/migrations/", "0002"), "_auto"))
        for p in ("migrations/readme.md", "src/0021_x.sql", "migrations/01_x.sql"):
            self.assertIsNone(parse(p), p)


del Base  # imported for its setUp only; do not run it again here
if __name__ == "__main__":
    unittest.main()
