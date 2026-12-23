"""Line spans for `radar hook`: diff parsing, mapping between file versions, collisions. Pure.

A span is half-open and 1-based: [s, e). Replacing lines 40-52 is (40, 53); inserting after
line 52 is the empty span (53, 53). That keeps insertions and replacements apart, which
decides whether git can merge two neighbouring changes.
"""
import difflib
import re
from dataclasses import dataclass, field

Span = tuple[int, int]
END = 1 << 60  # "to the end of the file", for binary or unknown extents
MAX_DIFF_LINES = 4000  # bigger rewrites are treated as one block instead of diffed line by line

_HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


@dataclass(frozen=True)
class Hunk:
    old: Span
    new: Span


@dataclass
class FileDiff:
    kind: str = "changed"           # changed | created | deleted
    hunks: list[Hunk] = field(default_factory=list)
    patch: str = field(default="", repr=False)

    @property
    def old_spans(self) -> list[Span]:
        return [h.old for h in self.hunks]


def _span(start: str, count: str | None) -> Span:
    s, n = int(start), 1 if count is None else int(count)
    return (s + 1, s + 1) if n == 0 else (s, s + n)  # git names the line *before* an empty side


def _header_path(line: str) -> str | None:
    rest = line[len("diff --git "):]
    n = len(rest) - 5  # "a/" + P + " b/" + P
    if n <= 0 or n % 2:
        return None
    p = rest[2:2 + n // 2]
    return p if rest == f"a/{p} b/{p}" else None


def parse_diff(text: str) -> dict[str, FileDiff]:
    """`git -c core.quotePath=false diff -U0 --no-renames` -> path -> FileDiff."""
    out: dict[str, FileDiff] = {}
    cur = None
    for line in text.split("\n"):
        if line.startswith("diff --git "):
            path = _header_path(line)
            cur = out.setdefault(path, FileDiff()) if path else None
        elif cur is None:
            continue
        elif line.startswith("@@ "):
            m = _HUNK.match(line)
            if m:
                cur.hunks.append(Hunk(_span(m[1], m[2]), _span(m[3], m[4])))
        elif line.startswith("new file mode"):
            cur.kind = "created"
        elif line.startswith("deleted file mode"):
            cur.kind = "deleted"
        elif line.startswith("Binary files "):
            cur.hunks.append(Hunk((1, END), (1, END)))
    return out


def created(n_lines: int) -> FileDiff:
    """An untracked file, which git diff does not show."""
    return FileDiff("created", [Hunk((1, 1), (1, n_lines + 1))])


def touches(a: Span, b: Span) -> bool:
    """Would git call these two changes a conflict? Overlapping or directly adjacent: yes."""
    return a[0] <= b[1] and b[0] <= a[1]


def _map(span: Span, pairs: list[tuple[Span, Span]]) -> Span:
    """Map a span through (from, to) hunks. Lines inside a hunk have no finer mapping: its whole block."""
    s, e = lo, hi = span
    for (fs, fe), (ts, te) in pairs:
        if fe <= s:
            lo = s + te - fe
        elif fs < s:
            lo = ts
        if fs < e:
            hi = te if e < fe else e + te - fe
    return (min(lo, hi), max(lo, hi))


def to_base(span: Span, hunks: list[Hunk]) -> Span:
    return _map(span, [(h.new, h.old) for h in hunks])


def from_base(span: Span, hunks: list[Hunk]) -> Span:
    return _map(span, [(h.old, h.new) for h in hunks])


def changed_spans(before: list, after: list) -> list[tuple[Span, Span]]:
    """(span in before, span in after) for every changed block between two line lists."""
    lo, a, b = 0, len(before), len(after)
    while lo < min(a, b) and before[lo] == after[lo]:
        lo += 1
    while a > lo and b > lo and before[a - 1] == after[b - 1]:
        a, b = a - 1, b - 1
    if a == lo and b == lo:
        return []
    if a == lo or b == lo or (a - lo) + (b - lo) > MAX_DIFF_LINES:
        return [((lo + 1, a + 1), (lo + 1, b + 1))]
    ops = difflib.SequenceMatcher(None, before[lo:a], after[lo:b], autojunk=False).get_opcodes()
    return [((lo + i1 + 1, lo + i2 + 1), (lo + j1 + 1, lo + j2 + 1)) for tag, i1, i2, j1, j2 in ops if tag != "equal"]


def merge_spans(spans: list[Span]) -> list[Span]:
    out: list[Span] = []
    for s, e in sorted(spans):
        if out and s <= out[-1][1]:
            out[-1] = (out[-1][0], max(e, out[-1][1]))
        else:
            out.append((s, e))
    return out


def covered(span: Span, by: list[Span]) -> bool:
    return any(s <= span[0] and span[1] <= e for s, e in by)


def fmt(spans: list[Span], limit: int = 5) -> str:
    """'lines 40-52, 60' for people and agents."""
    spans = merge_spans(spans)
    if any(e >= END for _, e in spans):
        return "the whole file"
    parts = [f"after {s - 1}" if s == e else str(s) if e - s == 1 else f"{s}-{e - 1}" for s, e in spans]
    more = f" and {len(parts) - limit} more blocks" if len(parts) > limit else ""
    word = "line" if len(spans) == 1 and spans[0][1] - spans[0][0] <= 1 else "lines"
    return f"{word} {', '.join(parts[:limit])}{more}"
