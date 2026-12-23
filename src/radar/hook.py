"""`radar hook`: tell a coding agent about an overlap while it can still change course.

Claude Code runs this when a session starts (who else is changing what, see briefing.py) and around every Edit, Write, NotebookEdit and Bash call (JSON on stdin):

  PreToolUse, file tools   the target lines were changed in another worktree: hold once, give the
                           facts; sent again, let it through and repeat the facts next to the result
                           (another hook's denial may have hidden the hold).
  PreToolUse, Bash         looks like it writes a file another worktree changed: hold once.
  PostToolUse[Failure],    compare the contested files with how they were before the command and
  Bash                     report what really landed on another worktree's lines.

Rules: never approves a call (the user's permission flow is untouched), never exits non-zero
(exit 2 would block), and lets the call go ahead on any error, but logs it and tells the user once.
"""
import contextlib
import hashlib
import json
import os
import re
import sys
import time
from dataclasses import dataclass

from radar import git, ignore
from radar.base import find_base
from radar.hunks import (END, FileDiff, Span, changed_spans, covered, created, fmt, from_base, merge_spans, parse_diff,
                         to_base, touches)
from radar.landed import ever_added, file_landed
from radar.shellwrites import read_only, written_paths
from radar.worktrees import Worktree, parse_porcelain_z

try:
    import fcntl
except ImportError:  # Windows: no lock, worst case one extra hold
    fcntl = None

DIFF = ["-c", "core.quotePath=false", "diff", "--no-ext-diff", "--no-textconv", "--no-color", "--no-renames"]
FILE_TOOLS = {"Edit": "file_path", "Write": "file_path", "NotebookEdit": "notebook_path"}
MAX_FILE = 4 << 20           # bigger files are compared as a whole, not line by line
MAX_SNAPSHOT = 32 << 20      # total bytes line-hashed before one Bash call
MAX_LISTED = 5               # files named in one message
MAX_LOG = 5 << 20
MAX_CACHE = 2000
KEEP_STATE = 7 * 86400


# --- state and log (outside every repo: radar stays read-only there) ----------------------

def state_dir() -> str:
    return os.environ.get("RADAR_STATE_DIR") or os.path.join(
        os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state"), "radar")


def _slug(*parts) -> str:
    return hashlib.sha256("\0".join(str(p) for p in parts).encode()).hexdigest()[:24]


def _path(kind: str, name: str) -> str:
    d = os.path.join(state_dir(), kind)
    os.makedirs(d, mode=0o700, exist_ok=True)
    return os.path.join(d, name)


def log(entry: dict) -> None:
    """One JSON line per decision. Never the command text: it can hold secrets."""
    path = _path("", "hook.jsonl")
    if os.path.exists(path) and os.path.getsize(path) > MAX_LOG:
        os.replace(path, path + ".1")
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(json.dumps({"ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"), **entry}) + "\n")


def _read_json(path: str) -> dict:
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):  # missing or cut short: start over, worst case one extra hold
        return {}


def _write_json(path: str, data: dict) -> None:
    tmp = f"{path}.{os.getpid()}.tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh)
    os.replace(tmp, path)


def _prune(kind: str) -> None:
    d, limit = os.path.join(state_dir(), kind), time.time() - KEEP_STATE
    for name in os.listdir(d):
        with contextlib.suppress(OSError):
            if os.path.getmtime(os.path.join(d, name)) < limit:
                os.unlink(os.path.join(d, name))


@contextlib.contextmanager
def session(event: dict):
    """What this agent was already told. Locked: tool calls of one turn can run in parallel."""
    path = _path("sessions", _slug(event.get("session_id"), event.get("agent_id")) + ".json")
    if not os.path.exists(path):
        _prune("sessions")
    with open(path + ".lock", "w") as lock:
        if fcntl:
            fcntl.flock(lock, fcntl.LOCK_EX)
        data = _read_json(path)
        yield data
        _write_json(path, data)


def _memo(told: dict, repo, other, path: str) -> dict:
    return told.setdefault(_slug(repo.me.path, other.wt.path, path), {"known": [], "repeat": False, "nearby": False})


# --- git facts --------------------------------------------------------------------------

