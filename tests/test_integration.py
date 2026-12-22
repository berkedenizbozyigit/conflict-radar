"""End-to-end against real git repos built in a private tempdir (never /tmp/radar-demo)."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from gitfixture import (
    ENV, HAS_MERGE_TREE, add_worktree, commit_all, edit_line, git, lines, make_demo, make_repo, norm_lines,
    run_cli, write,
)


@unittest.skipUnless(HAS_MERGE_TREE, "needs git >= 2.38")
class Base(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        self.tmp = self._td.name
        env = mock.patch.dict(os.environ, ENV, clear=True)
        env.start()
        self.addCleanup(env.stop)

    def scan_json(self, repo, *extra):
        code, out, err = run_cli("--repo", repo, "--json", *extra)
        return code, json.loads(out)


class Demo(Base):
    def setUp(self):
        super().setUp()
        self.demo = make_demo(self.tmp)

    def test_table_matches_plan(self):
        code, out, _ = run_cli("--repo", self.demo)
        self.assertEqual(code, 1)
        lines = norm_lines(out)
        for expected in [
            "main . base, clean (skipped)",
            "agent/auth .worktrees/auth 2 files +14 -14",
            "agent/export .worktrees/export 2 files +14 -14",
            "conflict src/routes.ts agent/auth <> agent/export lines 40-52 overlap; merge-tree CONFLICT (contents)",
            "risk package.json agent/auth <> agent/export lines 3 vs 16; merged cleanly",
            "1. agent/auth 1 conflict, 1 risk, 28 lines (tie broken by name)",
            "2. agent/export 1 conflict, 1 risk, 28 lines -> after #1: src/routes.ts conflicts",
            "1 conflict · 1 risk · 0 safe · 0 unknown (exit 1)",
        ]:
            self.assertIn(expected, lines)

    def test_json(self):
        code, d = self.scan_json(self.demo)
        self.assertEqual(code, 1)
        self.assertEqual(d["repo"], os.path.realpath(self.demo))  # /var -> /private/var on macOS
        self.assertEqual(d["base"]["commit"], git(self.demo, "rev-parse", "main").strip())
        self.assertEqual({f["path"]: f["status"] for f in d["files"]},
                         {"src/routes.ts": "conflict", "package.json": "risk"})
        self.assertEqual(d["summary"], {"conflict": 1, "risk": 1, "safe": 0, "unknown": 0})
        self.assertEqual([o["branch"] for o in d["merge_order"]], ["agent/auth", "agent/export"])
        auth = next(w for w in d["worktrees"] if w["name"] == "agent/auth")
        self.assertEqual({f["path"]: f["ranges"] for f in auth["files"]},
                         {"package.json": [[3, 3]], "src/routes.ts": [[40, 52]]})
        self.assertFalse(auth["dirty"])

    def test_python_dash_m(self):
        p = subprocess.run([sys.executable, "-m", "radar", "--repo", self.demo, "--json"],
                           capture_output=True, text=True, env=ENV)
        self.assertEqual(p.returncode, 1, p.stderr)
        self.assertEqual(json.loads(p.stdout)["schema_version"], 1)

    def test_single_side_file_is_safe(self):
        auth = os.path.join(self.demo, ".worktrees", "auth")
        write(auth, "src/auth.ts", "export const login = () => true;\n")
        commit_all(auth, "auth: add login")
        _, d = self.scan_json(self.demo)
        f = next(f for f in d["files"] if f["path"] == "src/auth.ts")
        self.assertEqual(f["status"], "safe")
        self.assertEqual(d["summary"]["safe"], 1)

    def dirty_both(self):
        auth = os.path.join(self.demo, ".worktrees", "auth")
        export = os.path.join(self.demo, ".worktrees", "export")
        write(auth, "README.md", "# radar-demo (auth)\n")
        git(auth, "add", "README.md")                                   # staged
        write(auth, "src/utils.ts", "export const slug = 1;\n")         # unstaged
        write(auth, "notes.md", "auth notes\n")                         # untracked
        write(export, "README.md", "# radar-demo (export)\n")           # unstaged, same line
        write(export, "notes.md", "export notes\n")                     # untracked, same path
        return auth, export

    def test_uncommitted_changes_are_seen(self):
        self.dirty_both()
        code, d = self.scan_json(self.demo)
        auth = next(w for w in d["worktrees"] if w["name"] == "agent/auth")
        self.assertTrue(auth["dirty"])
        self.assertEqual({f["path"]: f["source"] for f in auth["files"]}, {
            "README.md": "staged", "src/utils.ts": "unstaged", "notes.md": "untracked",
            "src/routes.ts": "committed", "package.json": "committed",
        })
        files = {f["path"]: f["status"] for f in d["files"]}
        self.assertEqual(files["README.md"], "conflict")   # uncommitted overlap, via stash create
        self.assertEqual(files["notes.md"], "risk")        # untracked on both sides
        self.assertEqual(files["src/utils.ts"], "safe")
        self.assertEqual(code, 1)

    def test_read_only(self):
        auth, export = self.dirty_both()

        def snapshot():
            return [git(p, "status", "--porcelain=v1", "-z", "--untracked-files=all") for p in (self.demo, auth, export)] + [
                git(self.demo, "for-each-ref"),
                git(self.demo, "stash", "list"),
                git(self.demo, "worktree", "list", "--porcelain"),
            ]

        before = snapshot()
        run_cli("--repo", self.demo, "--json")
        self.assertEqual(snapshot(), before)

    def test_deleted_folder_compares_its_commits(self):
        write(os.path.join(self.demo, ".worktrees", "export"), "src/utils.ts", "lost with the folder\n")
        before = self.scan_json(self.demo)[1]
        shutil.rmtree(os.path.join(self.demo, ".worktrees", "export"))
        code, d = self.scan_json(self.demo)
        self.assertEqual(code, 1)
        self.assertEqual({f["path"]: f["status"] for f in d["files"]}, {"src/routes.ts": "conflict", "package.json": "risk"})
        strip = lambda r: [p for f in r["pairs"] for p in f["files"]]
        self.assertEqual(strip(d), strip(before))  # same ranges and reasons as with the folder
        self.assertTrue(next(w for w in d["worktrees"] if w["name"] == "agent/export")["gone"])
        self.assertIn("folder deleted, commits only", run_cli("--repo", self.demo)[1])

    def test_missing_locked_worktree_is_unknown(self):
        git(self.demo, "worktree", "lock", os.path.join(self.demo, ".worktrees", "export"))  # e.g. an unmounted drive
        shutil.rmtree(os.path.join(self.demo, ".worktrees", "export"))
        code, d = self.scan_json(self.demo)
        self.assertEqual(code, 2)
        export = next(w for w in d["worktrees"] if w["name"] == "agent/export")
        self.assertEqual(export["status"], "unknown")
        self.assertTrue(export["error"])
        self.assertTrue(d["files"])
        self.assertTrue(all(f["status"] == "unknown" for f in d["files"]))  # never safe
        self.assertEqual(d["summary"]["safe"], 0)

    def test_missing_base(self):
        code, out, err = run_cli("--repo", self.demo, "--base", "nope")
        self.assertEqual((code, out), (64, ""))
        self.assertIn("nope", err)

    def test_run_from_inside_a_worktree(self):
        code, d = self.scan_json(os.path.join(self.demo, ".worktrees", "export"))
        self.assertEqual(code, 1)
        self.assertEqual(d["repo"], os.path.realpath(self.demo))


class Errors(Base):
    def test_not_a_repo(self):
        code, _, err = run_cli("--repo", self.tmp)
        self.assertEqual(code, 64)
        self.assertIn("not a git repository", err)

    def test_usage_error_is_64(self):
        code, _, _ = run_cli("--bogus")
        self.assertEqual(code, 64)


class FinishedWork(Base):
    """framefoundry, 2026-12-22: 61 worktrees, 57 already merged into dev, main far behind."""

    def setUp(self):
        super().setUp()
        self.repo = make_repo(self.tmp, {"f.txt": lines(20)})
        git(self.repo, "checkout", "-q", "-b", "dev")
        self.done = [add_worktree(self.repo, f"done/{i}") for i in range(4)]
        for i, w in enumerate(self.done):
            git(w, "merge", "-q", "--ff-only", "dev")
            edit_line(w, "f.txt", i + 1, f"done {i}")
            commit_all(w, f"done {i}")
            git(self.repo, "merge", "-q", f"done/{i}")
        git(self.repo, "worktree", "add", "-q", "-b", "open/a", ".worktrees/a", "dev")
        self.open = os.path.join(self.repo, ".worktrees", "a")
        edit_line(self.open, "f.txt", 10, "open")
        commit_all(self.open, "open")

    def test_base_is_the_branch_work_is_merged_into(self):
        code, d = self.scan_json(self.repo)
        self.assertEqual((d["base"]["ref"], code), ("dev", 0))
        self.assertEqual([(f["path"], f["status"]) for f in d["files"]], [("f.txt", "safe")])
        self.assertEqual([o["branch"] for o in d["merge_order"]], ["open/a"])

    def test_conflict_with_the_base_is_not_blamed_on_others(self):
        """framefoundry: a 13-line worktree on top of dev was charged with 30 conflicts dev had with an old one."""
        git(self.repo, "worktree", "add", "-q", "-b", "open/old", ".worktrees/old", "main")
        old = os.path.join(self.repo, ".worktrees", "old")
        edit_line(old, "f.txt", 2, "old")
        commit_all(old, "old")
        write(self.open, "g.txt", "x\n")
        git(self.open, "checkout", "-q", "dev", "--", "f.txt")  # open/a now only adds g.txt
        commit_all(self.open, "g")
        code, d = self.scan_json(self.repo)
        self.assertEqual(code, 1)
        self.assertEqual({f["path"]: (f["status"], f["worktrees"]) for f in d["files"]},
                         {"f.txt": ("conflict", ["dev", "open/old"]), "g.txt": ("safe", ["open/a"])})
        self.assertEqual([(o["branch"], o["conflicts"], o["base_conflicts"], o["blocked_by"]) for o in d["merge_order"]],
                         [("open/a", 0, [], []), ("open/old", 1, ["f.txt"], [])])
        self.assertIn("now, with dev: f.txt conflicts", run_cli("--repo", self.repo)[1])
        write(self.repo, "note.txt", "dirty dev\n")  # must not change who conflicts, nor put dev in the order
        d2 = self.scan_json(self.repo)[1]
        self.assertEqual([o["branch"] for o in d2["merge_order"]], ["open/a", "open/old"])
        self.assertEqual(d2["summary"], {"conflict": 1, "risk": 0, "safe": 2, "unknown": 0})

    def test_config_and_flag_win(self):
        git(self.repo, "config", "radar.base", "main")
        self.assertEqual(self.scan_json(self.repo)[1]["base"]["ref"], "main")
        self.assertEqual(self.scan_json(self.repo, "--base", "dev")[1]["base"]["ref"], "dev")

    def test_finished_worktree_with_new_edits_counts_again(self):
        edit_line(self.done[3], "f.txt", 10, "not finished after all")
        code, d = self.scan_json(self.repo)
        self.assertEqual((code, d["files"][0]["status"]), (1, "conflict"))

    def test_deleted_finished_folders_are_quiet(self):
        for w in self.done:
            shutil.rmtree(w)
        self.assertEqual(self.scan_json(self.repo)[1]["summary"], {"conflict": 0, "risk": 0, "safe": 1, "unknown": 0})


class GoldenScenarios(Base):
    """Scenarios #4-#8 of the 10 golden scenarios (#1-#3, #9, #10 are covered above)."""

    @staticmethod
    def files_of(d):
        return {f["path"]: f for f in d["files"]}

    def test_4_delete_vs_edit_is_conflict(self):
        repo = make_repo(self.tmp, {"src/del.ts": lines(5)})
        a = add_worktree(repo, "agent/a")
        git(a, "rm", "-q", "src/del.ts")
        commit_all(a, "delete")
        b = add_worktree(repo, "agent/b")
        edit_line(b, "src/del.ts", 3, "edited by b")
        commit_all(b, "edit")
        code, d = self.scan_json(repo)
        f = self.files_of(d)["src/del.ts"]
        self.assertEqual(f["status"], "conflict")
        self.assertIn("CONFLICT", f["reason"])
        self.assertEqual(code, 1)

    def test_5_same_new_file_committed_on_both_sides(self):
        repo = make_repo(self.tmp, {"a.txt": "a\n"})
        for branch, version in (("agent/a", "A version\n"), ("agent/b", "B version\n")):
            w = add_worktree(repo, branch)
            write(w, "same.ts", "export const x = 1;\n")   # byte-identical on both sides
            write(w, "diff.ts", version)                    # same name, different content
            commit_all(w, branch)
        code, d = self.scan_json(repo)
        files = self.files_of(d)
        self.assertEqual(files["diff.ts"]["status"], "conflict")
        self.assertEqual(files["same.ts"]["status"], "risk")
        self.assertEqual(files["same.ts"]["reason"], "added on both sides; merged cleanly")
        self.assertEqual(code, 1)

    def rename_vs_edit(self, a_also_edits: bool):
        repo = make_repo(self.tmp, {"src/old.ts": lines(20)})
        a = add_worktree(repo, "agent/a")
        git(a, "mv", "src/old.ts", "src/new.ts")
        if a_also_edits:
            edit_line(a, "src/new.ts", 10, "edited by a")
        commit_all(a, "rename")
        b = add_worktree(repo, "agent/b")
        edit_line(b, "src/old.ts", 10, "edited by b")
        commit_all(b, "edit")
        return repo

    def assert_rename_reported(self, repo, d, status):
        self.assertEqual(len(d["files"]), 1, d["files"])       # no stray entry for the new path
        [f] = d["files"]
        self.assertEqual((f["path"], f.get("renamed_to"), f["status"]), ("src/old.ts", "src/new.ts", status))
        [pair] = d["pairs"]
        self.assertTrue(pair["ranges_approx"])
        self.assertEqual(d["summary"]["safe"], 0)
        _, out, _ = run_cli("--repo", repo)
        self.assertTrue(any(l.startswith(f"{status} src/old.ts → src/new.ts ") for l in norm_lines(out)), out)

    def test_6_rename_vs_edit_clean_merge_is_risk(self):
        repo = self.rename_vs_edit(a_also_edits=False)
        code, d = self.scan_json(repo)
        self.assert_rename_reported(repo, d, "risk")
        self.assertEqual(code, 0)

    def test_6_rename_vs_edit_conflicting_is_conflict(self):
        repo = self.rename_vs_edit(a_also_edits=True)
        code, d = self.scan_json(repo)
        self.assert_rename_reported(repo, d, "conflict")
        self.assertEqual(code, 1)

    def test_7_worktrees_with_only_uncommitted_changes(self):
        repo = make_repo(self.tmp, {"a.txt": lines(5)})
        a = add_worktree(repo, "agent/a")
        edit_line(a, "a.txt", 2, "a edit")                 # unstaged, no commits
        b = add_worktree(repo, "agent/b")
        edit_line(b, "a.txt", 2, "b edit")
        git(b, "add", "a.txt")                             # staged, no commits
        write(b, "draft.md", "draft\n")                    # untracked
        code, d = self.scan_json(repo)
        wts = {w["name"]: w for w in d["worktrees"]}
        main_head = wts["main"]["head"]
        self.assertEqual((wts["agent/a"]["head"], wts["agent/b"]["head"]), (main_head, main_head))
        self.assertTrue(wts["agent/a"]["dirty"] and wts["agent/b"]["dirty"])
        files = self.files_of(d)
        self.assertEqual(files["a.txt"]["status"], "conflict")
        self.assertEqual(files["draft.md"]["status"], "safe")
        self.assertEqual(code, 1)

    def test_8_three_agent_chain(self):
        repo = make_repo(self.tmp, {"f1.ts": lines(5), "f2.ts": lines(5)})
        edits = {"agent/a": ["f1.ts"], "agent/b": ["f1.ts", "f2.ts"], "agent/c": ["f2.ts"]}
        for branch, paths in edits.items():
            w = add_worktree(repo, branch)
            for rel in paths:
                edit_line(w, rel, 3, f"edited by {branch}")
            commit_all(w, branch)
        code, d = self.scan_json(repo)
        pairs = {tuple(sorted((p["a"], p["b"]))): p for p in d["pairs"]}
        self.assertEqual(set(pairs), {("agent/a", "agent/b"), ("agent/a", "agent/c"), ("agent/b", "agent/c")})
        self.assertEqual(pairs[("agent/a", "agent/b")]["merge"], "conflict")
        self.assertEqual(pairs[("agent/b", "agent/c")]["merge"], "conflict")
        self.assertEqual((pairs[("agent/a", "agent/c")]["merge"], pairs[("agent/a", "agent/c")]["files"]), ("clean", []))
        order = d["merge_order"]
        self.assertEqual([o["branch"] for o in order], ["agent/a", "agent/c", "agent/b"])
        self.assertEqual(order[-1]["blocked_by"], [
            {"branch": "agent/a", "paths": ["f1.ts"]},
            {"branch": "agent/c", "paths": ["f2.ts"]},
        ])
        self.assertEqual(code, 1)


