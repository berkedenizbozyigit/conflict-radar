import unittest

from builders import CLEAN, conflict, wt
from radar.classify import aggregate_files, classify_pair
from radar.model import FileChange, MergeResult, worst


class Worst(unittest.TestCase):
    def test_order(self):
        self.assertEqual(worst(["safe", "risk"]), "risk")
        self.assertEqual(worst(["risk", "unknown"]), "unknown")
        self.assertEqual(worst(["unknown", "conflict"]), "conflict")
        self.assertEqual(worst([]), "safe")


class Pair(unittest.TestCase):
    def test_conflict(self):
        a = wt("agent/auth", {"src/routes.ts": [(40, 52)]})
        b = wt("agent/export", {"src/routes.ts": [(40, 52)]})
        p = classify_pair(a, b, conflict("src/routes.ts"))
        self.assertEqual(p.merge, "conflict")
        [f] = p.files
        self.assertEqual((f.status, f.overlap), ("conflict", [(40, 52)]))
        self.assertEqual(f.reason, "lines 40-52 overlap; merge-tree CONFLICT (contents)")

    def test_shared_clean_is_risk(self):
        a = wt("agent/auth", {"package.json": [(3, 3)]})
        b = wt("agent/export", {"package.json": [(16, 16)]})
        [f] = classify_pair(a, b, CLEAN).files
        self.assertEqual((f.status, f.overlap), ("risk", []))
        self.assertEqual(f.reason, "lines 3 vs 16; merged cleanly")

    def test_single_side_is_safe(self):
        a = wt("a", {"x.ts": [(1, 1)]})
        b = wt("b", {"y.ts": [(1, 1)]})
        p = classify_pair(a, b, CLEAN)
        self.assertEqual(p.files, [])
        files = {f.path: f for f in aggregate_files([a, b], [p])}
        self.assertEqual((files["x.ts"].status, files["x.ts"].reason), ("safe", "only a"))
        self.assertEqual(files["y.ts"].status, "safe")

    def test_merge_error_is_unknown(self):
        a = wt("a", {"x.ts": [(1, 1)]})
        b = wt("b", {"x.ts": [(9, 9)]})
        [f] = classify_pair(a, b, MergeResult("unknown", {}, "fatal: x")).files
        self.assertEqual(f.status, "unknown")
        self.assertIn("fatal: x", f.reason)

    def test_unknown_worktree_is_never_safe(self):
        a = wt("a", {"x.ts": [(1, 1)]})
        b = wt("b", status="unknown", error="worktree path missing")
        p = classify_pair(a, b, CLEAN)
        self.assertEqual(p.merge, "unknown")
        [f] = p.files
        self.assertEqual(f.status, "unknown")
        [agg] = aggregate_files([a, b], [p])
        self.assertEqual(agg.status, "unknown")
        self.assertEqual(agg.worktrees, ["a", "b"])

    def test_untracked_shared_is_risk(self):
        a = wt("a", {"notes.md": [(0, 0)]}, sources={"notes.md": "untracked"})
        b = wt("b", {"notes.md": [(0, 0)]}, sources={"notes.md": "untracked"})
        [f] = classify_pair(a, b, CLEAN).files
        self.assertEqual(f.status, "risk")
        self.assertIn("untracked", f.reason)

    def test_unreadable_file_is_unknown(self):
        a = wt("a", {"n.md": [(0, 0)]})
        a.files["n.md"] = FileChange("n.md", "A", "untracked", None, error="permission denied")
        b = wt("b", {"n.md": [(1, 1)]})
        [f] = classify_pair(a, b, CLEAN).files
        self.assertEqual(f.status, "unknown")

    def test_single_side_unreadable_is_unknown(self):
        a = wt("a")
        a.files["big.bin"] = FileChange("big.bin", "A", "untracked", None, error="too large")
        b = wt("b", {"x": [(1, 1)]})
        files = {f.path: f for f in aggregate_files([a, b], [classify_pair(a, b, CLEAN)])}
        self.assertEqual(files["big.bin"].status, "unknown")
        self.assertIn("too large", files["big.bin"].reason)

    def test_different_merge_bases_flag_ranges(self):
        a = wt("a", {"x": [(1, 1)]}, mb="m1")
        b = wt("b", {"x": [(9, 9)]}, mb="m2")
        self.assertTrue(classify_pair(a, b, CLEAN).ranges_approx)
        self.assertFalse(classify_pair(a, wt("c", {"x": [(5, 5)]}, mb="m1"), CLEAN).ranges_approx)


class Aggregate(unittest.TestCase):
    def test_worst_across_pairs(self):
        a = wt("a", {"f": [(1, 1)]})
        b = wt("b", {"f": [(9, 9)]})
        c = wt("c", {"f": [(1, 1)]})
        pairs = [classify_pair(a, b, CLEAN), classify_pair(a, c, conflict("f")), classify_pair(b, c, CLEAN)]
        [f] = aggregate_files([a, b, c], pairs)
        self.assertEqual(f.status, "conflict")
        self.assertEqual(f.worktrees, ["a", "b", "c"])


if __name__ == "__main__":
    unittest.main()
