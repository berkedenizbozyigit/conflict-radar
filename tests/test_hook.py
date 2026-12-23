"""radar hook against real git worktrees, driven with the JSON Claude Code sends."""
import io
import json
import os
import subprocess
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

from gitfixture import ENV, add_worktree, commit_all, edit_line, git, git_version, lines, make_demo, make_repo, write
from radar import hook, hookinstall

LOGIN = 'router.post("/login", (_req, res) => res.json({ ok: true }));\n'


@unittest.skipUnless(git_version() >= (2, 36), "needs git worktree list -z")
class Base(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.tmp = os.path.realpath(td.name)
        env = mock.patch.dict(os.environ, {**ENV, "RADAR_STATE_DIR": os.path.join(self.tmp, "state")}, clear=True)
        env.start()
        self.addCleanup(env.stop)
        self.n = 0

    def send(self, event):
        out = io.StringIO()
        code = hook.main(io.StringIO(event if isinstance(event, str) else json.dumps(event)), out)
        self.assertEqual(code, 0)  # 2 would block the agent
        return json.loads(out.getvalue()) if out.getvalue() else None

    def pre(self, tool, cwd, sid="s", **ti):
        self.n += 1
        return self.send({"hook_event_name": "PreToolUse", "session_id": sid, "tool_use_id": f"t{self.n}",
                          "cwd": cwd, "tool_name": tool, "tool_input": ti})

    def edit(self, root, rel, old, new, **kw):
        return self.pre("Edit", root, file_path=os.path.join(root, rel), old_string=old, new_string=new, **kw)

    def bash(self, cwd, command, sid="s", run=None):
        """Pre hook, the command itself (unless held), post hook. Returns (pre, post)."""
        pre = self.pre("Bash", cwd, sid, command=command)
        if self.held(pre):
            return pre, None
        p = subprocess.run(["bash", "-c", run or command], cwd=cwd, env=os.environ, capture_output=True, text=True)
        return pre, self.send({"hook_event_name": "PostToolUseFailure" if p.returncode else "PostToolUse", "session_id": sid,
                               "tool_use_id": f"t{self.n}", "cwd": cwd, "tool_name": "Bash", "tool_input": {"command": command}})

    def held(self, out):
        return bool(out) and out["hookSpecificOutput"].get("permissionDecision") == "deny"

    def text(self, out):
        h = out["hookSpecificOutput"]
        self.assertNotIn(h.get("permissionDecision"), ("allow", "ask"))  # radar never approves
        return h.get("permissionDecisionReason") or h["additionalContext"]

    def log(self):
        with open(os.path.join(self.tmp, "state", "hook.jsonl")) as fh:
            return [json.loads(l) for l in fh]


class Demo(Base):
    """The two tasks from the experiment, on the same fixture."""

    def setUp(self):
        super().setUp()
        self.demo = make_demo(self.tmp)
        self.auth = os.path.join(self.demo, ".worktrees", "auth")
        self.l = lambda n: f'router.post("/auth/{n}", (_req, res) => res.json({{ auth: {n} }}));\n'

    def test_edit_is_held_once_then_passes_with_facts_then_silence(self):
        args = (self.auth, "src/routes.ts", self.l(52), self.l(52) + LOGIN)
        out = self.edit(*args)
        self.assertTrue(self.held(out))
        for part in ("worktree agent/export", "lines 40-52", "committed", "line after 52", "sent again goes through"):
            self.assertIn(part, self.text(out))
        out = self.edit(*args)
        self.assertFalse(self.held(out))
        self.assertIn("will conflict", self.text(out))
        self.assertIsNone(self.edit(*args))
        self.assertIsNone(self.edit(self.auth, "src/routes.ts", self.l(44), "x\n"))  # same block, already known
        self.assertEqual([e["decision"] for e in self.log()], ["hold", "allow+facts", "allow", "allow"])

    def test_each_session_and_subagent_is_told(self):
        args = (self.auth, "src/routes.ts", self.l(44), "x\n")
        self.assertTrue(self.held(self.edit(*args, sid="a")))
        self.assertTrue(self.held(self.edit(*args, sid="b")))

    def test_edit_elsewhere_gets_one_note(self):
        old = 'router.get("/r58", (_req, res) => res.json({ route: 58 }));'
        out = self.edit(self.auth, "src/routes.ts", old, "x")
        self.assertIn("on other lines", self.text(out))
        self.assertIsNone(self.edit(self.auth, "src/routes.ts", old, "y"))

    def test_context_lines_in_old_string_do_not_count(self):
        ctx = "".join(f'router.get("/r{i}", (_req, res) => res.json({{ route: {i} }}));\n' for i in range(53, 57))
        out = self.edit(self.auth, "src/routes.ts", self.l(52) + ctx, self.l(52) + ctx + LOGIN)
        self.assertFalse(self.held(out))

    def test_write_compares_content(self):
        p = os.path.join(self.auth, "src/routes.ts")
        with open(p) as fh:
            now = fh.read()
        self.assertFalse(self.held(self.pre("Write", self.auth, file_path=p, content=now.replace("/r58", "/z58"))))
        self.assertTrue(self.held(self.pre("Write", self.auth, file_path=p, content=now.replace("/auth/44", "/z44"))))

    def test_experiment_run_2_forced_overlap(self):
        cmd = "sed -i.bak '44s|.*|router.get(\"/auth/44\", (_req, res) => res.json({ auth: 44, v: 2 }));|' src/routes.ts && git diff"
        pre, _ = self.bash(self.auth, cmd)
        self.assertTrue(self.held(pre))
        self.assertIn("lines 40-52", self.text(pre))
        pre, post = self.bash(self.auth, cmd)
        self.assertIsNone(pre)
        self.assertIn("will conflict", self.text(post))

    def test_experiment_run_1_agent_moves_away(self):
        self.assertTrue(self.held(self.bash(self.auth, "sed -i.bak '52a\\\n" + LOGIN + "' src/routes.ts")[0]))
        pre, post = self.bash(self.auth, "sed -i.bak '/^export default router;/i\\\n" + LOGIN + "' src/routes.ts")
        self.assertIsNone(pre)
        self.assertIsNone(post)  # landed on line 60: nothing to say
        with open(os.path.join(self.auth, "src/routes.ts")) as fh:
            self.assertIn("/login", fh.read())

    def test_unguessable_command_is_reported_after(self):
        write(self.tmp, "fix.sh", "sed -i.bak 's|/auth/44|/auth/x|' src/routes.ts\nexit 1\n")
        pre, post = self.bash(self.auth, f"bash {self.tmp}/fix.sh")  # fails, but the file was written
        self.assertIsNone(pre)
        self.assertEqual(post["hookSpecificOutput"]["hookEventName"], "PostToolUseFailure")
        self.assertIn("lines 40-52", self.text(post))
        self.assertIsNone(self.edit(self.auth, "src/routes.ts", self.l(45), "x\n"))  # told already: no hold

    def test_reads_are_silent(self):
        for cmd in ["cat src/routes.ts", "git diff main...agent/export -- src/routes.ts", "touch src/routes.ts"]:
            self.assertEqual(self.bash(self.auth, cmd), (None, None), cmd)
        self.assertEqual(os.listdir(os.path.join(self.tmp, "state", "pending")), [])

    def test_undoing_an_overlap_is_silent(self):
        self.assertEqual(self.bash(self.auth, "true", run="git show main:src/routes.ts > src/routes.ts"), (None, None))

    def test_repo_is_not_touched(self):
        def snap():
            return [git(d, "status", "--porcelain", "--ignored") + git(d, "for-each-ref") for d in (self.demo, self.auth)]
        before = snap()
        self.edit(self.auth, "src/routes.ts", self.l(44), "x\n")
        self.bash(self.auth, "cat src/routes.ts")
        self.assertEqual(snap(), before)

    def test_log_has_no_command_text(self):
        self.bash(self.auth, "TOKEN=hunter2 true")
        self.assertNotIn("hunter2", json.dumps(self.log()))


class Cases(Base):
    def setUp(self):
        super().setUp()
        self.repo = make_repo(self.tmp, {"f.txt": lines(20), ".gitignore": "secret\n"})
        self.a, self.b = add_worktree(self.repo, "agent/a"), add_worktree(self.repo, "agent/b")

    def test_uncommitted_and_shifted_lines(self):
        edit_line(self.b, "f.txt", 10, "theirs")          # not committed
        write(self.a, "f.txt", "new 1\nnew 2\n" + lines(20))  # my line numbers are now +2
        out = self.edit(self.a, "f.txt", "line 10\n", "mine\n")
        self.assertTrue(self.held(out))
        self.assertIn("line 12 (not committed yet", self.text(out))
        self.assertIn("This edit changes line 12", self.text(out))
        self.assertFalse(self.held(self.edit(self.a, "f.txt", "line 8\n", "mine\n", sid="z")))

    def test_new_block_by_the_other_agent_is_held_again(self):
        edit_line(self.b, "f.txt", 3, "theirs")
        self.assertTrue(self.held(self.edit(self.a, "f.txt", "line 3\n", "x\n")))
        edit_line(self.b, "f.txt", 15, "theirs")
        self.assertTrue(self.held(self.edit(self.a, "f.txt", "line 15\n", "x\n")))

    def test_replace_all_checks_every_place(self):
        edit_line(self.b, "f.txt", 19, "theirs")
        self.assertTrue(self.held(self.edit(self.a, "f.txt", "line 1", "row 1", replace_all=True)))

    def test_same_new_file_untracked_on_the_other_side(self):
        write(self.b, "sub/new.txt", "b\n")
        out = self.pre("Write", self.a, file_path=os.path.join(self.a, "sub/new.txt"), content="a\n")
        self.assertTrue(self.held(out))
        self.assertIn("also created sub/new.txt", self.text(out))

    def test_deleted_on_the_other_side(self):
        os.unlink(os.path.join(self.b, "f.txt"))
        out = self.edit(self.a, "f.txt", "line 3\n", "x\n")
        self.assertTrue(self.held(out))
        self.assertIn("deleted or renamed", self.text(out))

    def test_main_worktree_counts_too(self):
        edit_line(self.repo, "f.txt", 5, "main moved on")
        commit_all(self.repo, "main")
        self.assertIn("worktree main", self.text(self.edit(self.a, "f.txt", "line 5\n", "x\n")))

    def finish(self, w, line):
        edit_line(w, "f.txt", line, "finished")
        commit_all(w, "finished")
        git(self.repo, "merge", "-q", "--no-ff", "-m", "m", git(w, "branch", "--show-current").strip())

    def test_finished_worktrees_are_reported_once_as_the_base(self):
        self.finish(self.b, 3)
        out = self.edit(self.a, "f.txt", "line 3\n", "x\n")  # a forked before the merge: a real conflict with main
        self.assertTrue(self.held(out))
        self.assertIn("worktree main", self.text(out))
        self.assertNotIn("agent/b", self.text(out))

    def test_open_worktree_carrying_the_base_version_is_not_named(self):
        self.finish(self.b, 3)
        c = add_worktree(self.repo, "agent/c")
        write(c, "other.txt", "x\n")
        commit_all(c, "c")
        out = self.text(self.edit(self.a, "f.txt", "line 3\n", "x\n"))
        self.assertIn("worktree main", out)
        self.assertNotIn("agent/c", out)

    def test_work_that_landed_through_another_commit_is_not_named(self):
        feature = "".join(f"const feature{i} = compute({i})\n" for i in range(8))
        write(self.b, "f.txt", feature + lines(20))       # b never committed it
        out = self.edit(self.a, "f.txt", "line 1\n", "x\n", sid="before")
        self.assertIn("agent/b", self.text(out))
        write(self.repo, "f.txt", feature + lines(20))    # main got it as a squash
        commit_all(self.repo, "squash")
        out = self.text(self.edit(self.a, "f.txt", "line 1\n", "x\n", sid="after"))
        self.assertIn("worktree main", out)
        self.assertNotIn("agent/b", out)
        git(self.a, "merge", "-q", "main")
        self.assertIsNone(self.edit(self.a, "f.txt", "line 1\n", "x\n", sid="synced"))

    def test_base_checked_out_nowhere_still_counts(self):
        self.finish(self.b, 3)
        git(self.repo, "checkout", "-q", "-b", "scratch", "HEAD~1")
        out = self.edit(self.a, "f.txt", "line 3\n", "x\n")
        self.assertTrue(self.held(out))
        self.assertIn("branch main also changed", self.text(out))

    def test_new_edits_in_a_finished_worktree_count(self):
        self.finish(self.b, 3)
        git(self.a, "merge", "-q", "main")
        self.assertIsNone(self.edit(self.a, "f.txt", "line 9\n", "x\n"))
        edit_line(self.b, "f.txt", 9, "again")
        self.assertIn("agent/b", self.text(self.edit(self.a, "f.txt", "line 9\n", "x\n")))
        self.assertTrue(self.held(self.pre("Bash", self.a, "z", command="sed -i s/a/b/ f.txt")))

    def test_radarignore(self):
        write(self.repo, ".radarignore", "f.txt\n")
        edit_line(self.b, "f.txt", 3, "theirs")
        self.assertIsNone(self.edit(self.a, "f.txt", "line 3\n", "x\n"))
        self.assertEqual(self.bash(self.a, "sed -i.bak s/line/row/ f.txt"), (None, None))

    def test_crlf_checkout_filter(self):
        write(self.repo, ".gitattributes", "*.txt text eol=crlf\n")
        commit_all(self.repo, "crlf")
        c, d = add_worktree(self.repo, "agent/c"), add_worktree(self.repo, "agent/d")
        self.assertIsNone(self.edit(c, "f.txt", "line 3\n", "x\n"))
        with open(os.path.join(d, "f.txt"), newline="") as fh:
            text = fh.read()
        self.assertIn("line 3\r\n", text)
        write(d, "f.txt", text.replace("line 3\r", "theirs\r").encode())
        self.assertTrue(self.held(self.edit(c, "f.txt", "line 3\n", "x\n")))

    def test_deleted_worktree_folder_still_counts(self):
        edit_line(self.b, "f.txt", 3, "theirs")
        commit_all(self.b, "b")
        subprocess.run(["rm", "-rf", self.b], check=True)
        self.assertTrue(self.held(self.edit(self.a, "f.txt", "line 3\n", "x\n")))
        self.assertTrue(self.held(self.pre("Bash", self.a, "z", command="rm f.txt")))

    def test_odd_names_and_binary(self):
        for name in ("çakışma raporu.txt", "[id].txt"):
            write(self.repo, name, lines(5))
        write(self.repo, "x.bin", b"\0\1" * 50)
        commit_all(self.repo, "names")
        for d in (self.a, self.b):
            git(d, "merge", "-q", "main")
        for name in ("çakışma raporu.txt", "[id].txt"):
            edit_line(self.b, name, 2, "theirs")
            self.assertTrue(self.held(self.edit(self.a, name, "line 2\n", "x\n")), name)
        write(self.b, "x.bin", b"\0\2" * 50)
        self.assertTrue(self.held(self.pre("Write", self.a, file_path=os.path.join(self.a, "x.bin"), content="t")))

    def test_unrelated_history_is_unknown_and_said_once(self):
        git(self.b, "checkout", "-q", "--orphan", "lonely")
        git(self.b, "commit", "-q", "-m", "x")
        self.assertIn("unknown", self.text(self.edit(self.a, "f.txt", "line 3\n", "x\n")))
        self.assertIsNone(self.edit(self.a, "f.txt", "line 3\n", "x\n"))

    def test_nothing_to_compare(self):
        plain = os.path.join(self.tmp, "plain")
        write(plain, "f.txt", "a\n")
        self.assertIsNone(self.edit(plain, "f.txt", "a", "b"))
        self.assertEqual(self.bash(plain, "true"), (None, None))
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "state", "hook.jsonl")))

    def test_errors_let_the_edit_through_but_are_told_once(self):
        write(self.repo, ".radarignore", b"\xff\xfe")
        out = self.edit(self.a, "f.txt", "line 3\n", "x\n")
        self.assertIn("not checking edits", out["systemMessage"])
        self.assertIsNone(self.edit(self.a, "f.txt", "line 3\n", "x\n"))
        self.assertEqual([e["decision"] for e in self.log()], ["error", "error"])
        self.assertIn("systemMessage", self.send("not json"))