@dataclass(frozen=True)
class Other:
    wt: Worktree
    merge_base: str
    merged: bool = False  # the base branch has all its commits: only its uncommitted work is its own

    @property
    def gone(self) -> bool:  # folder deleted by hand: its commits still count
        return self.wt.prunable is not None or not os.path.isdir(self.wt.path)


class Repo:
    """The worktree being edited, and every other worktree of the same repository."""

    def __init__(self, me: Worktree, all_wts: list[Worktree]):
        self.me = me
        self.ignored = ignore.load(all_wts[0].path)
        self.unreadable: list[tuple[str, str]] = []
        rest = [w for w in all_wts if w.path != me.path and not w.bare and w.head]
        base = find_base(me.path, [w.head for w in all_wts if w.head])
        merged = {w.head for w in rest if base and base.has(w.head) and w.head != base.commit}
        if base and base.commit not in {me.head, *(w.head for w in rest)}:  # checked out nowhere, still merged into
            rest.append(Worktree(path="", head=base.commit, branch=base.ref, prunable="branch only"))
        bases = _merge_bases(me, rest)
        self.others = [Other(w, bases[w.head][0], w.head in merged) for w in rest if bases[w.head][0]]
        self.others = [o for o in self.others if not (o.merged and o.gone)]  # finished, nothing left of its own
        self.unreadable += [(w.name, bases[w.head][1]) for w in rest if not bases[w.head][0]]
        self.base = base.commit if base else None
        self._blobs: dict[tuple[str, str], str] = {}
        self._mine: dict[tuple[str, str], FileDiff] = {}

    def their_paths(self, o: Other) -> list[str]:
        """Every path the other worktree may have changed; the diff of a single path decides."""
        runs = []
        if o.wt.head != o.merge_base and not o.merged:
            runs.append(([*DIFF, "--name-only", "-z", o.merge_base, o.wt.head], self.me.path, 0))
        if not o.gone:
            runs.append((["status", "--porcelain", "-z", "--no-renames", "--untracked-files=all"], o.wt.path, 3))
        out = set()
        for args, cwd, skip in runs:
            r = git.run(args, cwd)
            if not r.ok:
                self.unreadable.append((o.wt.name, r.err_line))
                return []
            out |= {p[skip:] for p in git.nul_split(r.out)}
        return sorted(p for p in out if not p.endswith("/") and not self.ignored(p))

    def load_blobs(self, path: str) -> None:
        """The path's blob id in each merge base: lets _diff skip git for unchanged files."""
        at = sorted({o.merge_base for o in self.others} | {o.wt.head for o in self.others if o.merged or o.gone}
                    | ({self.base} if self.base else set()))
        if "\n" in path:
            return
        r = git.run(["cat-file", "--batch-check"], self.me.path, stdin="".join(f"{c}:{path}\n" for c in at))
        lines = r.out.splitlines()
        if r.ok and len(lines) == len(at):
            for c, line in zip(at, lines):
                self._blobs[c, path] = "" if line.endswith(" missing") else line.split(" ")[0]

    def _same(self, commit: str, path: str, root: str) -> bool:
        """The file in this folder is exactly what the commit has. False when not known."""
        blob, full = self._blobs.get((commit, path)), os.path.join(root, path)  # "" = commit has no such file
        return bool(blob) and _blob_id(full, len(blob)) == blob or blob == "" and not os.path.lexists(full)

    def their_diff(self, o: Other, path: str) -> FileDiff | None:
        if o.merged and self._same(o.wt.head, path, o.wt.path):
            return None  # its change came in through the base branch, which is compared on its own
        if self.base and o.wt.head != self.base:  # same for an open worktree that carries the base's version
            blob = self._blobs.get((self.base, path))
            if (blob is not None and self._blobs.get((o.wt.head, path)) == blob) if o.gone else self._same(self.base, path, o.wt.path):
                return None
        d = self._diff(o.merge_base, path, o.wt.path, o.wt.name) if not o.gone else \
            self._diff(o.merge_base, path, self.me.path, o.wt.name, o.wt.head)
        if d and d.patch and self.base and o.wt.head != self.base:
            r = git.run(["cat-file", "blob", f"{self.base}:{path}"], self.me.path)
            if r.ok and (file_landed(path, d.patch, r.out) or file_landed(
                    path, d.patch, r.out, ever_added(o.merge_base, self.base, [path], self.me.path).get(path, set()))):
                return None  # finished elsewhere (squash, redo): the base is compared on its own
        return d

    def my_diff(self, o: Other, path: str) -> FileDiff:
        key = (o.merge_base, path)
        if key not in self._mine:
            self._mine[key] = self._diff(o.merge_base, path, self.me.path, self.me.name) or FileDiff()
        return self._mine[key]

    def _diff(self, base: str, path: str, cwd: str, who: str, head: str | None = None) -> FileDiff | None:
        if not head and self._same(base, path, cwd):
            return None
        blob, full = self._blobs.get((base, path)), os.path.join(cwd, path)
        r = git.run([*DIFF, "-U0", base, *([head] if head else []), "--", f":(top,literal){path}"], cwd)
        if not r.ok:
            self.unreadable.append((who, r.err_line))
            return None
        d = parse_diff(r.out).get(path)
        if d:
            d.patch = r.out
        if d or head or blob:
            return d
        r = git.run(["ls-files", "--others", "--exclude-standard", "-z", "--", f":(top,literal){path}"], cwd)
        if r.ok and r.out:
            ls = read_lines(full)
            return created(len(ls) if ls is not None else END)
        return None

    def uncommitted(self, o: Other, path: str) -> bool:
        if o.gone:
            return False
        r = git.run(["status", "--porcelain", "-z", "--", f":(top,literal){path}"], o.wt.path)
        return r.ok and bool(r.out)


