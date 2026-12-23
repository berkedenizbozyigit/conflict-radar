"""`radar pr`: the GitHub Action. Does this pull request collide with the other open ones?

GitHub tells you about conflicts with the base branch, never about two open pull requests. Pull
requests are compared by their commits, like worktrees whose folder is gone. No code from any pull
request is run, and names that come from them are only ever printed inside code spans.
"""
import json
import os
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request

from radar import git
from radar.changes import collect
from radar.landed import measure
from radar.merge import trial_merge
from radar.migrations import parse
from radar.report import _safe
from radar.scan import assemble
from radar.worktrees import Worktree

MARK = "<!-- conflict-radar -->"
MAX_PULLS = 100
MAX_ROWS = 30


class Api:
    def __init__(self, token: str, repo: str, url: str):
        self.token, self.root = token, f"{url}/repos/{repo}"

    def __call__(self, method: str, path: str, body: dict | None = None):
        req = urllib.request.Request(self.root + path, method=method, data=json.dumps(body).encode() if body else None, headers={
            "Authorization": f"Bearer {self.token}", "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "conflict-radar", "Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.load(r)


def fetch(repo_url: str, token: str, base: str, numbers: list[int], into: str) -> None:
    """Every ref with its history into an empty bare repository. The token stays out of argv and disk."""
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
    if token:
        import base64
        basic = base64.b64encode(f"x-access-token:{token}".encode()).decode()
        env |= {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": f"http.{repo_url}.extraheader", "GIT_CONFIG_VALUE_0": f"AUTHORIZATION: basic {basic}"}
    subprocess.run(["git", "init", "-q", "--bare", into], check=True)
    refs = [f"+refs/heads/{base}:refs/radar/base", *(f"+refs/pull/{n}/head:refs/radar/{n}" for n in numbers)]
    subprocess.run(["git", "-C", into, "fetch", "-q", "--no-tags", repo_url, *refs], check=True, env=env)


def compare(repo: str, base_ref: str, number: int, others: list[int]) -> list[tuple[int | None, str, str]]:
    """-> (other pull request or None for the base, path, reason) for every conflict of `number`."""
    def head(ref):
        return git.run(["rev-parse", "--verify", "--quiet", f"refs/radar/{ref}^{{commit}}"], repo).out.strip()

    base = head("base")
    wts = [Worktree(path=f"#{n}", head=head(n), branch=f"#{n}", prunable="pull request") for n in (number, *others)]
    changes = git.parallel(lambda w: collect(w, base, repo), wts)
    measure(changes, base, repo)
    me, rest = changes[0], changes[1:]
    numbered = any(parse(f.renamed_to or f.path) for w in changes for f in w.files.values())
    base_paths = git.nul_split(git.run(["ls-tree", "-r", "-z", "--name-only", base], repo).out) if numbered else []
    merges = {}

    def merge(a, b):
        if (a.rev, b.rev) not in merges:
            merges[a.rev, b.rev] = trial_merge(repo, a.rev, b.rev)
        return merges[a.rev, b.rev]

    found = {}
    for other in rest or [None]:
        report = assemble(repo, base_ref, base, [me, other] if other else [me], merge, base_paths=base_paths)
        for p in report.pairs:
            if me.name not in (p.a, p.b):
                continue
            them = p.b if p.a == me.name else p.a
            for f in p.files:
                with_base = them == base_ref
                if f.status == "conflict" and not (with_base and "merge-tree" in f.reason):  # GitHub shows those itself
                    found[None if with_base else int(them[1:]), f.renamed_to or f.path] = f.reason
    return [(n, path, reason) for (n, path), reason in sorted(found.items(), key=lambda e: (e[0][0] or 0, e[0][1]))]


def _code(text: str) -> str:
    return "`" + _safe(text).replace("`", "'").replace("|", "\\|") + "`"  # GitHub splits table cells even in code


def comment(found: list[tuple[int | None, str, str]], base_ref: str, checked: int, cut: bool) -> str:
    note = f"\n\nCompared with the {checked} most recently updated open pull requests." if cut else ""
    if not found:
        return f"{MARK}\n**Conflict radar:** no conflicts with other open pull requests any more.{note}"
    pulls = sorted({n for n, _, _ in found if n})
    who = ", ".join(f"#{n}" for n in pulls) or _code(base_ref)
    rows = [f"| {f'#{n}' if n else _code(base_ref)} | {_code(p)} | {_code(why)} |".replace("\n", " ") for n, p, why in found[:MAX_ROWS]]
    more = f"\n\nand {len(found) - MAX_ROWS} more files." if len(found) > MAX_ROWS else ""
    return (f"{MARK}\n**Conflict radar:** this pull request conflicts with {who}. Whichever is merged second will need "
            f"a fix, so it helps to agree on the order now.\n\n| With | File | Why |\n|---|---|---|\n" + "\n".join(rows) + more + note)


def publish(api, number: int, body: str, has_findings: bool) -> None:
    """One comment, updated in place. None is created when there is nothing to say."""
    mine = None
    for page in range(1, 11):
        batch = api("GET", f"/issues/{number}/comments?per_page=100&page={page}")
        mine = next((c for c in batch if c["user"]["type"] == "Bot" and c["body"].startswith(MARK)), mine)
        if mine or len(batch) < 100:
            break
    if mine and mine["body"] != body:
        api("PATCH", f"/issues/comments/{mine['id']}", {"body": body})
    elif not mine and has_findings:
        api("POST", f"/issues/{number}/comments", {"body": body})


def main(argv=None, api=None, repo_url: str | None = None) -> int:
    env = os.environ
    try:
        with open(env["GITHUB_EVENT_PATH"], encoding="utf-8") as fh:
            pull = json.load(fh)["pull_request"]
        repo, token = env["GITHUB_REPOSITORY"], env.get("GITHUB_TOKEN", "")
    except (KeyError, OSError, ValueError):
        print("radar pr runs inside GitHub Actions, on the pull_request event.", file=sys.stderr)
        return 64
    api = api or Api(token, repo, env.get("GITHUB_API_URL", "https://api.github.com"))
    repo_url = repo_url or f"{env.get('GITHUB_SERVER_URL', 'https://github.com')}/{repo}"
    number, base = pull["number"], pull["base"]["ref"]

    from urllib.parse import quote
    listed = api("GET", f"/pulls?state=open&base={quote(base, safe='')}&sort=updated&direction=desc&per_page={MAX_PULLS}")
    others = [p["number"] for p in listed if p["number"] != number]
    with tempfile.TemporaryDirectory() as tmp:
        fetch(repo_url, token, base, [number, *others], tmp)
        found = compare(tmp, base, number, others)
    body = comment(found, base, len(others), len(listed) == MAX_PULLS)

    if env.get("GITHUB_STEP_SUMMARY"):
        with open(env["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as fh:
            fh.write(body + "\n")
    print(f"compared #{number} with {len(others)} open pull requests: {len(found)} conflicting files")
    if env.get("RADAR_COMMENT", "true") == "true":
        try:
            publish(api, number, body, bool(found))
        except urllib.error.HTTPError as e:
            if e.code not in (403, 404):
                raise
            print("::notice::Conflict radar may not comment here (pull requests from forks get a read-only token, or "
                  "`pull-requests: write` is missing). The result is in the job summary.")
    return 1 if found and env.get("RADAR_FAIL") == "true" else 0