@unittest.skipUnless(git_version() >= (2, 38), "a full scan needs git merge-tree --write-tree")
class Briefing(Base):
    def setUp(self):
        super().setUp()
        self.demo = make_demo(self.tmp)
        self.wt = lambda n: os.path.join(self.demo, ".worktrees", n)

    def start(self, cwd):
        out = self.send({"hook_event_name": "SessionStart", "session_id": "s", "cwd": cwd, "source": "startup"})
        return out and self.text(out)

    def test_lists_others_and_own_conflicts(self):
        write(self.wt("export"), "src/csv.ts", "new, not committed\n")
        text = self.start(self.wt("auth"))
        self.assertIn("- agent/export, last change just now: package.json, src/csv.ts, src/routes.ts", text)
        self.assertNotIn("- agent/auth", text)
        self.assertIn("already conflicts with agent/export in: src/routes.ts", text)

    def test_from_a_subfolder_and_from_main(self):
        self.assertIn("- agent/export", self.start(os.path.join(self.wt("auth"), "src")))
        text = self.start(self.demo)
        self.assertIn("- agent/auth", text)
        self.assertIn("- agent/export", text)
        self.assertNotIn("already conflicts", text)

    def test_silent_when_nobody_else_has_open_work(self):
        repo = make_repo(self.tmp, {"f": "x\n"})
        a = add_worktree(repo, "agent/a")
        add_worktree(repo, "agent/b")
        edit_line(a, "f", 1, "mine")
        self.assertIsNone(self.start(a))
        self.assertIsNone(self.start(self.tmp))

    def test_long_lists_are_cut(self):
        for i in range(20):
            write(self.wt("export"), f"many/f{i:02}.ts", "x\n")
        self.assertIn("and 14 more", self.start(self.wt("auth")))
        self.assertLess(len(self.start(self.wt("auth"))), 1200)

    def test_age(self):
        from radar.briefing import ago
        self.assertEqual([ago(s) for s in (5, 60, 7300, 86400 * 16)], ["just now", "1 minute ago", "2 hours ago", "16 days ago"])


