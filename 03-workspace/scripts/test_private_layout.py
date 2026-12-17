"""Offline private layout checks. Fixtures use empty local indexes, no commits."""
from pathlib import Path
from subprocess import CompletedProcess
import tempfile
import unittest
from unittest.mock import patch

import audit_workspace_layout as audit


class PrivateLayout(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="layout-")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.paper = self.root / "papers" / "venue"
        self.paper.mkdir(parents=True)
        self.code = self.root / "demo"
        self.code.mkdir()
        self.run_git(self.root, "init", "-q")

    @staticmethod
    def run_git(repo, *args):
        return audit.stdout(audit.git(repo, *args))

    def test_gitfile_and_pin(self):
        meta = self.root / ".git" / "modules" / "demo"
        meta.parent.mkdir()
        self.run_git(self.code, "init", "-q", "--separate-git-dir", str(meta))
        def point_at(path):
            # The Windows Git client creates a hidden marker. Open it in place.
            with (self.code / ".git").open("r+b") as stream:
                stream.write(f"gitdir: {path}\n".encode())
                stream.truncate()

        point_at("../.git/modules/demo")
        url = "https://github.com/example/demo.git"
        self.run_git(self.code, "remote", "add", "origin", url)
        (self.root / ".gitmodules").write_text(
            f'[submodule "demo"]\n\tpath = demo\n\turl = {url}\n', encoding="utf-8")
        self.run_git(self.root, "add", "--", ".gitmodules")
        oid = "1" * 40
        self.run_git(self.root, "update-index", "--add", "--cacheinfo", "160000", oid, "demo")
        original = audit.git

        # Only the object lookup is simulated. The gitfile, Git roots, URL, index,
        # staged pin and on-disk checks all use the real Git client.
        def with_head(repo, *args, **kwargs):
            if repo == self.code and args == ("rev-parse", "--verify", "HEAD^{commit}"):
                return CompletedProcess(args, 0, stdout=(oid + "\n").encode(), stderr=b"")
            return original(repo, *args, **kwargs)

        with patch.object(audit, "git", side_effect=with_head):
            self.assertEqual(audit.private_code_repo(self.root), self.code)
            self.assertFalse(audit.disk_violations(self.code))
            self.run_git(self.root, "update-index", "--cacheinfo", "160000", "2" * 40, "demo")
            with self.assertRaisesRegex(audit.AuditError, "does not match"):
                audit.private_code_repo(self.root)
        point_at("../.git")
        with self.assertRaisesRegex(audit.AuditError, "gitfile"):
            audit.module_metadata(self.root, self.code)

    def test_module_url_and_keys(self):
        prefix = "submodule.demo.path\ndemo\0submodule.demo.url\n"
        valid = "https://github.com/example/demo.git"
        self.assertEqual(audit.checked_module(prefix + valid, "demo"), valid)
        for suffix in ("https://unsafe@example.invalid/demo.git", valid + "?unsafe",
                       "file:///unsafe", valid + "\0submodule.demo.update\nunsafe"):
            with self.assertRaises(audit.AuditError) as raised:
                audit.checked_module(prefix + suffix, "demo")
            self.assertNotIn("unsafe", str(raised.exception))

    def test_release_checks_one_readme(self):
        self.run_git(self.code, "init", "-q")
        manual = "python examples/quickstart.py\npython scripts/run.py\n"
        for rel, text in (("README.md", manual), (".gitignore", "*.local.*\n"),
                          ("scripts/run.py", "pass\n"), ("examples/quickstart.py", "pass\n")):
            path = self.code / rel
            path.parent.mkdir(exist_ok=True)
            path.write_text(text, encoding="utf-8")
        self.run_git(self.code, "add", "--", ".gitignore", "README.md", "scripts", "examples")

        def problems(layout="private"):
            report = {"mode": "verify", "layout": layout}
            audit.release_probe(self.root, [self.code], self.code.name, report)
            return {item["code"] for item in report["release_readiness"]["findings"]
                    if item["code"].startswith("readme.")}

        self.assertFalse(problems())
        self.assertFalse(problems("independent"))
        readme = self.code / "README.md"
        readme.write_text("python examples/quickstart.py\n", encoding="utf-8")
        self.assertIn("readme.commands", problems())
        readme.write_text(manual + "[Notes](untracked.md)\n", encoding="utf-8")
        self.assertIn("readme.untracked_link", problems())
        readme.write_text("python examples/quickstart.py\npython -m scripts.run\n", encoding="utf-8")
        self.assertFalse(problems())

    def test_private_archive_and_exclusions(self):
        (self.root / ".gitignore").write_text(
            ".env*\n*.local.*\n/experiments/runs/\n/working/\n", encoding="utf-8")
        for rel in ("README.md", "AGENTS.md", "archive/paper/README.md",
                    "archive/paper/working/stat.json", "archive/paper/literature-evidence.json"):
            path = self.root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("{}", encoding="utf-8")
        self.run_git(self.root, "add", "--", ".gitignore", "README.md", "AGENTS.md", "archive")

        def failures():
            problems = []
            audit.verify_private_root(self.root, self.code, {self.paper},
                                      lambda name, ok, details: problems.extend(details) if not ok else None)
            return problems

        self.assertFalse(failures())
        for rel in ("archive/.env", "experiments/runs/run/output.json", "archive/main.pdf",
                    "working/notes.json", "work/notes.json"):
            path = self.root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"example")
            self.run_git(self.root, "add", "-f", "--", rel)
        self.assertEqual(set(failures()),
                         {"archive/.env", "experiments/runs/run/output.json", "archive/main.pdf",
                          "working/notes.json", "work/notes.json"})

    def test_private_index_scopes_ordinary_papers(self):
        (self.root / ".gitignore").write_text(
            "*.pdf\n*.docx\n/papers/venue/*.md\n/papers/venue/working/\n", encoding="utf-8")
        (self.root / "README.md").write_text("Private", encoding="utf-8")
        self.run_git(self.root, "add", "--", ".gitignore", "README.md")

        def failures():
            problems = []
            audit.verify_paper_repo(self.paper, self.root,
                                    lambda name, ok, details: problems.extend(details) if not ok else None,
                                    private=True)
            return problems

        self.assertIn("missing tracked manuscript", str(failures()))
        (self.paper / "main.tex").write_text("Manuscript", encoding="utf-8")
        self.run_git(self.root, "add", "--", "papers")
        self.assertEqual(failures(), [])
        (self.paper / "output.pdf").write_bytes(b"fake")
        self.run_git(self.root, "add", "-f", "--", "papers/venue/output.pdf")
        self.assertIn("output.pdf", failures())


if __name__ == "__main__":
    unittest.main()