class UntrackedSpecialFiles(Base):
    def test_symlinks_are_not_followed(self):
        repo = make_repo(self.tmp, {"a.txt": "a\n"})
        w = add_worktree(repo, "agent/x")
        os.mkfifo(os.path.join(self.tmp, "pipe"))
        os.symlink(os.path.join(self.tmp, "pipe"), os.path.join(w, "to-fifo"))  # open() would block forever
        os.symlink("/dev/zero", os.path.join(w, "to-zero"))                     # read() would never end
        p = subprocess.run([sys.executable, "-m", "radar", "--repo", repo, "--json"],
                           capture_output=True, text=True, env=ENV, timeout=30)
        self.assertEqual(p.returncode, 0, p.stderr)
        files = {f["path"]: f["status"] for f in json.loads(p.stdout)["files"]}
        self.assertEqual(files, {"to-fifo": "safe", "to-zero": "safe"})

    def test_oversized_untracked_file_is_unknown(self):
        repo = make_repo(self.tmp, {"a.txt": "a\n"})
        w = add_worktree(repo, "agent/x")
        write(w, "dump.log", "x\n" * 100)
        with mock.patch("radar.changes.MAX_COUNT_BYTES", 50):
            code, d = self.scan_json(repo)
        self.assertEqual(code, 2)
        [f] = d["files"]
        self.assertEqual((f["path"], f["status"]), ("dump.log", "unknown"))