def _merge_bases(me: Worktree, others: list[Worktree]) -> dict[str, tuple[str, str]]:
    """head -> (merge base, error). Two commits never change their merge base, so it is cached."""
    path = _path("", "merge-bases.json")
    cache = _read_json(path)
    out = {me.head: (me.head, "")}
    heads = {w.head for w in others} - {me.head}
    out |= {h: (cache[f"{me.head} {h}"], "") for h in heads if f"{me.head} {h}" in cache}
    todo = sorted(heads - out.keys())
    for h, r in zip(todo, git.parallel(lambda h: git.run(["merge-base", me.head, h], me.path), todo)):
        out[h] = (r.out.strip(), "") if r.ok else ("", r.err.strip() or "no common history")
        if r.ok:
            cache[f"{me.head} {h}"] = out[h][0]
    if any(out[h][0] for h in todo):
        _write_json(path, dict(list(cache.items())[-MAX_CACHE:]))
    return out


def _blob_id(path: str, id_len: int) -> str | None:
    """What `git hash-object` prints without filters; with filters (CRLF, LFS) it just won't match."""
    try:
        if os.path.islink(path) or not os.path.isfile(path) or os.path.getsize(path) > MAX_FILE:
            return None
        with open(path, "rb") as fh:
            data = fh.read()
    except OSError:
        return None
    return hashlib.new("sha256" if id_len == 64 else "sha1", b"blob %d\0" % len(data) + data).hexdigest()


def open_repo(where: str) -> Repo | None:
    """None when there is nothing to compare: not a git repo, or only one worktree."""
    while where and not os.path.isdir(where):  # Write can create folders
        where = os.path.dirname(where)
    where = os.path.realpath(where or "/")
    r = git.run(["worktree", "list", "--porcelain", "-z"], where)
    if not r.ok:
        if "not a git repository" in r.err:
            return None
        raise RuntimeError(f"git worktree list: {r.err_line}")
    wts = parse_porcelain_z(r.out)
    if len(wts) < 2:
        return None
    mine = [w for w in wts if not w.bare and (where + os.sep).startswith(w.path + os.sep)]
    me = max(mine, key=lambda w: len(w.path), default=None)  # worktrees can sit inside the main one
    return Repo(me, wts) if me and me.head else None


# --- file contents ----------------------------------------------------------------------

def _split(data: bytes) -> list[bytes]:
    ls = data.split(b"\n")
    return ls[:-1] if ls[-1] == b"" else ls


def read_lines(path: str) -> list[bytes] | None:
    """None when missing, not a regular file, or too big to compare by line."""
    try:
        if os.path.islink(path) or not os.path.isfile(path) or os.path.getsize(path) > MAX_FILE:
            return None
        with open(path, "rb") as fh:
            return _split(fh.read())
    except OSError:
        return None


