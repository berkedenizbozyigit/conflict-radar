"""radar pr against a local repository with refs/pull/N/head, and a recorded API."""
import io
import json
import os
import unittest
import urllib.error
from contextlib import redirect_stdout
from unittest import mock

from gitfixture import commit_all, edit_line, git, lines, make_repo, write
from radar import pulls
from test_integration import Base


class FakeApi:
    def __init__(self, numbers):
        self.numbers, self.comments, self.calls, self.deny = numbers, [], [], False

    def __call__(self, method, path, body=None):
        self.calls.append((method, path.split("?")[0]))
        if path.startswith("/pulls?"):
            return [{"number": n} for n in self.numbers]
        if method == "GET":
            return self.comments
        if self.deny:
            raise urllib.error.HTTPError("u", 403, "no", {}, None)
        if method == "POST":
            self.comments.append({"id": 9, "user": {"type": "Bot"}, "body": body["body"]})
        else:
            self.comments[-1]["body"] = body["body"]


class Pulls(Base):
    def setUp(self):
        super().setUp()
        self.repo = make_repo(self.tmp, {"f.txt": lines(20), "db/migrations/0001_a.sql": "x\n"})
        self.api = FakeApi([])

    def pull(self, n, change):
        git(self.repo, "checkout", "-q", "--detach", "main")
        change()
        commit_all(self.repo, f"pull {n}")
        git(self.repo, "update-ref", f"refs/pull/{n}/head", "HEAD")
        git(self.repo, "checkout", "-q", "main")
        if n not in self.api.numbers:
            self.api.numbers.append(n)

    def run_for(self, n, **env):
        event = os.path.join(self.tmp, "event.json")
        with open(event, "w") as fh:
            json.dump({"pull_request": {"number": n, "base": {"ref": "main"}}}, fh)
        with mock.patch.dict(os.environ, {"GITHUB_EVENT_PATH": event, "GITHUB_REPOSITORY": "o/r", **env}), \
                redirect_stdout(io.StringIO()) as out:
            return pulls.main([], self.api, self.repo), out.getvalue()

    def test_conflict_is_commented_once_and_then_updated(self):
        self.pull(1, lambda: edit_line(self.repo, "f.txt", 5, "one"))
        self.pull(2, lambda: edit_line(self.repo, "f.txt", 5, "two"))
        self.pull(3, lambda: edit_line(self.repo, "f.txt", 15, "three"))
        self.assertEqual(self.run_for(2)[0], 0)
        [c] = self.api.comments
        self.assertIn("conflicts with #1.", c["body"])
        self.assertIn("| #1 | `f.txt` |", c["body"])
        self.assertNotIn("#3", c["body"])
        self.run_for(2)
        self.assertEqual([m for m, _ in self.api.calls].count("PATCH"), 0)  # nothing new to say
        self.pull(1, lambda: edit_line(self.repo, "f.txt", 19, "moved away"))
        self.run_for(2)
        self.assertEqual(len(self.api.comments), 1)
        self.assertIn("no conflicts with other open pull requests any more", self.api.comments[0]["body"])

    def test_silent_without_conflicts(self):
        self.pull(1, lambda: edit_line(self.repo, "f.txt", 5, "one"))
        self.run_for(1)
        self.pull(2, lambda: edit_line(self.repo, "f.txt", 15, "two"))
        self.run_for(2)
        self.assertEqual(self.api.comments, [])

    def test_conflict_with_the_base_is_left_to_github(self):
        self.pull(1, lambda: edit_line(self.repo, "f.txt", 5, "one"))
        self.pull(2, lambda: edit_line(self.repo, "f.txt", 12, "two"))
        edit_line(self.repo, "f.txt", 5, "main moved")
        commit_all(self.repo, "main")
        self.run_for(1)
        self.assertEqual(self.api.comments, [])

    def test_same_migration_number(self):
        self.pull(1, lambda: write(self.repo, "db/migrations/0002_x.sql", "1\n"))
        self.pull(2, lambda: write(self.repo, "db/migrations/0002_y.sql", "2\n"))
        self.pull(3, lambda: write(self.repo, "db/migrations/0001_z.sql", "3\n"))
        self.run_for(2)
        self.assertIn("migration number 0002 is also used in #1", self.api.comments.pop()["body"])
        self.run_for(3)
        self.assertIn("| `main` |", self.api.comments.pop()["body"])

    def test_read_only_token_falls_back_to_the_summary(self):
        self.pull(1, lambda: edit_line(self.repo, "f.txt", 5, "one"))
        self.pull(2, lambda: edit_line(self.repo, "f.txt", 5, "two"))
        self.api.deny = True
        summary = os.path.join(self.tmp, "summary.md")
        code, out = self.run_for(2, GITHUB_STEP_SUMMARY=summary, RADAR_FAIL="true")
        self.assertEqual(code, 1)
        self.assertIn("::notice::", out)
        with open(summary) as fh:
            self.assertIn("conflicts with #1", fh.read())

    def test_names_cannot_break_out_of_code_spans(self):
        name = "a` @everyone | <img src=x>\n::error::x.txt"
        write(self.repo, name, lines(5))
        commit_all(self.repo, "odd")
        self.pull(1, lambda: edit_line(self.repo, name, 3, "one"))
        self.pull(2, lambda: edit_line(self.repo, name, 3, "two"))
        _, out = self.run_for(2)
        row = next(l for l in self.api.comments[0]["body"].splitlines() if l.startswith("| #1"))
        self.assertEqual(row.count("`"), 4)
        self.assertEqual(row.replace("\\|", "").count("|"), 4)  # three cells
        self.assertNotIn("::error::", out)

    def test_outside_actions(self):
        with mock.patch.dict(os.environ, clear=True), mock.patch("sys.stderr", io.StringIO()):
            self.assertEqual(pulls.main([]), 64)


del Base
if __name__ == "__main__":
    unittest.main()