class Binary(Base):
    def test_binary_both_sides(self):
        repo = make_repo(self.tmp, {"logo.bin": b"\x00\x01base", "a.txt": "a\n"})
        for branch, payload in (("agent/one", b"\x00\x02one"), ("agent/two", b"\x00\x03two")):
            p = add_worktree(repo, branch)
            write(p, "logo.bin", payload)
            commit_all(p, branch)
        code, d = self.scan_json(repo)
        self.assertEqual(code, 1)
        [f] = d["files"]
        self.assertEqual((f["path"], f["status"]), ("logo.bin", "conflict"))
        one = next(w for w in d["worktrees"] if w["name"] == "agent/one")
        self.assertIsNone(one["files"][0]["ranges"])



class RadarIgnore(Base):
    """An agent tool's untracked state file must not flip the merge order (first usage session)."""

    def setUp(self):
        super().setUp()
        self.demo = make_demo(self.tmp)
        auth = os.path.join(self.demo, ".worktrees", "auth")
        write(auth, ".claude-flow/secaudit-mod/status.json", "{\n" + '  "x": 1,\n' * 40 + "}\n")

    def order(self, d):
        return [o["branch"] for o in d["merge_order"]]

    def test_defaults_hide_tool_state(self):
        code, d = self.scan_json(self.demo)
        self.assertEqual(code, 1)
        self.assertEqual(self.order(d), ["agent/auth", "agent/export"])
        self.assertNotIn(".claude-flow/secaudit-mod/status.json", [f["path"] for f in d["files"]])
        self.assertEqual(d["ignore"], [".claude-flow/", ".swarm/"])
        auth = next(w for w in d["worktrees"] if w["name"] == "agent/auth")
        self.assertEqual(auth["ignored"], 1)

    def test_no_ignore_shows_everything(self):
        _, d = self.scan_json(self.demo, "--no-ignore")
        self.assertEqual(d["ignore"], [])
        self.assertIn(".claude-flow/secaudit-mod/status.json", [f["path"] for f in d["files"]])
        self.assertEqual(self.order(d), ["agent/export", "agent/auth"])

    def test_radarignore_can_take_a_default_back(self):
        write(self.demo, ".radarignore", "# want to see it\n!.claude-flow/\n")
        _, d = self.scan_json(self.demo)
        self.assertIn(".claude-flow/secaudit-mod/status.json", [f["path"] for f in d["files"]])

    def test_unreadable_radarignore_is_a_setup_error(self):
        os.mkdir(os.path.join(self.demo, ".radarignore"))
        code, out, err = run_cli("--repo", self.demo)
        self.assertEqual(code, 64)
        self.assertIn(".radarignore", err)


if __name__ == "__main__":
    unittest.main()
