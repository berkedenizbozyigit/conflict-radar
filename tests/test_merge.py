import unittest

from radar.merge import parse_merge_tree

# Real `git merge-tree --write-tree --name-only -z agent/auth agent/export` output on the demo.
DEMO_OUT = (
    "af5c8b2674e9ae1e534d414fdf615ca4b6a02943\0src/routes.ts\0\0"
    "1\0package.json\0Auto-merging\0Auto-merging package.json\n\0"
    "1\0src/routes.ts\0Auto-merging\0Auto-merging src/routes.ts\n\0"
    "1\0src/routes.ts\0CONFLICT (contents)\0CONFLICT (content): Merge conflict in src/routes.ts\n\0"
)


class ParseMergeTree(unittest.TestCase):
    def test_conflict(self):
        r = parse_merge_tree(1, DEMO_OUT)
        self.assertEqual(r.status, "conflict")
        self.assertEqual(r.conflicts, {"src/routes.ts": "CONFLICT (contents)"})

    def test_clean_with_messages(self):
        r = parse_merge_tree(0, "abc\0\0" "1\0x\0Auto-merging\0Auto-merging x\n\0")
        self.assertEqual((r.status, r.conflicts), ("clean", {}))

    def test_clean_bare_tree(self):
        self.assertEqual(parse_merge_tree(0, "abc\0").status, "clean")

    def test_error_is_unknown(self):
        r = parse_merge_tree(128, "", "fatal: bad revision\n")
        self.assertEqual(r.status, "unknown")
        self.assertEqual(r.error, "fatal: bad revision")

    def test_malformed_messages_keep_conflict(self):
        r = parse_merge_tree(1, "t\0a.txt\0\0garbage")
        self.assertEqual(r.conflicts, {"a.txt": "CONFLICT"})

    def test_conflict_without_paths_is_unknown(self):
        self.assertEqual(parse_merge_tree(1, "t\0\0").status, "unknown")


if __name__ == "__main__":
    unittest.main()
