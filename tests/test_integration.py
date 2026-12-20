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
    ENV, HAS_MERGE_TREE, add_worktree, commit_all, git, make_demo, make_repo, norm_lines, run_cli, write,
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

    def test_missing_worktree_is_unknown(self):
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


if __name__ == "__main__":
    unittest.main()
