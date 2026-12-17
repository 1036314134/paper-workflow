"""Check scaffold behavior on synthetic paths without touching any user checkout."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import init_workspace as init


class WorkspaceTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.parent = Path(temp.name).resolve()
        self.root = self.parent / "new research"
        self.args = ["owner/private", "Demo", "https://github.com/owner/Demo.git", "papers/demo", "Demo"]
        self.cfg = init.configuration(*self.args)

    def test_preview_and_create(self):
        preview = init.seed(self.root, self.cfg)
        self.assertFalse(self.root.exists())
        actual = init.seed(self.root, self.cfg, True)
        self.assertEqual(preview["files"], actual["files"])
        self.assertIn("papers/README.md", actual["files"])
        self.assertFalse((self.root / ".git").exists())
        self.assertFalse((self.root / "Demo").exists())
        for rel in ("working", "papers/demo/working", "papers/demo/poster/working",
                    "papers/demo/poster/exports", "papers/demo/review", "papers/demo/submissions"):
            self.assertTrue((self.root / rel).is_dir(), rel)
        self.assertFalse((self.root / "work").exists())
        for rel in init.TOOLS:
            self.assertEqual((self.root / rel).read_bytes(), (init.ASSETS / rel).read_bytes())
        for script in ("scripts/archive.py", "scripts/restore.py"):
            subprocess.run([sys.executable, "-I", "-B", script, "--help"], cwd=self.root,
                           capture_output=True, check=True)
        result = subprocess.run([sys.executable, "-I", "-B", "scripts/archive.py", "status", "--quick"],
                                cwd=self.root, capture_output=True, check=True)
        self.assertIn(b"not initialized", result.stdout)
        result = subprocess.run([sys.executable, "-I", "-B", "scripts/restore.py", "--mode", "research"],
                                cwd=self.root, capture_output=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(b"adapter", result.stderr)
        with self.assertRaises(ValueError):
            init.seed(self.root, self.cfg, True)

    def test_isolated_cli_preview(self):
        subprocess.run([sys.executable, "-I", "-B", init.__file__, "--workspace", self.root,
                        "--repository", self.args[0], "--code-repo", self.args[1],
                        "--code-url", self.args[2], "--paper-repo", self.args[3],
                        "--prefix", self.args[4]], cwd=self.parent, check=True, capture_output=True)
        self.assertFalse(self.root.exists())

    def test_nonempty_or_ancestor(self):
        self.root.mkdir()
        path = self.root / "README.md"
        path.write_bytes(b"preserve")
        with self.assertRaises(ValueError):
            init.seed(self.root, self.cfg, True)
        self.assertEqual(path.read_bytes(), b"preserve")
        (self.parent / ".git").mkdir()
        with self.assertRaises(ValueError):
            init.seed(self.parent / "other", self.cfg, True)
        self.assertFalse((self.parent / "other").exists())

    def test_invalid_coordinates(self):
        for pos, replacement in [(0, "owner/demo"), (0, "bad/../repo"), (0, "repo"), (1, "papers"),
                                 (1, "archive"), (1, "working"), (1, "work"), (1, "a/b"),
                                 (2, "https://x@y.example/o/code.git"),
                                 (2, "https://github.com/a/../repo.git"), (3, "papers/../code"),
                                 (3, "papers/a/b"), (3, "code"), (4, "CON")]:
            args = self.args.copy()
            args[pos] = replacement
            with self.subTest(replacement=replacement), self.assertRaises(ValueError):
                init.configuration(*args)

    def test_existing_code_remains_untouched(self):
        code = self.root / "Demo"
        (code / ".git").mkdir(parents=True)
        path = code / "README.md"
        path.write_bytes(b"existing repository")
        init.seed(self.root, self.cfg, True)
        self.assertEqual(path.read_bytes(), b"existing repository")
        self.assertEqual({p.name for p in code.iterdir()}, {".git", "README.md"})
        self.assertFalse((self.root / ".gitmodules").exists())

    def test_privacy_patterns(self):
        for folder in ("paper", "papers/demo", "manuscript"):
            workspace = self.parent / folder.replace("/", "-")
            cfg = init.configuration(*self.args[:3], folder, "Demo")
            init.seed(workspace, cfg, True)
            # A minimal empty Git administrative directory suffices for check-ignore.
            meta = workspace / ".git"
            for sub in ("objects", "refs"):
                (meta / sub).mkdir(parents=True)
            (meta / "HEAD").write_text("ref: refs/heads/main\n", encoding="ascii")
            private = ["working/archive-build/pack", "archive/inbox/x.docx", "archive/local.txt",
                       "experiments/runs/new/metrics.csv", "experiments/derived/new/weights.npy",
                       f"{folder}/other.tex", f"{folder}/main.pdf", f"{folder}/x.docx", f"{folder}/working/tmp.tex",
                       f"{folder}/figures/preview.png", ".env", "scripts/recovery/key.pem"]
            sources = ["archive/workspace.json", "archive/snapshots/v1.json.gz",
                       "archive/paper/research.json", "archive/paper/working/input.json",
                       "experiments/derived/new/metrics.csv", f"{folder}/main.tex",
                       f"{folder}/figures/test.eps", f"{folder}/figures/test.pptx", ".gitmodules", *init.TOOLS]
            output = subprocess.run(["git", "-C", str(workspace), "check-ignore", "--no-index", "--stdin", "-z"],
                                    input=("\0".join(private + sources) + "\0").encode(),
                                    capture_output=True, check=True)
            self.assertEqual(set(output.stdout.decode().rstrip("\0").split("\0")), set(private))


if __name__ == "__main__":
    unittest.main()
