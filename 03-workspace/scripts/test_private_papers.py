"""Verify manuscript-only operations inside disposable private Git repositories."""
from datetime import datetime
import json
from pathlib import Path
import tempfile
import unittest

from audit_workspace_layout import AuditError
import paper_commit as guard
import paper_pdfs
from test_paper_pdfs import IGNORE, pdf


class PrivatePaper(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="private-paper-")
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name).resolve()
        self.plan = base / "draft"
        self.root = base / "workspace"
        self.repo = self.root / "papers/venue"
        self.repo.mkdir(parents=True)
        self.code = self.root / "demo"
        self.code.mkdir()
        for folder in (self.root, self.code):
            guard.git(folder, "init", "-q")
            for key, value in (("user.name", "Temporary Test"), ("user.email", "test@example.invalid"),
                               ("core.autocrlf", "false"), ("commit.gpgsign", "false"),
                               ("core.hooksPath", ".git/empty-hooks")):
                guard.git(folder, "config", "--local", key, value)
        url = "https://github.com/example/demo.git"
        guard.git(self.code, "remote", "add", "origin", url)
        guard.git(self.code, "commit", "--allow-empty", "-qm", "code")
        self.oid = guard.git(self.code, "rev-parse", "HEAD").strip()
        guard.git(self.root, "update-index", "--add", "--cacheinfo", "160000", self.oid, "demo")
        (self.root / ".gitmodules").write_text(
            f'[submodule "demo"]\n\tpath = demo\n\turl = {url}\n', encoding="utf-8")
        (self.root / "README.md").write_bytes(b"workspace\n")
        (self.repo / ".gitignore").write_text(IGNORE, encoding="utf-8")
        (self.repo / "main.tex").write_bytes(b"Manuscript\n")
        guard.git(self.root, "add", "--", "README.md", ".gitmodules", "papers")
        self.today = datetime.now().strftime("%Y%m%d")
        guard.git(self.root, "commit", "-qm", self.today + "v1")

    def edit(self):
        guard.begin(self.repo, self.plan, ["main.tex"])
        for folder in (self.plan / "expected", self.repo):
            (folder / "main.tex").write_bytes(b"Revised\n")
        return json.loads((self.plan / "baseline.json").read_text(encoding="utf-8"))

    def test_exact_paper_only_commit(self):
        baseline = self.edit()
        changes = guard.check(self.repo, self.plan, baseline)
        with self.assertRaisesRegex(ValueError, "already used"):
            guard.commit(self.repo, self.plan, baseline, changes, self.today + "v1")
        guard.commit(self.repo, self.plan, baseline, changes, self.today + "v2")
        self.assertEqual(guard.git(self.root, "diff", "--name-only", "HEAD^", "HEAD").strip(),
                         "papers/venue/main.tex")
        self.assertEqual(guard.git(self.root, "rev-parse", "HEAD:demo").strip(), self.oid)
        self.assertEqual(guard.git(self.root, "status", "--porcelain"), "")

    def test_unrelated_edits_and_index_lock(self):
        lock = self.root / ".git/index.lock"
        lock.write_bytes(b"foreign")
        with self.assertRaisesRegex(ValueError, "busy"):
            guard.begin(self.repo, self.plan, ["main.tex"])
        self.assertEqual(lock.read_bytes(), b"foreign")
        lock.unlink()
        baseline = self.edit()
        (self.root / "README.md").write_bytes(b"user edit\n")
        with self.assertRaisesRegex(ValueError, "outside manuscript"):
            guard.check(self.repo, self.plan, baseline)
        guard.git(self.root, "add", "--", "README.md")
        with self.assertRaisesRegex(ValueError, "staging"):
            guard.check(self.repo, self.plan, baseline)
        self.assertEqual(guard.git(self.root, "show", ":README.md"), "user edit\n")

    def test_plan_and_repository_identity(self):
        for folder, plan in ((self.root, self.plan), (self.code, self.plan),
                             (self.repo, self.root / "working"), (self.repo.parent, self.plan)):
            with self.assertRaises((ValueError, AuditError)):
                guard.begin(folder, plan, ["main.tex"])
        baseline = self.edit()
        sibling = self.root / "papers/another"
        sibling.mkdir()
        with self.assertRaisesRegex(ValueError, "manuscript, repository"):
            guard.check(sibling, self.plan, baseline)
        guard.git(self.code, "commit", "--allow-empty", "-qm", "another version")
        with self.assertRaises(AuditError):
            guard.check(self.repo, self.plan, baseline)

    def test_manuscript_and_pdf_checks(self):
        build = self.repo / "working/latex_build"
        build.mkdir(parents=True)
        source = build / "main.pdf"
        source.write_bytes(pdf(source.stem))
        result = paper_pdfs.plan_pdf(self.repo, "Demo", source, True)
        self.assertEqual(result["version"], self.today + "v2")
        self.assertEqual(guard.git(self.root, "status", "--porcelain"), "")
        guard.git(self.root, "add", "-f", "--", "papers/venue/" + result["current"][0])
        with self.assertRaisesRegex(ValueError, "tracked or not ignored"):
            paper_pdfs.plan_pdf(self.repo, "Demo", source, True)
        self.assertTrue(all((self.repo / name).exists() for name in result["current"]))

    def test_missing_main_blocks_pdf_and_unrelated_edits(self):
        guard.git(self.repo, "rm", "--cached", "--", "main.tex")
        guard.git(self.root, "commit", "-qm", "Missing source")
        (self.repo / "main.tex").rename(self.plan.with_suffix(".tex"))
        guard.begin(self.repo, self.plan, ["supplement/supplement.tex"])
        for folder in (self.plan / "expected", self.repo):
            (folder / "supplement").mkdir(exist_ok=True)
            (folder / "supplement/supplement.tex").write_bytes(b"Appendix")
        baseline = json.loads((self.plan / "baseline.json").read_text(encoding="utf-8"))
        with self.assertRaisesRegex(ValueError, "missing tracked manuscript"):
            guard.check(self.repo, self.plan, baseline)
        with self.assertRaisesRegex(ValueError, "missing tracked manuscript"):
            paper_pdfs.plan_pdf(self.repo, "Demo", self.repo / "working/latex_build/main.pdf", False)

    def test_ignore_rules_at_workspace_root(self):
        (self.repo / ".gitignore").rename(self.plan.with_suffix(".ignore"))
        (self.root / ".gitignore").write_bytes(b"*.pdf\n/papers/venue/working/\n")
        guard.git(self.root, "add", "--", ".gitignore", "papers/venue/.gitignore")
        guard.git(self.root, "commit", "-qm", "root rules")
        build = self.repo / "working/latex_build"
        build.mkdir(parents=True)
        source = build / "main.pdf"
        source.write_bytes(pdf(source.stem))
        self.assertEqual(paper_pdfs.plan_pdf(self.repo, "Demo", source, True)["status"], "archived")
        self.assertEqual(guard.git(self.root, "status", "--porcelain"), "")


if __name__ == "__main__":
    unittest.main(verbosity=2)
