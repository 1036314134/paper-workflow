"""Run with python -B test_paper_commit.py. Only temporary repositories are used."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import audit_workspace_layout as audit
import paper_commit as guard


SCRIPTS = Path(__file__).resolve().parent
IGNORE = (SCRIPTS.parent / "references/templates-and-checklist.md").read_text(
    encoding="utf-8").split("```gitignore\n", 1)[1].split("```", 1)[0]


class PaperSources(unittest.TestCase):
    """Check the actual index and proposed files without creating a commit."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="paper-source-test-")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.repo = self.root / "paper"
        self.repo.mkdir()
        guard.git(self.repo, "init", "-q")

    def audit(self):
        failures = {}

        def check(key, ok, details):
            if not ok:
                failures[key] = details

        audit.verify_paper_repo(self.repo, self.root, check)
        return failures

    def test_single_manuscript_index(self):
        (self.repo / ".gitignore").write_text(IGNORE, encoding="utf-8")
        for name in ("main.tex", "main.md", "draft.tex"):
            (self.repo / name).write_bytes(b"text\n")
        guard.git(self.repo, "add", "--", ".gitignore")
        self.assertIn("missing tracked manuscript", str(self.audit()))
        guard.git(self.repo, "add", "--", "main.tex")
        self.assertFalse(self.audit())
        self.assertEqual(set(guard.git(self.repo, "ls-files", "-o", "-i", "--exclude-standard").splitlines()),
                         {"main.md", "draft.tex"})
        (self.repo / ".gitignore").write_text(IGNORE + "\n/main.tex\n", encoding="utf-8")
        self.assertIn("ignored: main.tex", str(self.audit()))

    def test_proposed_files(self):
        plan = self.root / "draft"
        guard.begin(self.repo, plan, [".gitignore", "main.tex"])
        baseline = json.loads((plan / "baseline.json").read_text(encoding="utf-8"))
        for folder in (self.repo, plan / "expected"):
            (folder / ".gitignore").write_text(IGNORE, encoding="utf-8")
            (folder / "main.tex").write_bytes(b"")
        with self.assertRaisesRegex(ValueError, "empty, linked or ignored: main.tex"):
            guard.check(self.repo, plan, baseline)
        for folder in (self.repo, plan / "expected"):
            (folder / "main.tex").write_bytes(b"manuscript\n")
        self.assertEqual(set(guard.check(self.repo, plan, baseline)), set(baseline["initial"]))
        self.assertEqual(guard.git(self.repo, "ls-files"), "")
        with self.assertRaisesRegex(ValueError, "legacy migration"):
            guard.check(self.repo, plan, dict(baseline, migration={"draft.md": "hash"}))

    def test_local_version(self):
        (self.repo / ".gitignore").write_text(IGNORE, encoding="utf-8")
        (self.repo / "main.tex").write_bytes(b"text\n")
        guard.git(self.repo, "add", "--", ".gitignore", "main.tex")
        (self.repo / "supplement_20261212_v1.pdf").write_bytes(b"other")
        (self.repo / "demo_20261212_v2.pdf").write_bytes(b"revision")
        self.assertFalse(self.audit())
        (self.repo / "demo_20261212_v1.pdf").write_bytes(b"old")
        self.assertIn("one current PDF", str(self.audit()))

    def test_unapproved_extra_source(self):
        (self.repo / ".gitignore").write_text(IGNORE, encoding="utf-8")
        (self.repo / "main.tex").write_bytes(b"source")
        (self.repo / "draft.tex").write_bytes(b"notes")
        guard.git(self.repo, "add", "-f", "--", ".gitignore", "main.tex", "draft.tex")
        self.assertIn("draft.tex", str(self.audit()))


