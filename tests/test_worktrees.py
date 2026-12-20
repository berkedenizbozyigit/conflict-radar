import os
import sys
import tempfile
import unittest

from radar.worktrees import parse_porcelain_z

PORCELAIN = "\0".join([
    "worktree /repo", "HEAD aaaaaaaaaa", "branch refs/heads/main", "",
    "worktree /repo/.worktrees/a", "HEAD bbbbbbbbbb", "branch refs/heads/agent/a", "locked", "",
    "worktree /repo/.worktrees/d", "HEAD cccccccccc", "detached", "",
    "worktree /repo/.worktrees/gone", "HEAD dddddddddd", "branch refs/heads/agent/gone",
    "prunable gitdir file points to non-existent location", "",
    "worktree /bare.git", "bare", "",
]) + "\0"


class Porcelain(unittest.TestCase):
    def test_records(self):
        wts = parse_porcelain_z(PORCELAIN)
        self.assertEqual(len(wts), 5)
        main, a, d, gone, bare = wts
        self.assertEqual((main.branch, main.name, main.head), ("main", "main", "aaaaaaaaaa"))
        self.assertEqual((a.branch, a.locked), ("agent/a", True))
        self.assertTrue(d.detached)
        self.assertIsNone(d.branch)
        self.assertEqual(d.name, "detached@ccccccc")
        self.assertIn("non-existent", gone.prunable)
        self.assertTrue(bare.bare)
        self.assertIsNone(main.prunable)

    def test_realpath(self):
        with tempfile.TemporaryDirectory() as td:
            real = os.path.join(td, "real")
            link = os.path.join(td, "link")
            os.mkdir(real)
            os.symlink(real, link)
            [w] = parse_porcelain_z(f"worktree {link}\0HEAD a\0detached\0\0")
            self.assertEqual(w.path, os.path.realpath(real))

    @unittest.skipUnless(sys.platform == "darwin", "macOS /tmp symlink")
    def test_macos_tmp(self):
        [w] = parse_porcelain_z("worktree /tmp\0HEAD a\0detached\0\0")
        self.assertEqual(w.path, "/private/tmp")


if __name__ == "__main__":
    unittest.main()
