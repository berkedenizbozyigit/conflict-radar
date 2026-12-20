import unittest

from radar.ranges import fmt_ranges, overlaps, parse_hunk_header, parse_unified_zero


class HunkHeader(unittest.TestCase):
    def test_count(self):
        self.assertEqual(parse_hunk_header("@@ -40,13 +40,13 @@ router.get"), (40, 52))

    def test_single_line(self):
        self.assertEqual(parse_hunk_header("@@ -3 +3 @@"), (3, 3))

    def test_pure_insertion(self):
        self.assertEqual(parse_hunk_header("@@ -5,0 +6,2 @@"), (5, 5))

    def test_new_file(self):
        self.assertEqual(parse_hunk_header("@@ -0,0 +1,3 @@"), (0, 0))

    def test_malformed(self):
        with self.assertRaises(ValueError):
            parse_hunk_header("@@ nonsense @@")


SAMPLE = """\
diff --git a/src/routes.ts b/src/routes.ts
index 1111111..2222222 100644
--- a/src/routes.ts
+++ b/src/routes.ts
@@ -40,13 +40,13 @@ router.get("/r39")
-a
+b
@@ -58 +58 @@
--- looks like a header but is a removed line
+d
diff --git a/my file.txt b/my file.txt
new file mode 100644
index 0000000..3333333
--- /dev/null
+++ b/my file.txt
@@ -0,0 +1,2 @@
+x
+y
diff --git a/old.txt b/old.txt
deleted file mode 100644
index 4444444..0000000
--- a/old.txt
+++ /dev/null
@@ -1,3 +0,0 @@
-x
diff --git a/logo.bin b/logo.bin
index 5555555..6666666 100644
Binary files a/logo.bin and b/logo.bin differ
diff --git a/run.sh b/run.sh
old mode 100644
new mode 100755
"""


class UnifiedZero(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(
            parse_unified_zero(SAMPLE),
            {
                "src/routes.ts": [(40, 52), (58, 58)],
                "my file.txt": [(0, 0)],
                "old.txt": [(1, 3)],
                "logo.bin": None,
                "run.sh": [],
            },
        )

    def test_empty(self):
        self.assertEqual(parse_unified_zero(""), {})

    def test_renames_are_keyed_by_old_path(self):
        text = (
            "diff --git a/src/old.ts b/src/new.ts\n"
            "similarity index 95%\n"
            "rename from src/old.ts\n"
            "rename to src/new.ts\n"
            "index 1111111..2222222 100644\n"
            "--- a/src/old.ts\n"
            "+++ b/src/new.ts\n"
            "@@ -10 +10 @@\n"
            "-line 10\n"
            "+edited\n"
            "diff --git a/a.ts b/b.ts\n"
            "similarity index 100%\n"
            "rename from a.ts\n"
            "rename to b.ts\n"
        )
        self.assertEqual(parse_unified_zero(text), {"src/old.ts": [(10, 10)], "a.ts": []})


class Overlaps(unittest.TestCase):
    def test_same(self):
        self.assertEqual(overlaps([(40, 52)], [(40, 52)]), [(40, 52)])

    def test_disjoint(self):
        self.assertEqual(overlaps([(3, 3)], [(16, 16)]), [])

    def test_partial(self):
        self.assertEqual(overlaps([(1, 10)], [(5, 20)]), [(5, 10)])

    def test_adjacent_counts(self):
        self.assertEqual(overlaps([(3, 3)], [(4, 4)]), [(3, 4)])

    def test_both_new_file(self):
        self.assertEqual(overlaps([(0, 0)], [(0, 0)]), [(0, 0)])

    def test_many(self):
        self.assertEqual(overlaps([(1, 2), (10, 12)], [(11, 11)]), [(11, 11)])


class Format(unittest.TestCase):
    def test_fmt(self):
        self.assertEqual(fmt_ranges([(40, 52)]), "40-52")
        self.assertEqual(fmt_ranges([(3, 3)]), "3")
        self.assertEqual(fmt_ranges([(1, 2), (7, 7)]), "1-2, 7")


if __name__ == "__main__":
    unittest.main()