class PaperRound(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="paper-round-test-")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.plan = self.root / "draft"
        self.repo = self.root / "paper"
        self.repo.mkdir()
        self.env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
        self.git("init", "-q", "-b", "main")
        for key, value in (("user.name", "Temporary Test"), ("user.email", "test@example.invalid"),
                           ("core.autocrlf", "false"), ("commit.gpgsign", "false"),
                           ("core.hooksPath", ".git/empty-hooks")):
            self.git("config", "--local", key, value)
        self.main = self.repo / "main.tex"
        self.other = self.repo / "refs.bib"
        self.main.write_bytes(b"original\n")
        self.other.write_bytes(b"references\n")
        (self.repo / ".gitignore").write_text(IGNORE, encoding="utf-8")
        self.git("add", "--", ".gitignore", "main.tex", "refs.bib")
        self.git("commit", "-qm", "base")
        self.base = self.git("rev-parse", "HEAD")

    def git(self, *args):
        return subprocess.check_output(["git", "-C", str(self.repo), *args],
                                       env=self.env).decode().strip()

    def run_guard(self, action, *args, status):
        proc = subprocess.run([sys.executable, "-B", str(SCRIPTS / "paper_commit.py"), action,
                               "--repo", str(self.repo), "--plan", str(self.plan), *args],
                              env=self.env, capture_output=True, text=True)
        self.assertEqual(proc.returncode, 2 if status == "blocked" else 0, proc.stdout + proc.stderr)
        report = json.loads(proc.stdout)
        self.assertEqual(report["status"], status, report)
        if status == "blocked":
            self.assertEqual(self.git("rev-parse", "HEAD"), self.base)
        return report

    def start(self, *paths, status="ready"):
        self.run_guard("begin", "--paths", "main.tex", *paths, status=status)

    def edit(self, name="main.tex", data=b"intended\n"):
        for folder in (self.plan / "expected", self.repo):
            path = folder / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)

    def finish(self, status="blocked"):
        return self.run_guard("commit", "--version", "20261212v1", status=status)

    def test_verified_commit_and_recovery(self):
        self.start("refs.bib", "figures/plot.eps")
        self.edit()
        self.edit("refs.bib", b"revised references")
        self.edit("figures/plot.eps", b"test figure")
        (self.repo / "draft.pdf").write_bytes(b"ignored")
        self.run_guard("check", status="checked")
        report = self.finish("committed")
        self.assertEqual(report["previous"], self.base)
        self.assertEqual(self.git("show", self.base + ":main.tex"), "original")
        self.assertEqual(self.git("show", "HEAD:main.tex"), "intended")
        self.assertEqual(self.git("log", "-1", "--format=%s"), "20261212v1")
        self.assertEqual(self.git("status", "--porcelain"), "")
        self.assertEqual(self.git("remote"), "")
        self.assertNotIn("draft.pdf", self.git("ls-files"))

    def test_first_commit(self):
        self.repo = self.root / "fresh"
        self.repo.mkdir()
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.name", "Temporary Test")
        self.git("config", "user.email", "test@example.invalid")
        self.git("config", "commit.gpgsign", "false")
        self.git("config", "core.hooksPath", ".git/empty-hooks")
        self.start(".gitignore")
        self.edit(".gitignore", IGNORE.encode())
        self.edit()
        self.assertEqual(self.finish("committed")["previous"], "")
        self.assertEqual(self.git("status", "--porcelain"), "")

    def test_preexisting_staged_and_same_file_edit(self):
        self.main.write_bytes(b"own edits")
        self.start(status="blocked")
        self.git("add", "main.tex")
        staged = self.git("show", ":main.tex")
        self.start(status="blocked")
        self.assertEqual(self.git("show", ":main.tex"), staged)
        self.assertEqual(self.main.read_bytes(), b"own edits")

    def test_concurrent_user_changes(self):
        self.start()
        self.edit()
        self.run_guard("check", status="checked")
        self.main.write_bytes(b"intended\nuser paragraph")
        self.finish()
        self.assertIn(b"user paragraph", self.main.read_bytes())
        self.edit()
        self.other.write_bytes(b"unrelated user edit")
        self.finish()
        self.git("add", "refs.bib")
        self.finish()
        self.assertEqual(self.git("show", ":refs.bib"), "unrelated user edit")
        self.assertEqual(self.git("show", ":main.tex"), "original")

    def test_unsafe_path_ignored_file_and_empty_round(self):
        for path in ("../outside.tex", "new.md", "working/saved.md", "output.pdf",
                     "figures/asset-eps-converted-to.pdf"):
            self.start(path, status="blocked")
        self.start()
        self.finish("no_changes")
        self.assertEqual(self.git("rev-parse", "HEAD"), self.base)
        (self.repo / "references.bib").write_bytes(b"unrelated")
        self.finish()

    def test_failed_commit_preserves_index(self):
        self.start()
        self.edit()
        self.git("config", "--local", "user.email", "")
        self.git("config", "--local", "user.name", "")
        self.finish()
        self.assertEqual(self.git("diff", "--cached", "--name-only"), "")
        self.assertFalse((self.repo / ".git/index.lock").exists())
        self.assertEqual(self.main.read_bytes(), b"intended\n")

    def test_lock_and_changed_branch(self):
        self.start()
        self.edit()
        lock = self.repo / ".git/index.lock"
        lock.write_bytes(b"foreign lock")
        self.finish()
        self.assertEqual(lock.read_bytes(), b"foreign lock")
        lock.unlink()
        self.git("branch", "-m", "other")
        self.finish()
        self.assertEqual(self.main.read_bytes(), b"intended\n")

    def test_untracked_pdf_reference(self):
        self.start()
        self.edit(data=b"\\includegraphics{figures/missing.pdf}\n")
        self.finish()
        checks = []
        audit.verify_paper_repo(self.repo, self.root, lambda *args: checks.append(args))
        self.assertTrue(any("figures/missing.pdf" in row[2] and not row[1] for row in checks))

    def test_explicit_pdf_figure(self):
        self.start(".gitignore", "figures/plot.pdf")
        self.edit(".gitignore", (IGNORE + "\n!/figures/plot.pdf\n").encode())
        self.edit("figures/plot.pdf", b"test figure")
        self.edit(data=b"%\\includegraphics{figures/plot.pdf}\n")
        self.finish()
        self.edit(data=b"\\includegraphics[width=1in]{figures/plot.pdf}\n")
        self.finish("committed")
        checks = []
        audit.verify_paper_repo(self.repo, self.root,
                                lambda *args: checks.append(args))
        self.assertTrue(all(row[1] for row in checks), checks)

    def test_missing_paper_repository(self):
        report = {}
        audit.verify(self.root, [], [], set(), [], None, report)
        self.assertTrue(any("paper Git repository" in row["name"] and not row["passed"]
                            for row in report["checks"]), report)


if __name__ == "__main__":
    unittest.main(verbosity=2)
