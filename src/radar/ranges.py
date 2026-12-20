"""Line ranges from `git diff -U0`, in merge-base coordinates. Pure functions."""
import re

from radar.model import Range

_HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+\d+(?:,\d+)? @@")


def parse_hunk_header(line: str) -> Range:
    m = _HUNK.match(line)
    if not m:
        raise ValueError(f"not a hunk header: {line!r}")
    start, count = int(m[1]), int(m[2]) if m[2] is not None else 1
    return (start, start) if count == 0 else (start, start + count - 1)


def _header_path(line: str) -> str | None:
    """'diff --git a/P b/P' -> P. Without renames both sides are equal, which also handles spaces."""
    rest = line[len("diff --git "):]
    n = len(rest) - 5  # "a/" + P + " b/" + P
    if n <= 0 or n % 2:
        return None
    p = rest[2:2 + n // 2]
    return p if rest == f"a/{p} b/{p}" else None  # quoted/odd paths -> None (no line info)


def parse_unified_zero(text: str) -> dict[str, list[Range] | None]:
    """path -> ranges; None for binary. Only section headers and @@ lines are read,
    so content lines (always prefixed with +, - or space) can never be mistaken for headers."""
    out: dict[str, list[Range] | None] = {}
    path = None
    for line in text.splitlines():
        if line.startswith("diff --git "):
            path = _header_path(line)  # None for renames (a/ != b/); "rename from" names them
            if path is not None:
                out[path] = []
        elif path is None and line.startswith("rename from "):
            path = line[len("rename from "):]  # renames keyed by old path: hunks are in old coordinates
            out[path] = []
        elif path is None:
            continue
        elif line.startswith("@@ "):
            if out[path] is not None:
                out[path].append(parse_hunk_header(line))
        elif line.startswith("Binary files "):
            out[path] = None
    return out


def overlaps(a: list[Range], b: list[Range]) -> list[Range]:
    """Intersections of a and b; ranges that only touch (gap of 0) count, reported as the seam."""
    out = []
    for s1, e1 in a:
        for s2, e2 in b:
            lo, hi = max(s1, s2), min(e1, e2)
            if lo <= hi:
                out.append((lo, hi))
            elif lo - hi == 1:
                out.append((hi, lo))
    return sorted(set(out))


def fmt_ranges(ranges: list[Range] | None) -> str:
    if ranges is None:
        return "binary"
    if not ranges:
        return "none"  # e.g. a pure rename or mode change
    return ", ".join(str(s) if s == e else f"{s}-{e}" for s, e in ranges)