def planned_spans(tool: str, ti: dict, path: str) -> list[Span]:
    """Lines (in the file as it is now) that a file tool is about to change."""
    before = read_lines(path)
    if before is None or tool == "NotebookEdit":
        return [(1, END)]
    if tool == "Write":
        after = _split(ti.get("content", "").encode())
    else:
        with open(path, "rb") as fh:
            data = fh.read()
        old, new = ti.get("old_string", "").encode(), ti.get("new_string", "").encode()
        if old and old not in data and b"\r\n" in data:
            old, new = old.replace(b"\n", b"\r\n"), new.replace(b"\n", b"\r\n")
        if not old or old not in data:
            return []  # the tool itself will reject this edit
        after = _split(data.replace(old, new, -1 if ti.get("replace_all") else 1))
    return [b for b, _ in changed_spans(before, after)]


# --- messages: facts, not orders (orders read like a prompt injection) ------------------

def _what(repo: Repo, o: Other, path: str, d: FileDiff, mine: FileDiff, spans: list[Span]) -> str:
    who = f"branch {o.wt.name}" if o.gone else f"worktree {o.wt.name} ({o.wt.path})"
    how = "not committed yet" if repo.uncommitted(o, path) else "committed"
    if d.kind == "created":
        return f"{who} also created {path} ({how})"
    if d.kind == "deleted":
        return f"{who} deleted or renamed {path} ({how})"
    return f"{who} also changed {path}, {fmt([from_base(s, mine.hunks) for s in spans])} ({how}, numbered as in this worktree)"


def _list(repo: Repo, found: list[tuple]) -> str:
    more = f"; and {len(found) - MAX_LISTED} more" if len(found) > MAX_LISTED else ""
    return "; ".join(git.parallel(lambda f: _what(repo, *f), found[:MAX_LISTED])) + more


def _emit(event: dict, **fields) -> dict:
    return {"hookSpecificOutput": {"hookEventName": event["hook_event_name"], **fields}}


def _hold(event: dict, facts: str, again: str) -> dict:
    return _emit(event, permissionDecision="deny", permissionDecisionReason=(
        f"Conflict radar: {facts} It was held once so the overlap is known before the file is written; {again}"))


# --- events -----------------------------------------------------------------------------

def pre_file(event: dict, note: dict) -> dict | None:
    tool, ti = event["tool_name"], event.get("tool_input") or {}
    raw = ti.get(FILE_TOOLS[tool]) or ""
    if not os.path.isabs(raw):
        raw = os.path.join(event.get("cwd") or os.getcwd(), raw)
    repo = open_repo(os.path.dirname(raw))
    if not repo:
        return None
    full = os.path.join(os.path.realpath(os.path.dirname(raw)), os.path.basename(raw))
    path = os.path.relpath(full, repo.me.path)
    note.update(worktree=repo.me.name, path=path)
    if repo.ignored(path):
        return None
    repo.load_blobs(path)
    theirs = [(o, d) for o, d in zip(repo.others, git.parallel(lambda o: repo.their_diff(o, path), repo.others)) if d and d.hunks]
    if not theirs:
        return _unreadable(event, repo, note)
    spans = planned_spans(tool, ti, full)
    if not spans:
        return None

    held, repeat, nearby = [], [], []
    with session(event) as told:
        for o, d in theirs:
            mine = repo.my_diff(o, path)
            targets = [to_base(s, mine.hunks) if mine.hunks else s for s in spans]
            hit = [t for t in d.old_spans if any(touches(s, t) for s in targets)]
            memo = _memo(told, repo, o, path)
            known = [tuple(s) for s in memo["known"]]
            if not hit:
                if not memo["nearby"] and not known:
                    memo["nearby"] = True
                    nearby.append((o, path, d, mine, d.old_spans))
            elif all(covered(t, known) or any(covered(s, known) for s in targets if touches(s, t)) for t in hit):
                if memo["repeat"]:
                    memo["repeat"] = False
                    repeat.append((o, path, d, mine, hit))
            else:
                memo["known"], memo["repeat"] = merge_spans([*known, *hit]), True
                held.append((o, path, d, mine, hit))
    note["lines"] = fmt(spans)
    if held:
        note["decision"] = "hold"
        return _hold(event, f"{_list(repo, held)}. This edit changes {fmt(spans)}, on or next to those lines, "
                            "so merging the two branches would conflict there.", "the same edit sent again goes through.")
    if repeat:
        note["decision"] = "allow+facts"
        return _emit(event, additionalContext=f"Conflict radar: {_list(repo, repeat)}. This edit changed {fmt(spans)}, "
                                              "on or next to those lines, so the branches will conflict there when merged.")
    if nearby:
        note["decision"] = "allow+nearby"
        return _emit(event, additionalContext=f"Conflict radar: {_list(repo, nearby)}. This edit is on other lines, "
                                              "which git can merge.")
    return None


