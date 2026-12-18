"""Run with python -B test_paper_pdfs.py. No manuscript commits are needed."""
from datetime import datetime
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import paper_pdfs


SCRIPTS = Path(__file__).resolve().parent
IGNORE = (SCRIPTS.parent / "references/templates-and-checklist.md").read_text(
    encoding="utf-8").split("```gitignore\n", 1)[1].split("```", 1)[0]


def pdf(label):
    return f"%PDF-1.4\n% {label}\n%%EOF\n".encode()


class PaperPDFs(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="paper-pdf-test-")
        self.addCleanup(temp.cleanup)
        self.repo = Path(temp.name).resolve()
        self.env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
        (self.repo / ".gitignore").write_text(IGNORE, encoding="utf-8")
        for args in (("init", "-q"), ("add", "--", ".gitignore")):
            subprocess.run(["git", "-C", str(self.repo), *args], env=self.env, check=True)
        self.today = datetime.now().strftime("%Y%m%d")
        self.backups = self.repo / "backups"
        self.legacy = self.repo / "working/manuscript_backups"
        build = self.repo / "working/latex_build/round"
        build.mkdir(parents=True)
        self.source = build / "main.pdf"
        self.source.write_bytes(pdf("new"))

    def run_cli(self, *options, source=None, blocked=False):
        proc = subprocess.run([sys.executable, "-B", str(SCRIPTS / "paper_pdfs.py"),
                               "--repo", str(self.repo), "--prefix", "demo",
                               "--pdf", str(source or self.source), *options],
                              env=self.env, capture_output=True, text=True)
        if blocked:
            self.assertNotEqual(proc.returncode, 0, proc.stdout)
            return
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        return json.loads(proc.stdout)["version"]

    def snapshot(self):
        return {p.relative_to(self.repo): p.read_bytes() if p.is_file() else None
                for p in self.repo.rglob("*") if ".git" not in p.parts}

    def test_bilingual_edition_and_conflicts(self):
        zh = self.source.with_name("main_zh.pdf")
        zh.write_bytes(pdf("translation"))
        with self.assertRaisesRegex(ValueError, "distinct"):
            paper_pdfs.plan_pair(self.repo, "demo", [self.source, self.source], False)
        result = paper_pdfs.plan_pair(self.repo, "demo", [self.source, zh], True)
        self.assertEqual(len(result["current"]), 2)
        plan = paper_pdfs.document_plan(self.repo, "demo")
        self.assertEqual(plan["current"], result["current"])
        (self.repo / plan["current"][1]).rename(self.repo / "kept.pdf")
        with self.assertRaisesRegex(ValueError, "incomplete pair"):
            paper_pdfs.document_plan(self.repo, "demo")

    def test_preview_and_archive_manuscript_only(self):
        old = "demo_20200101_v3.pdf"
        (self.repo / old).write_bytes(pdf("old"))
        others = [self.repo / f"demo_extra_{self.today}_v99.pdf", self.repo / "reference.pdf",
                  self.repo / "demo_20200101_v3_notes.pdf"]
        for path in others:
            path.write_bytes(pdf("unrelated"))
        before = self.snapshot()
        preview = paper_pdfs.plan_pdf(self.repo, "demo", self.source, False)
        self.assertCountEqual(preview["unmanaged"], [p.name for p in others])
        self.assertEqual(self.run_cli(), self.today + "v1")
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.run_cli("--apply"), self.today + "v1")
        self.assertFalse((self.repo / old).exists())
        self.assertEqual((self.backups / old).read_bytes(), pdf("old"))
        self.assertEqual((self.repo / f"demo_{self.today}_v1.pdf").read_bytes(), pdf("new"))
        for path in others:
            self.assertEqual(path.read_bytes(), pdf("unrelated"))

    def test_highest_version_only_in_backup(self):
        self.backups.mkdir()
        (self.backups / f"demo_{self.today}_v12.pdf").write_bytes(pdf("old"))
        (self.repo / f"demo_{self.today}_v9.pdf").write_bytes(pdf("old"))
        self.assertEqual(self.run_cli(), self.today + "v13")

    def test_unversioned_legacy_and_concurrent_archive(self):
        (self.repo / f"demo_{self.today}.pdf").write_bytes(pdf("old"))
        self.assertEqual(self.run_cli(), self.today + "v2")
        (self.repo / "working/.paper-pdfs.lock").write_bytes(b"another job")
        before = self.snapshot()
        self.run_cli("--apply", blocked=True)
        self.assertEqual(self.snapshot(), before)

    def test_interrupted_move_restores_earlier_editions(self):
        self.backups.mkdir()
        for version in (1, 2):
            (self.repo / f"demo_20200101_v{version}.pdf").write_bytes(pdf(str(version)))
        before = self.snapshot()
        move = paper_pdfs.move_exclusive

        def interrupt(source, target):
            if target.parent == self.backups and target.name.endswith("_v2.pdf"):
                raise PermissionError("simulated locked PDF")
            move(source, target)

        with patch.object(paper_pdfs, "move_exclusive", interrupt), self.assertRaises(PermissionError):
            paper_pdfs.plan_pdf(self.repo, "demo", self.source, True)
        self.assertEqual(self.snapshot(), before)

    def test_invalid_input_or_tracked_pdf_blocks_archive(self):
        self.source.write_bytes(b"%PDF-1.4\ntruncated")
        before = self.snapshot()
        self.run_cli("--apply", blocked=True)
        self.assertEqual(self.snapshot(), before)
        self.source.write_bytes(pdf("new"))
        old = self.repo / "demo_20200101_v1.pdf"
        old.write_bytes(pdf("tracked"))
        subprocess.run(["git", "-C", str(self.repo), "-c", "core.autocrlf=false",
                        "add", "-f", "--", old.name], env=self.env, check=True)
        before = self.snapshot()
        self.run_cli("--apply", blocked=True)
        self.assertEqual(self.snapshot(), before)

    def test_missing_or_duplicate_input_and_backup_collision_preserve_files(self):
        old = self.repo / "demo_20200101_v1.pdf"
        old.write_bytes(pdf("old"))
        for path in (self.source.with_name("missing.pdf"), old):
            before = self.snapshot()
            self.run_cli("--apply", source=path, blocked=True)
            self.assertEqual(self.snapshot(), before)
        self.run_cli("--apply", "--pdf", str(self.source), blocked=True)
        self.run_cli("--apply", "--organize", blocked=True)
        self.run_cli("--a", blocked=True)
        self.assertEqual(self.snapshot(), before)
        self.backups.mkdir()
        (self.backups / old.name).write_bytes(pdf("existing backup"))
        before = self.snapshot()
        self.run_cli("--apply", blocked=True)
        self.assertEqual(self.snapshot(), before)

    def test_legacy_numbering_and_flattened_backups_with_word(self):
        self.legacy.mkdir()
        names = [f"demo_{self.today}_v12.pdf", "retired_notes.pdf"]
        for name in names:
            (self.legacy / name).write_bytes(pdf(name))
        old = self.repo / "demo_20230101_v1.docx"
        new = self.repo / "demo_20230101_v12.docx"
        old.write_bytes(b"older Word")
        new.write_bytes(b"latest Word")
        before = self.snapshot()
        self.assertEqual(self.run_cli(), self.today + "v13")
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.run_cli("--apply"), self.today + "v13")
        self.assertEqual(list(self.legacy.iterdir()), [])
        self.assertEqual(new.read_bytes(), b"latest Word")
        self.assertFalse(old.exists())
        self.assertEqual((self.backups / old.name).read_bytes(), b"older Word")
        for name in names:
            self.assertEqual((self.backups / name).read_bytes(), pdf(name))

    def test_organize_keeps_latest_pdf_and_independent_optional_word(self):
        self.legacy.mkdir()
        (self.legacy / "manual.docx").write_bytes(b"historical annotations")
        (self.repo / "literature.pdf").write_bytes(pdf("manual reference"))
        for version in ("20260101_v27", "20260102_v9", "20260102_v10"):
            (self.repo / f"demo_{version}.pdf").write_bytes(pdf(version))
        for number in (10, 9):
            (self.repo / f"demo_20260101_v{number}.docx").write_bytes(f"Word {number}".encode())
        before = self.snapshot()
        plan = paper_pdfs.organize(self.repo, "demo")
        self.assertEqual(plan["unmanaged"], ["literature.pdf"])
        self.assertEqual(plan["current"], ["demo_20260102_v10.pdf"])
        self.assertEqual(plan["word"], "demo_20260101_v10.docx")
        self.assertEqual(len(plan["moves"]), 4)
        self.assertEqual(self.snapshot(), before)
        applied = paper_pdfs.organize(self.repo, "demo", True)
        self.assertEqual(plan["moves"], applied["moves"])
        after = self.snapshot()
        for row in plan["moves"]:
            self.assertEqual(after[Path(row["target"])], before[Path(row["source"])])
            self.assertNotIn(Path(row["source"]), after)
        self.assertEqual(paper_pdfs.organize(self.repo, "demo", True)["moves"], [])
        self.assertEqual(self.snapshot(), after)

    def test_manual_word_requires_explicit_selection_and_cli_preserves_bytes(self):
        edited = self.repo / "审阅批注.docx"
        other = self.repo / "demo_20230101_v2.docx"
        edited.write_bytes(b"comments and track changes")
        other.write_bytes(b"draft")
        before = self.snapshot()
        for keep in (None, "../" + edited.name, "missing.docx"):
            with self.assertRaisesRegex(ValueError, "keep-word"):
                paper_pdfs.organize(self.repo, "demo", True, keep)
        self.run_cli("--apply", blocked=True)
        self.assertEqual(before, self.snapshot())
        cmd = [sys.executable, "-B", str(SCRIPTS / "paper_pdfs.py"), "--repo", str(self.repo),
               "--prefix", "demo", "--organize", "--keep-word", edited.name, "--apply"]
        result = subprocess.run(cmd, check=True, env=self.env, capture_output=True)
        self.assertEqual(json.loads(result.stdout)["word"], edited.name)
        self.assertEqual(edited.read_bytes(), b"comments and track changes")
        self.assertEqual((self.backups / other.name).read_bytes(), b"draft")
        self.assertEqual(paper_pdfs.document_plan(self.repo, "demo")["word"], edited.name)

    def test_locked_or_duplicate_documents_preserved(self):
        old = self.repo / "demo_20260101_v1.docx"
        old.write_bytes(b"first")
        (self.repo / "demo_20260101_v2.docx").write_bytes(b"latest")
        self.legacy.mkdir()
        (self.repo / "demo_20260101_v1.pdf").write_bytes(pdf("original"))
        for extra, error in (("demo_20260101.pdf", "ambiguous PDF editions"),
                             ("demo_20260101_v1.doc", "keep-word"),
                             ("~$note.docx", "lock present"),
                             ("working/manuscript_backups/temp.txt", "unexpected"),
                             ("working/manuscript_backups/" + old.name, "already exists")):
            p = self.repo / extra
            p.write_bytes(b"ambiguous document")
            before = self.snapshot()
            with self.assertRaisesRegex(ValueError, error):
                paper_pdfs.organize(self.repo, "demo", True)
            self.assertEqual(self.snapshot(), before)
            p.unlink()

    def test_tracked_word_and_not_ignored_backup_blocked(self):
        first = self.repo / "demo_20260101_v1.docx"
        first.write_bytes(b"first")
        (self.repo / "demo_20260101_v2.docx").write_bytes(b"second")
        ignore = self.repo / ".gitignore"
        ignore.write_text("/*.docx\n", encoding="utf-8")
        before = self.snapshot()
        with self.assertRaisesRegex(ValueError, "tracked or not ignored"):
            paper_pdfs.organize(self.repo, "demo", True)
        self.assertEqual(self.snapshot(), before)
        ignore.write_text(IGNORE, encoding="utf-8")
        subprocess.run(["git", "-C", str(self.repo), "add", "-f", "--", first.name],
                       env=self.env, check=True)
        before = self.snapshot()
        with self.assertRaisesRegex(ValueError, "tracked or not ignored"):
            paper_pdfs.organize(self.repo, "demo", True)
        self.assertEqual(self.snapshot(), before)

    def test_interrupted_document_move_rolls_back(self):
        for number in (1, 2, 3):
            (self.repo / f"demo_20260101_v{number}.docx").write_bytes(str(number).encode())
        move = paper_pdfs.move_exclusive

        def interrupt(source, target):
            if target.name.endswith("_v2.docx"):
                raise PermissionError("simulated Word lock")
            move(source, target)

        before = self.snapshot()
        with patch.object(paper_pdfs, "move_exclusive", interrupt), self.assertRaises(PermissionError):
            paper_pdfs.organize(self.repo, "demo", True)
        self.assertEqual(self.snapshot(), before)

    def test_new_workspace_root_rules_without_staged_ignore(self):
        with tempfile.TemporaryDirectory(prefix="paper-docs-") as temp:
            root = Path(temp).resolve()
            repo = root / "papers/VenueA"
            repo.mkdir(parents=True)
            self.assertEqual(paper_pdfs.document_plan(repo, "demo")["current"], [])
            for number in (1, 2):
                (repo / f"demo_20260101_v{number}.docx").write_bytes(str(number).encode())
            self.assertEqual(len(paper_pdfs.document_plan(repo, "demo")["moves"]), 1)
            subprocess.run(["git", "-C", str(root), "init", "-q"], env=self.env, check=True)
            (root / ".gitignore").write_bytes(b"*.docx\n/papers/*/backups/\n/papers/*/working/\n")
            result = paper_pdfs.organize(repo, "demo", True)
            self.assertEqual(len(result["moves"]), 1)
            self.assertEqual((repo / "backups/demo_20260101_v1.docx").read_bytes(), b"1")
            self.assertEqual((repo / "demo_20260101_v2.docx").read_bytes(), b"2")

    def test_backup_directory_and_link_safety(self):
        self.backups.write_bytes(b"not a directory")
        with self.assertRaisesRegex(ValueError, "unsafe document directory"):
            paper_pdfs.document_plan(self.repo, "demo")
        self.backups.unlink()
        self.backups.mkdir()
        real = paper_pdfs.linked
        with patch.object(paper_pdfs, "linked", lambda p: p == self.backups or real(p)):
            with self.assertRaisesRegex(ValueError, "unsafe document directory"):
                paper_pdfs.organize(self.repo, "demo", True)


if __name__ == "__main__":
    unittest.main(verbosity=2)
