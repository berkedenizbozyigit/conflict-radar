"""Which files is a shell command about to write? A best guess, made before it runs.

`read_only` is strict (an allowlist): a command it accepts is not checked at all.
`written_paths` is only used to hold a command once; what it really changed is checked afterwards, so a miss
here (variables, scripts, formatters) is late, not lost.
"""
import fnmatch
import os
import re
import shlex

_ASSIGN = re.compile(r"^[A-Za-z_]\w*=")
_WRAPPERS = {"sudo", "command", "env", "time", "nohup", "exec"}
_INPLACE = {
    "sed": re.compile(r"^-[A-Za-z]*i|^--in-place"), "gsed": re.compile(r"^-[A-Za-z]*i|^--in-place"),
    "perl": re.compile(r"^-[A-Za-z0-9]*i"), "ruby": re.compile(r"^-[A-Za-z]*i"),
}
_ALL_ARGS = {"tee", "mv", "rm", "truncate", "patch", "ed", "ex"}
_LAST_ARG = {"cp", "install", "ln"}
_INTERPRETER = re.compile(r"^(?:python[\d.]*|node|bun|deno|ruby|perl|uv)$")
_SCRIPT_WRITE = re.compile(r"write_text|write_bytes|writeFile|appendFile|File\.write|open\([^)]*,\s*(?:mode\s*=\s*)?['\"][^'\"]*[wax+]")

_READERS = {"cat", "head", "tail", "ls", "pwd", "wc", "grep", "egrep", "fgrep", "rg", "echo", "printf", "true", "which",
            "stat", "file", "du", "df", "diff", "cmp", "cut", "tr", "nl", "jq", "basename", "dirname", "realpath", "sleep", "cd"}
_GIT_READERS = {"diff", "log", "show", "status", "rev-parse", "ls-files", "blame", "grep", "merge-base", "describe"}
_SED_PRINT = re.compile(r"^[\d,$ ]+p$")


def _tokens(command: str) -> list[str]:
    lex = shlex.shlex(command, posix=True, punctuation_chars=";|&<>()\n")
    lex.whitespace, lex.whitespace_split, lex.commenters = " \t\r", True, ""
    return list(lex)


def _is_op(tok: str) -> bool:
    return bool(tok) and all(c in ";|&<>()\n" for c in tok)


def written_paths(command: str, cwd: str, candidates: dict[str, str]) -> list[str]:
    """`candidates` maps absolute path -> repo path; returns the repo paths the command seems to write."""
    hits: dict[str, None] = {}

    def add(token: str, base: str) -> None:
        path = os.path.normpath(os.path.join(base, os.path.expanduser(token)))
        path = os.path.join(os.path.realpath(os.path.dirname(path)), os.path.basename(path))
        if any(c in token for c in "*?["):
            hits.update({rel: None for p, rel in candidates.items() if fnmatch.fnmatchcase(p, path)})
        elif path in candidates:
            hits[candidates[path]] = None

    try:
        tokens = _tokens(command)
    except ValueError:  # unbalanced quotes, usually a heredoc: only the script check below applies
        tokens = []

    argv: list[str] = []
    redirect = False
    for tok in [*tokens, "\n"]:
        if _is_op(tok):
            if "<" in tok or ">" in tok:
                redirect = ">" in tok and not tok.endswith("&")  # 2>&1 is not a file
                continue
            cwd = _command(argv, cwd, add)
            argv, redirect = [], False
        elif redirect:
            add(tok, cwd)
            redirect = False
        else:
            argv.append(tok)

    names = {os.path.basename(t) for t in tokens} or set(re.findall(r"[\w.]+", command))
    if any(map(_INTERPRETER.match, names)) and _SCRIPT_WRITE.search(command):
        hits.update({rel: None for p, rel in candidates.items() if rel in command or p in command})
    return list(hits)


def _command(argv: list[str], cwd: str, add) -> str:
    """Record what one simple command writes; returns the cwd for the next one."""
    while argv and (_ASSIGN.match(argv[0]) or argv[0] in _WRAPPERS):
        argv = argv[1:]
    if not argv:
        return cwd
    name, args = os.path.basename(argv[0]), argv[1:]
    if name == "cd" and args:
        return os.path.realpath(os.path.join(cwd, os.path.expanduser(args[-1])))
    if name in _INPLACE and any(_INPLACE[name].match(a) for a in args) or name in _ALL_ARGS:
        targets = args
    elif name in _LAST_ARG:
        targets = args[-1:]
    else:
        targets = []
    for a in targets:
        add(a, cwd)
    return cwd


def read_only(command: str) -> bool:
    if "`" in command or "$(" in command or "<(" in command:
        return False
    try:
        tokens = _tokens(command)
    except ValueError:
        return False
    argv: list[str] = []
    for i, tok in enumerate([*tokens, "\n"]):
        if not _is_op(tok):
            argv.append(tok)
        elif ">" in tok:
            if not (tok.endswith("&") or tokens[i + 1:i + 2] == ["/dev/null"]):
                return False
        elif "<" not in tok:
            if argv and not _reads(argv):
                return False
            argv = []
    return True


def _reads(argv: list[str]) -> bool:
    name, args = argv[0], argv[1:]
    if name == "git":
        return bool(args) and args[0] in _GIT_READERS and not any(a.startswith("--output") for a in args)
    if name == "sed":
        return len(args) >= 2 and args[0] == "-n" and bool(_SED_PRINT.match(args[1])) and not any(a.startswith("-") for a in args[2:])
    return name in _READERS and not (name == "rg" and any(a.startswith("--pre") for a in args))