def _hash_lines(path: str) -> list[int] | None:
    ls = read_lines(path)
    return None if ls is None else [int.from_bytes(hashlib.blake2b(l, digest_size=8).digest()) for l in ls]


def _stamp(path: str) -> list | None:
    try:
        st = os.lstat(path)
        return [st.st_mtime_ns, st.st_size, st.st_ino]
    except OSError:
        return None


def pre_bash(event: dict, note: dict) -> dict | None:
    command = (event.get("tool_input") or {}).get("command") or ""
    if read_only(command):
        return None
    cwd = event.get("cwd") or os.getcwd()
    repo = open_repo(cwd)
    if not repo:
        return None
    note["worktree"] = repo.me.name
    contested: dict[str, list[Other]] = {}
    for o, paths in zip(repo.others, git.parallel(repo.their_paths, repo.others)):
        for p in paths:
            contested.setdefault(p, []).append(o)
    if not contested:
        return _unreadable(event, repo, note)

    guess = written_paths(command, os.path.realpath(cwd),
                          {os.path.join(repo.me.path, p): p for p in contested})
    held = []
    if guess:
        with session(event) as told:
            for path in guess:
                for o in contested[path]:
                    memo = _memo(told, repo, o, path)
                    if memo["known"] or memo.get("bash"):
                        continue
                    d = repo.their_diff(o, path)
                    if d and d.hunks:
                        memo["bash"] = True
                        held.append((o, path, d, repo.my_diff(o, path), d.old_spans))
    if held:
        note.update(decision="hold", path=guess[:MAX_LISTED])
        return _hold(event, f"{_list(repo, held)}. This command seems to write "
                            f"{'that file' if len(guess) == 1 else 'those files'}; which lines it would change is not known.",
                     "a command sent now goes through, and lines that land on the other change are reported.")

    budget, files = MAX_SNAPSHOT, {}
    for p in contested:
        full = os.path.join(repo.me.path, p)
        stamp = _stamp(full)
        budget -= stamp[1] if stamp else 0
        files[p] = {"stamp": stamp, "lines": _hash_lines(full) if budget > 0 else None}
    pending = _path("pending", _slug(event.get("session_id"), event.get("tool_use_id")) + ".json")
    _prune("pending")
    _write_json(pending, files)
    return _unreadable(event, repo, note)


def post_bash(event: dict, note: dict) -> dict | None:
    pending = _path("pending", _slug(event.get("session_id"), event.get("tool_use_id")) + ".json")
    if not os.path.exists(pending):
        return None
    before = _read_json(pending)
    os.unlink(pending)
    repo = open_repo(event.get("cwd") or os.getcwd())
    if not repo:
        return None
    note["worktree"] = repo.me.name
    changed: dict[str, list[Span]] = {}
    for p, was in before.items():
        full = os.path.join(repo.me.path, p)
        if _stamp(full) == was["stamp"]:
            continue
        now = _hash_lines(full)
        if was["stamp"] is None or was["lines"] is None or now is None:
            changed[p] = [(1, END)]
        else:
            spans = [a for _, a in changed_spans(was["lines"], now)]
            if spans:
                changed[p] = spans
    if not changed:
        return None

    def check(item):
        path, spans = item
        repo.load_blobs(path)
        out = []
        for o in repo.others:
            d = repo.their_diff(o, path)
            if not d or not d.hunks:
                continue
            mine = repo.my_diff(o, path)  # only what is still different from the merge base can conflict
            new = [h for h in mine.hunks if any(touches(h.new, s) for s in spans)]
            hit = [t for t in d.old_spans if any(touches(h.old, t) for h in new)]
            if hit:
                out.append((o, path, d, mine, hit, [h.new for h in new]))
        return out

    found = [f for fs in git.parallel(check, changed.items()) for f in fs]
    if not found:
        return None
    with session(event) as told:
        for o, path, _, _, hit, _ in found:
            memo = _memo(told, repo, o, path)
            memo["known"], memo["repeat"] = merge_spans([*(tuple(s) for s in memo["known"]), *hit]), False
    note.update(decision="report", path=sorted({f[1] for f in found})[:MAX_LISTED])
    facts = [f"{_what(repo, o, path, d, mine, hit)}, and the command changed {fmt(new)}"
             for o, path, d, mine, hit, new in found[:MAX_LISTED]]
    more = f" (and {len(found) - MAX_LISTED} more)" if len(found) > MAX_LISTED else ""
    return _emit(event, additionalContext=f"Conflict radar: {'; '.join(facts)}{more}. "
                                          "The branches will conflict there when merged.")


