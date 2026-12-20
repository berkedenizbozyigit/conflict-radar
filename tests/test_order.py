import unittest

from builders import CLEAN, conflict, wt
from radar.classify import classify_pair
from radar.order import merge_order


class Order(unittest.TestCase):
    def test_fewest_conflicts_then_smallest_diff(self):
        x = wt("x", {"f": [(1, 10)]})   # 20 diff lines
        y = wt("y", {"f": [(1, 2)]})    # 4 diff lines
        z = wt("z", {"g": [(1, 1)]})    # no conflicts
        pairs = [classify_pair(x, y, conflict("f")), classify_pair(x, z, CLEAN), classify_pair(y, z, CLEAN)]
        order = merge_order([x, y, z], pairs)
        self.assertEqual([o.name for o in order], ["z", "y", "x"])
        self.assertEqual([o.rank for o in order], [1, 2, 3])
        self.assertEqual(order[2].blocked_by, [("y", ["f"])])
        self.assertEqual((order[2].conflicts, order[2].diff_lines), (1, 20))

    def test_tie_is_broken_by_name(self):
        b = wt("b", {"f": [(1, 1)]})
        a = wt("a", {"f": [(1, 1)]})
        order = merge_order([b, a], [classify_pair(b, a, conflict("f"))])
        self.assertEqual([o.name for o in order], ["a", "b"])

    def test_unknown_worktree_goes_last(self):
        a = wt("a", {"f": [(1, 1)]})
        u = wt("aa", status="unknown", error="gone")
        order = merge_order([u, a], [classify_pair(u, a, CLEAN)])
        self.assertEqual([o.name for o in order], ["a", "aa"])


if __name__ == "__main__":
    unittest.main()
