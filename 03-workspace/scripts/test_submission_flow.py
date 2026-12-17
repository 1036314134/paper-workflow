"""Exercise a full submission cycle in a disposable, unpublished Git workspace."""
from argparse import Namespace
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from zipfile import ZipFile

import audit_workspace_layout as audit
import init_workspace as init
import maintenance
import paper_pdfs
import submissions


def tex(title, figure=False):
    cls = r"\documentclass{article}"
    image = r"\par\includegraphics[width=3cm]{figures/chart.pdf}" if figure else ""
    return (cls + "\n" + r"\usepackage{graphicx}\pagestyle{empty}\begin{document}"
            + "\n" + title + image + "\n" + r"\end{document}" + "\n")


def snapshot(folder):
    return {p.relative_to(folder): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in folder.rglob("*") if p.is_file()}


def word_document(path, number):
    # A minimal OOXML package keeps this test independent of Word and python-docx.
    with ZipFile(path, "w") as doc:
        doc.writestr("[Content_Types].xml",
                     '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                     '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                     '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-'
                     'officedocument.wordprocessingml.document.main+xml"/></Types>')
        doc.writestr("_rels/.rels", '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                     '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/'
                     'relationships/officeDocument" Target="word/document.xml"/></Relationships>')
        doc.writestr("word/document.xml",
                     '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                     f'<w:body><w:p><w:r><w:t>Word draft {number}</w:t></w:r></w:p></w:body></w:document>')


@unittest.skipUnless(shutil.which("xelatex"), "XeLaTeX required")
class SubmissionFlow(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="paper-flow-")
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.root = self.base / "论文 转投"
        self.first = self.root / "papers/VenueA"
        self.prefix = "Demo_VenueA"
        cfg = init.configuration("example/private", "demo", "https://github.com/example/demo.git",
                                 "papers/VenueA", self.prefix)
        init.seed(self.root, cfg, True)
        audit.stdout(audit.git(self.root, "init", "-q"))

    def compile_tex(self, path, expected):
        # Every invocation starts with an empty output path, with no previous PDF to reuse.
        output = self.base / "build" / str(self.build_number)
        self.build_number += 1
        output.mkdir(parents=True)
        proc = subprocess.run(["xelatex", "-no-shell-escape", "-interaction=nonstopmode",
                               "-halt-on-error", "-output-directory=" + str(output), path.name],
                              cwd=path.parent, capture_output=True, timeout=90)
        self.assertEqual(proc.returncode, 0, (proc.stdout + proc.stderr).decode("utf-8", "replace")[-1500:])
        log = (output / (path.stem + ".log")).read_bytes()
        self.assertNotIn(b"Missing character:", log)
        pdf = output / (path.stem + ".pdf")
        self.assertTrue(pdf.read_bytes().startswith(b"%PDF-"))
        if shutil.which("pdftotext"):
            text = subprocess.check_output(["pdftotext", "-enc", "UTF-8", pdf.name, "-"], cwd=output)
            self.assertIn(expected.replace(" ", ""), "".join(text.decode("utf-8").split()))
        return pdf

    def transaction(self, operation, **options):
        plan = submissions.Plan(self.root)
        operation(plan, Namespace(**options))
        plan.metadata()
        before = snapshot(self.root / "papers")
        preview = plan.execute(False)
        self.assertEqual(snapshot(self.root / "papers"), before)
        self.assertEqual(plan.execute(True), preview)

    def edition(self, number):
        source = self.first / "main.tex"
        title = f"Manuscript {number}"
        source.write_text(tex(title, figure=True), encoding="utf-8")
        target = self.first / f"{self.prefix}_20261210_v{number}.pdf"
        shutil.copyfile(self.compile_tex(source, title), target)
        return target

    def check_paper(self, folder):
        checks = []
        audit.verify_paper_repo(folder, self.root, lambda *row: checks.append(row), private=True)
        self.assertTrue(checks)
        self.assertEqual([row for row in checks if not row[1]], [])

    def test_submission_review_resubmission_and_transfer(self):
        self.build_number = 0
        chart = self.base / "chart.tex"
        chart.write_text(tex("Figure"), encoding="utf-8")
        shutil.copyfile(self.compile_tex(chart, "Figure"), self.first / "figures/chart.pdf")
        with (self.root / ".gitignore").open("a", encoding="utf-8") as rules:
            rules.write("!/papers/VenueA/figures/chart.pdf\n")
        (self.first / "references.bib").write_text("% Test bibliography\n", encoding="utf-8")
        (self.first / "venue.cls").write_text(r"\LoadClass{article}", encoding="utf-8")
        original = self.edition(1)
        initial = dict(stage="initial", version="20261210v1", date="2026-12-10", file=[original])
        self.transaction(submissions.submit, **initial)
        with self.assertRaises(ValueError):
            self.transaction(submissions.submit, **initial)
        revised = self.edition(2)
        for number in (1, 2):
            word_document(self.first / f"{self.prefix}_20261210_v{number}.docx", number)
        old_word = self.first / f"{self.prefix}_20261210_v1.docx"
        old_bytes = old_word.read_bytes()
        result = paper_pdfs.organize(self.first, self.prefix, True)
        self.assertEqual(len(result["moves"]), 2)
        self.assertEqual(result["current"], [revised.name])
        self.assertEqual(result["word"], f"{self.prefix}_20261210_v2.docx")
        self.assertEqual(paper_pdfs.organize(self.first, self.prefix, True)["moves"], [])
        self.assertEqual((self.first / "backups" / old_word.name).read_bytes(), old_bytes)
        initial_dir = self.first / "submissions/initial"
        self.assertEqual((initial_dir / original.name).read_bytes(),
                         (self.first / "backups" / original.name).read_bytes())

        for number in (1, 2):
            folder = self.first / f"review/round-{number:02d}"
            response = self.base / f"response-{number}.tex"
            response.write_text(tex(f"Reply {number}"), encoding="utf-8")
            reviews = self.base / f"reviews-{number}.md"
            reviews.write_text(f"Review {number}", encoding="utf-8")
            self.transaction(submissions.review, round=number, sent_version=f"20261210v{number}",
                             revised_version="20261210v2" if number == 1 else None,
                             reviews=reviews, decision=None, response=response)
            meta = json.loads((folder / "round.json").read_bytes())
            self.assertEqual(meta["sent"], f"20261210v{number}")
            reply = self.compile_tex(folder / "response.tex", f"Reply {number}")
            if number == 1:
                self.transaction(submissions.submit, stage="round-01", version="20261210v2",
                                 date="2026-12-11", file=[revised, reply])
                delivery = self.first / "submissions/round-01"
                self.assertEqual((delivery / "response.pdf").read_bytes(), reply.read_bytes())
                self.assertIn(hashlib.sha256(reply.read_bytes()).hexdigest(),
                              (delivery / "submission.md").read_text(encoding="utf-8"))

        frozen = snapshot(self.first)
        self.transaction(submissions.transfer, venue="VenueB", prefix="Demo_VenueB",
                         templates=None, previous_status="rejected")
        cfg = init.s.config(self.root)
        self.assertEqual(cfg["paper"], "papers/VenueB")
        self.assertEqual(cfg["papers"]["papers/VenueA"]["status"], "rejected")
        self.assertEqual(cfg["papers"][cfg["paper"]]["source"], "papers/VenueA")
        second = self.root / cfg["paper"]
        self.assertEqual(set(snapshot(second)), {Path(p) for p in
                         ("main.tex", "references.bib", "figures/chart.pdf")})
        source = second / "main.tex"
        source.write_text(tex("New manuscript", figure=True), encoding="utf-8")
        self.compile_tex(source, "New manuscript")
        self.assertEqual(snapshot(self.first), frozen)
        audit.stdout(audit.git(self.root, "add", "--", ".gitignore", "archive/workspace.json", "papers"))
        self.check_paper(self.first)
        self.check_paper(second)
        index = set(audit.stdout(audit.git(self.root, "ls-files", "-z")).split("\0"))
        self.assertIn("papers/VenueA/review/round-02/response.tex", index)
        self.assertIn("papers/VenueA/submissions/round-01/submission.md", index)
        self.assertIn("papers/VenueB/figures/chart.pdf", index)
        self.assertFalse(any("/backups/" in p or p.endswith(".docx") or
                             (p.endswith(".pdf") and not p.endswith("figures/chart.pdf")) for p in index))
        checked = maintenance.inspect(submissions.Plan(self.root), require_originals=True)
        self.assertEqual(checked["status"], "pass", checked["issues"])
        self.assertEqual(checked["papers"]["papers/VenueA"]["rounds"], ["round-01", "round-02"])
        self.assertEqual(checked["papers"]["papers/VenueB"]["rounds"], [])
        self.assertFalse((self.root / ".git/refs/heads").exists()
                         and any((self.root / ".git/refs/heads").iterdir()))


if __name__ == "__main__":
    unittest.main(verbosity=2)