class Install(Base):
    def setUp(self):
        super().setUp()
        self.file = os.path.join(self.tmp, "cfg", "settings.json")
        which = mock.patch("radar.hookinstall.shutil.which", return_value="/opt/my tools/radar")
        which.start()
        self.addCleanup(which.stop)

    def run_it(self, *args):
        with redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()) as err:
            code = hookinstall.main([*args, "--settings", self.file])
        return code, out.getvalue() + err.getvalue()

    def test_round_trip_keeps_everything_else(self):
        mine = {"model": "x", "hooks": {"PreToolUse": [{"matcher": "Edit", "hooks": [{"type": "command", "command": "gateguard"}]}],
                                        "Stop": [{"hooks": [{"type": "command", "command": "say çok iyi"}]}]}}
        write(self.tmp, "cfg/settings.json", json.dumps(mine))
        os.chmod(self.file, 0o600)
        self.assertEqual(self.run_it("install", "--yes")[0], 0)
        with open(self.file) as fh:
            now = json.load(fh)
        self.assertEqual({e: g[-1]["matcher"] for e, g in now["hooks"].items() if e != "Stop"},
                         {"SessionStart": "startup|resume|clear|compact", "PreToolUse": "Edit|Write|NotebookEdit|Bash", "PostToolUse": "Bash", "PostToolUseFailure": "Bash"})
        self.assertEqual(now["hooks"]["PreToolUse"][0], mine["hooks"]["PreToolUse"][0])
        self.assertEqual(now["hooks"]["PreToolUse"][1]["hooks"][0]["command"], "'/opt/my tools/radar' hook")
        self.assertEqual(os.stat(self.file).st_mode & 0o777, 0o600)
        self.assertIn("up to date", self.run_it("install", "--yes")[1])
        self.assertEqual(self.run_it("uninstall", "--yes")[0], 0)
        with open(self.file) as fh:
            self.assertEqual(json.load(fh), mine)

    def test_needs_a_yes(self):
        with mock.patch("sys.stdin", io.StringIO("y\n")):
            self.assertEqual(self.run_it("install")[0], 64)
        self.assertFalse(os.path.exists(self.file))

    def test_broken_settings_are_left_alone(self):
        write(self.tmp, "cfg/settings.json", "{ // comment\n}")
        self.assertEqual(self.run_it("install", "--yes")[0], 64)
        with open(self.file) as fh:
            self.assertEqual(fh.read(), "{ // comment\n}")


if __name__ == "__main__":
    unittest.main()