def _unreadable(event: dict, repo: Repo, note: dict) -> dict | None:
    """Unknown is never safe: say once per session which worktree could not be compared."""
    if not repo.unreadable:
        return None
    note["unreadable"] = sorted({n for n, _ in repo.unreadable})
    with session(event) as told:
        new = [(n, e) for n, e in dict(repo.unreadable).items() if n not in told.setdefault("unreadable", [])]
        told["unreadable"] += [n for n, _ in new]
    if not new:
        return None
    return _emit(event, additionalContext="Conflict radar: could not compare with "
                 + "; ".join(f"worktree {n} ({e})" for n, e in new[:MAX_LISTED]) + ". Overlaps with it are unknown.")


def session_start(event: dict, note: dict) -> dict | None:
    cwd = os.path.realpath(event.get("cwd") or os.getcwd())
    repo = open_repo(cwd)
    if not repo:
        return None
    from radar import briefing  # a whole scan: not loaded for the calls around every edit
    from radar.scan import scan
    report = scan(cwd)
    note.update(worktree=repo.me.name, open=sum(bool(w.files) and not w.finished for w in report.worktrees))
    heads = sorted({w.head for w in report.worktrees if w.head})
    r = git.run(["log", "--no-walk=unsorted", "--format=%H %ct", *heads], repo.me.path)
    commit = dict(l.split(" ") for l in r.out.splitlines()) if r.ok else {}
    active = {w.name: briefing.last_active(w, int(commit.get(w.head, 0))) for w in report.worktrees}
    text = briefing.text(report, repo.me.path, active)
    return _emit(event, additionalContext=text) if text else None


def handle(event: dict) -> dict | None:
    kind, tool = event.get("hook_event_name"), event.get("tool_name")
    if kind == "SessionStart":
        fn = session_start
    elif kind == "PreToolUse" and tool in FILE_TOOLS:
        fn = pre_file
    elif kind == "PreToolUse" and tool == "Bash":
        fn = pre_bash
    elif kind in ("PostToolUse", "PostToolUseFailure") and tool == "Bash":
        fn = post_bash
    else:
        return None
    start, note = time.monotonic(), {}
    out = fn(event, note)
    if note:  # empty: not a repo with several worktrees
        log({"session": event.get("session_id"), "event": kind, "tool": tool, "decision": "allow", **note,
             "ms": round((time.monotonic() - start) * 1000)})
    return out


def main(stdin=None, stdout=None) -> int:
    stdin, stdout = stdin or sys.stdin, stdout or sys.stdout
    event = {}
    try:
        event = json.loads(stdin.read())
        out = handle(event)
        if out:
            json.dump(out, stdout)
    except Exception as e:  # fail open, never silently
        with contextlib.suppress(Exception):
            text = re.sub(r"\s+", " ", f"{type(e).__name__}: {e}")[:300]
            log({"session": event.get("session_id"), "event": event.get("hook_event_name"), "decision": "error", "error": text})
            with session(event) as told:
                first, told["error"] = "error" not in told, text
            if first:
                json.dump({"systemMessage": f"radar hook failed and is not checking edits ({text}). "
                                            f"Log: {os.path.join(state_dir(), 'hook.jsonl')}"}, stdout)
    return 0
