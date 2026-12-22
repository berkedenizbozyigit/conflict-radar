import os
import unittest

from radar.shellwrites import read_only, written_paths

ROOT = "/nonexistent-radar/repo"
CAND = {f"{ROOT}/{p}": p for p in ("src/routes.ts", "package.json", "src/my file.ts")}


class Writes(unittest.TestCase):
    def check(self, cmd, expected, cwd=ROOT):
        self.assertEqual(sorted(written_paths(cmd, cwd, CAND)), sorted(expected), cmd)

    def test_commands_claude_really_sent(self):
        """Verbatim from the hook experiment, 2026-12-22."""
        for cmd in [
            "sed -i '' '52a\\\nrouter.post(\"/login\", (_req, res) => res.json({ ok: true }));\n' src/routes.ts && git diff; ls node_modules 2>&1 | head -3",
            "sed -i '' '44s|.*|router.get(\"/auth/44\", (_req, res) => res.json({ auth: 44, v: 2 }));|' src/routes.ts && git diff",
            "sed -i '' '/\"\\/auth\\/52\"/a\\\nrouter.post(\"/login\", (_req, res) => res.json({ ok: true }));\n' src/routes.ts && git diff; cat src/index.ts",
        ]:
            self.check(cmd, ["src/routes.ts"])
        for cmd in [
            "cat -n src/routes.ts; git status --short; git diff; ls; cat package.json; grep -rn \"login\" src",
            "cat src/routes.ts package.json; ls -a . src; grep -rn \"login\\|routes\" --include=*.ts . --exclude-dir=node_modules | head -30",
            "git diff main...agent/export -- src/routes.ts",
        ]:
            self.check(cmd, [])

    def test_reads(self):
        for cmd in ["sed -n 1,9p src/routes.ts", "cat src/routes.ts > /tmp/x", "cp src/routes.ts /tmp/x", "wc -l < src/routes.ts",
                    "cat src/routes.ts 2>&1", "sed -i s/a/b/ other.ts; cat src/routes.ts", "python3 -c 'print(open(\"src/routes.ts\").read())'"]:
            self.check(cmd, [])

    def test_writes(self):
        for cmd in ["echo x >> src/routes.ts", "echo x >src/routes.ts", "cat a | tee -a src/routes.ts", "cp /tmp/x src/routes.ts",
                    "FOO=1 sudo sed -Ei.bak s/a/b/ ./src/routes.ts", "cd src && perl -pi -e s/a/b/ routes.ts",
                    f"rm {ROOT}/src/routes.ts", "sed -i s/a/b/ src/r*.ts",
                    "python3 - <<'EOF'\nfrom pathlib import Path\np=Path('src/routes.ts'); p.write_text(p.read_text()+\"it's\")\nEOF",
                    "node -e \"require('fs').writeFileSync('src/routes.ts', '')\""]:
            self.check(cmd, ["src/routes.ts"])
        self.check("sed -i s/a/b/ 'src/my file.ts' package.json", ["src/my file.ts", "package.json"])
        self.check("sed -i s/a/b/ routes.ts", ["src/routes.ts"], cwd=os.path.join(ROOT, "src"))

    def test_read_only_is_strict(self):
        for cmd in ["cat -n src/routes.ts; git status --short; git diff; ls; grep -rn \"login\" src 2>&1 | head -3",
                    "git diff main...agent/export -- src/routes.ts", "sed -n '40,52p' f 2>/dev/null", "ls\npwd", "wc -l < f"]:
            self.assertTrue(read_only(cmd), cmd)
        for cmd in ["cat a > b", "cat a >> b", "ls && ./run.sh", "ls\n./run.sh", "echo $(rm f)", "echo `rm f`", "sed -i s/a/b/ f",
                    "sed -n 'w out' f", "sed -n 1p -i f", "git checkout -- f", "git diff --output=f", "X=1 make", "npm test",
                    "git -C x diff", "cat 'a", "find . -delete", "ls & rm f", "cat a &> b"]:
            self.assertFalse(read_only(cmd), cmd)


if __name__ == "__main__":
    unittest.main()
