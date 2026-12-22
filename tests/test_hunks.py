import os
import random
import subprocess
import tempfile
import unittest

from radar.hunks import Hunk, changed_spans, covered, fmt, from_base, parse_diff, to_base, touches


class Parse(unittest.TestCase):
    def test_kinds_and_spans(self):
        d = parse_diff("diff --git a/x b/x\n--- a/x\n+++ b/x\n@@ -40,13 +40,13 @@\n-a\n+b\n@@ -60,0 +61,2 @@\n+c\n+d\n"
                       "diff --git a/n b/n\nnew file mode 100644\n@@ -0,0 +1,3 @@\n+@@ -9 +9 @@\n"
                       "diff --git a/g b/g\ndeleted file mode 100644\n@@ -1,4 +0,0 @@\n")
        self.assertEqual(d["x"].hunks, [Hunk((40, 53), (40, 53)), Hunk((61, 61), (61, 63))])
        self.assertEqual((d["n"].kind, d["n"].hunks), ("created", [Hunk((1, 1), (1, 4))]))
        self.assertEqual((d["g"].kind, d["g"].old_spans), ("deleted", [(1, 5)]))

    def test_unicode_line_separators_do_not_split_lines(self):
        d = parse_diff("diff --git a/x b/x\n@@ -1 +1 @@\n-a\n+b\x0c@@ -7 +7 @@\u2028@@ -9 +9 @@\n")
        self.assertEqual(d["x"].old_spans, [(1, 2)])


class Mapping(unittest.TestCase):
    H = [Hunk((10, 12), (10, 15)), Hunk((20, 23), (23, 23))]  # +3 lines at 10, lines 20-22 deleted

    def test_to_base(self):
        for cur, base in [((5, 6), (5, 6)), ((12, 13), (10, 12)), ((15, 16), (12, 13)), ((23, 24), (23, 24)),
                          ((22, 23), (19, 20)), ((14, 16), (10, 13))]:
            self.assertEqual(to_base(cur, self.H), base, cur)

    def test_from_base(self):
        self.assertEqual(from_base((12, 13), self.H), (15, 16))
        self.assertEqual(from_base((11, 12), self.H), (10, 15))

    def test_changed_spans(self):
        a = list("abcdef")
        self.assertEqual(changed_spans(a, a), [])
        self.assertEqual(changed_spans(a, list("abcXdef")), [((4, 4), (4, 5))])
        self.assertEqual(changed_spans(a, list("aBcdeF")), [((2, 3), (2, 3)), ((6, 7), (6, 7))])

    def test_covered_and_fmt(self):
        self.assertTrue(covered((44, 45), [(40, 53)]))
        self.assertFalse(covered((52, 54), [(40, 53)]))
        self.assertEqual(fmt([(40, 53)]), "lines 40-52")
        self.assertEqual(fmt([(3, 4)]), "line 3")
        self.assertEqual(fmt([(53, 53)]), "line after 52")


class AgreesWithGit(unittest.TestCase):
    """touches() against the real thing: git merge-file on random single-block edits."""

    def test_random_pairs(self):
        rng = random.Random(7)
        base = [f"line {i}\n" for i in range(1, 13)]
        with tempfile.TemporaryDirectory() as d:
            def put(name, ls):
                p = os.path.join(d, name)
                with open(p, "w") as f:
                    f.writelines(ls)
                return p

            def edit(tag):
                s = rng.randint(1, 12)
                n, k = rng.choice([(0, 1), (0, 2), (1, 1), (2, 2), (3, 1), (1, 0), (2, 0)])
                e = min(s + n, 13)
                return (s, e), base[:s - 1] + [f"{tag} {i}\n" for i in range(k)] + base[e - 1:]

            seen = set()
            for _ in range(300):
                (sa, a), (sb, b) = edit("A"), edit("B")
                p = subprocess.run(["git", "merge-file", "-p", put("a", a), put("o", base), put("b", b)], capture_output=True)
                conflict = p.returncode != 0
                if a == base or b == base:
                    continue
                seen.add(conflict)
                self.assertGreaterEqual(touches(sa, sb), conflict, (sa, sb))  # never miss a real conflict
                if touches(sa, sb) and not conflict:
                    self.assertTrue(len(a) < len(base) and len(b) < len(base), (sa, sb))  # both only delete
            self.assertEqual(seen, {True, False})


if __name__ == "__main__":
    unittest.main()
