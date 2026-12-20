"""Real-git fixtures for integration tests. Everything lives in the caller's tempdir."""
import io
import os
import re
import subprocess
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

FIXTURE = Path(__file__).resolve().with_name("make_fixture.sh")

# Isolate from the user's git config (signing, hooks, aliases) and pin identity.
ENV = {
    **os.environ,
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_AUTHOR_NAME": "radar-test",
    "GIT_AUTHOR_EMAIL": "test@example.invalid",
    "GIT_COMMITTER_NAME": "radar-test",
    "GIT_COMMITTER_EMAIL": "test@example.invalid",
}


def git_version() -> tuple[int, int]:
    out = subprocess.run(["git", "version"], capture_output=True, text=True).stdout
    m = re.search(r"(\d+)\.(\d+)", out)
    return (int(m[1]), int(m[2])) if m else (0, 0)


HAS_MERGE_TREE = git_version() >= (2, 38)


def git(cwd, *args) -> str:
    p = subprocess.run(["git", *args], cwd=cwd, env=ENV, capture_output=True, text=True)
    if p.returncode:
        raise AssertionError(f"git {' '.join(args)} failed in {cwd}: {p.stderr}")
    return p.stdout


def make_demo(tmp: str) -> str:
    target = os.path.join(tmp, "demo")
    subprocess.run(["bash", str(FIXTURE), target], env=ENV, check=True, capture_output=True)
    return target


def make_repo(tmp: str, files: dict) -> str:
    repo = os.path.join(tmp, "repo")
    os.makedirs(repo)
    git(repo, "init", "-q", "-b", "main")
    with open(os.path.join(repo, ".git", "info", "exclude"), "a") as f:
        f.write(".worktrees/\n")
    for rel, content in files.items():
        write(repo, rel, content)
    commit_all(repo, "init")
    return repo


def add_worktree(repo: str, branch: str) -> str:
    path = os.path.join(repo, ".worktrees", branch.split("/")[-1])
    git(repo, "worktree", "add", "-q", "-b", branch, path, "main")
    return path


def write(root: str, rel: str, content) -> None:
    p = os.path.join(root, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "wb" if isinstance(content, bytes) else "w") as f:
        f.write(content)


def lines(n: int, tag: str = "line") -> str:
    return "".join(f"{tag} {i}\n" for i in range(1, n + 1))


def edit_line(root: str, rel: str, k: int, text: str) -> None:
    p = os.path.join(root, rel)
    with open(p) as f:
        content = f.read().splitlines(keepends=True)
    content[k - 1] = text + "\n"
    with open(p, "w") as f:
        f.writelines(content)


def commit_all(root: str, msg: str) -> None:
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", msg)


def run_cli(*args) -> tuple[int, str, str]:
    from radar.cli import main

    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = main(list(args))
    return code, out.getvalue(), err.getvalue()


def norm_lines(text: str) -> list[str]:
    return [" ".join(line.split()) for line in text.splitlines()]
