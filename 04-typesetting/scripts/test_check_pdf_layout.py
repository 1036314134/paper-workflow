"""Run with python -B -m unittest discover -s scripts -p test_check_pdf_layout.py."""
from __future__ import annotations

import contextlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import check_pdf_layout as audit


FULL = "This is an example paragraph serving to establish the full text width on the page"
NARROW = "This is another example paragraph serving to demonstrate our variable width"
TAIL = "short last line took exactly some room"
HALF = "An example with two paragraphs here."


def paragraph(x=55, y=108, text=FULL):
    return [(x, y - i * 12, text) for i in range(3)]


def make_pdf(path, pages):
    """Write real PDF pages with 10pt Courier (6pt per character), no Python dependencies."""
    kids = " ".join(f"{4 + i * 2} 0 R" for i in range(len(pages)))
    objects = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        f"<< /Type /Pages /Kids [{kids}] /Count {len(pages)} >>",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Courier >>",
    ]
    for lines in pages:
        stream = "".join(f"BT /F1 10 Tf {x} {y} Td ({txt}) Tj ET\n" for x, y, txt in lines)
        objects.extend([
            "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            f"/Resources << /Font << /F1 3 0 R >> >> /Contents {len(objects) + 2} 0 R >>",
            f"<< /Length {len(stream)} >>\nstream\n{stream}endstream",
        ])
    data = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, obj in enumerate(objects, 1):
        offsets.append(len(data))
        data.extend(f"{i} 0 obj\n{obj}\nendobj\n".encode("ascii"))
    start = len(data)
    data.extend(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode("ascii"))
    for offset in offsets:
        data.extend(f"{offset:010d} 00000 n \n".encode("ascii"))
    data.extend(f"trailer\n<< /Size {len(objects)+1} /Root 1 0 R >>\nstartxref\n{start}\n%%EOF\n".encode("ascii"))
    path.write_bytes(data)


def run_cli(path, *args):
    out, err = io.StringIO(), io.StringIO()
    with patch.object(sys, "argv", ["check_pdf_layout.py", str(path), "--json", *args]), \
            contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = audit.main()
    return code, json.loads(out.getvalue()) if out.getvalue() else {}, err.getvalue()


class Errors(unittest.TestCase):
    def test_missing_tool(self):
        with patch.object(audit, "find_poppler_pdftotext", side_effect=RuntimeError("Missing pdftotext")):
            code, _, msg = run_cli(Path(__file__))
        self.assertEqual(code, 2)
        self.assertIn("pdftotext", msg)
        self.assertNotIn("Traceback", msg)

    def test_incomplete_boundary(self):
        with self.assertRaisesRegex(ValueError, "--body-end-page"):
            audit.audit_pages([None], 12, .50, scope="body")

    def test_optional_dash_check(self):
        def page(text):
            return audit.strip_ns(
                f'<page width="612" height="792"><block xMin="55" xMax="430">'
                f'<line xMin="55" xMax="430" yMin="110" yMax="120"><word>{text}</word></line>'
                f'</block></page>')
        pages = [page("Abstract — Example"), page("Index Terms—Example"), page("Example — text")]
        default = audit.audit_pages(pages, 3, 0)
        self.assertEqual((default["status"], default["em_dash_count"]), ("pass", 1))
        report = audit.audit_pages(pages, None, 0, fail_em_dash=True)
        self.assertEqual(report["status"], "fail")
        self.assertEqual(report["em_dash_hits"][0]["page"], 3)
        self.assertEqual(audit.audit_pages(pages, None, 0, fail_em_dash=True,
                                          scope="body", body_end_page=2)["status"], "pass")

    def test_word_check_excludes_chinese_and_retains_width_test(self):
        def line(text, length):
            return {"xMin": 20, "xMax": 20 + length, "yMin": 80, "yMax": 90,
                    "text": text, "words": text.split()}
        for final in ("中文最后一行", "在 PDF 中检查", "Example result in detail"):
            lines = [line(FULL, 400), line(final, 350)]
            tail = audit.paragraph_tails(lines, 400, 1, .5, 4)[0]
            self.assertFalse(tail["short"])
            lines[-1] = line(final, 100)
            tail = audit.paragraph_tails(lines, 400, 1, .5, 4)[0]
            self.assertTrue(tail["short_by_width"])
            self.assertFalse(tail["short_by_words"])


class RealPDF(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            exe = audit.find_poppler_pdftotext()
        except RuntimeError as exc:
            raise unittest.SkipTest(str(exc)) from exc
        # Cache executable discovery only; every test runs Poppler on a fresh file.
        mock = patch.object(audit, "find_poppler_pdftotext", return_value=exe)
        mock.start()
        cls.addClassCleanup(mock.stop)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "test paper.pdf"

    def check(self, pages, code, *args):
        make_pdf(self.path, pages)
        actual, report, stderr = run_cli(self.path, *args)
        self.assertEqual(actual, code, f"{stderr}\n{report}")
        return report

    def test_body_and_total(self):
        pages = [paragraph()] * 12 + [[(55, 500, "References")], [(55, 700, "More references")]]
        body = self.check(pages, 0, "--strict", "--scope", "body", "--body-end-page", "12",
                          "--expected-pages", "12", "--target-bottom-y", "710")
        self.assertEqual((body["total_pages"], body["checked_pages"]), (14, 12))
        self.assertEqual(body["pages"][-1]["page"], 12)
        self.assertTrue(body["page_quota_ok"])
        total = self.check(pages, 1, "--strict", "--expected-pages", "12")
        self.assertFalse(total["page_quota_ok"])
        self.assertEqual(total["pages"][-1]["page"], 14)

    def test_max_pages_and_legacy_report(self):
        report = self.check([paragraph()], 0, "--max-pages", "2", "--strict", "--target-bottom-y", "710")
        self.assertEqual(report["status"], "pass")
        self.assertFalse(self.check([paragraph()], 0, "--expected-pages", "2")["page_quota_ok"])
        self.assertEqual(self.check([paragraph()], 0, "--expected-pages", "1", "--strict")["status"], "pass")

    def test_blank_title_and_missing_coverage(self):
        for page in ([], [(55, 710, "Conclusion")]):
            report = self.check([page], 1, "--strict", "--expected-pages", "1", "--target-bottom-y", "710", "--min-last-line-ratio", ".5")
            self.assertTrue(report["unknown_checks"])
        report = self.check([[], paragraph()], 1, "--strict", "--expected-pages", "2", "--target-bottom-y", "710")
        self.assertEqual(report["status"], "unknown")

    def test_double_column_alignment(self):
        args = ("--strict", "--expected-pages", "1", "--target-bottom-y", "710")
        good = paragraph(55, 108, HALF) + paragraph(335, 108, HALF)
        self.assertEqual(self.check([good], 0, *args)["status"], "pass")
        bad = paragraph(55, 108, HALF) + paragraph(335, 408, HALF)
        report = self.check([bad], 1, *args)
        self.assertEqual(report["pages"][0]["column_bottom_delta_pt"], 300)
        self.assertTrue(any("differ" in failure for failure in report["failures"]))
        self.check([bad], 1, *args, "--bottom-tolerance", "301")
        self.check([bad], 0, *args, "--bottom-tolerance", "301", "--max-column-delta", "300")

    def test_full_width_denominator(self):
        lines = paragraph(55, 700) + [(55, 600, NARROW), (55, 588, NARROW), (55, 576, TAIL)]
        inferred = self.check([lines], 1, "--strict", "--expected-pages", "1", "--target-bottom-y", "218", "--min-last-line-ratio", ".5")
        forced = self.check([lines[3:]], 1, "--strict", "--expected-pages", "1", "--columns", "1",
                            "--text-width", "486", "--target-bottom-y", "218", "--min-last-line-ratio", ".5")
        for report in (inferred, forced):
            self.assertEqual(report["short_last_line_count"], 1)
            self.assertAlmostEqual(report["short_last_lines"][0]["ratio"], 38/81, places=3)

    def test_shared_page_and_stale_boundary(self):
        page = paragraph(55, 208) + [(55, 84, "References")]
        args = ("--strict", "--expected-pages", "1", "--scope", "body", "--body-end-page", "1",
                "--body-end-column", "single", "--target-bottom-y", "610")
        report = self.check([page], 0, *args, "--body-end-y", "609.57")
        self.assertEqual(report["pages"][0]["end_line"]["text"], FULL)
        report = self.check([page], 1, *args, "--body-end-y", "620")
        self.assertTrue(report["unknown_checks"])

    def test_body_ends_left(self):
        page = paragraph(55, 108, HALF) + paragraph(335, 108, HALF)
        report = self.check([page], 1, "--strict", "--expected-pages", "1", "--scope", "body",
                            "--body-end-page", "1", "--body-end-column", "left", "--target-bottom-y", "710")
        self.assertTrue(any("left column" in failure for failure in report["failures"]))

    def test_page_limit_does_not_require_fill_or_alignment(self):
        page = paragraph(55, 108, HALF) + paragraph(335, 408, HALF)
        self.assertEqual(self.check([page], 0, "--strict", "--max-pages", "2")["status"], "pass")
        report = self.check([page], 1, "--strict", "--max-column-delta", "3")
        self.assertTrue(any("differ" in msg for msg in report["failures"]))

    def test_optional_ending_width(self):
        page = [(55, 600, FULL), (55, 588, FULL), (55, 576, TAIL)]
        self.assertEqual(self.check([page], 0, "--strict", "--max-pages", "1")["short_last_line_count"], 0)
        self.assertEqual(self.check([page], 1, "--strict", "--min-last-line-ratio", ".6")["short_last_line_count"], 1)

    def test_optional_english_words(self):
        page = [(55, 600, FULL), (55, 588, FULL), (55, 576, "Reproducibility generalization interpretability")]
        report = self.check([page], 0, "--strict", "--min-last-line-ratio", ".5")
        self.assertEqual(report["short_last_line_count"], 0)
        result = self.check([page], 1, "--strict", "--min-last-line-words", "4")
        tail = result["short_last_lines"][0]
        self.assertEqual(tail["english_word_count"], 3)
        self.assertTrue(tail["short_by_words"])
        self.assertFalse(tail["short_by_width"])
        self.check([page], 0, "--strict", "--min-last-line-words", "3")

    def test_early_equal_bottoms(self):
        early = paragraph(55, 408, HALF) + paragraph(335, 408, HALF)
        report = self.check([early], 1, "--strict", "--expected-pages", "1", "--target-bottom-y", "710")
        self.assertEqual(report["pages"][0]["column_bottom_delta_pt"], 0)
        self.assertEqual(len(report["failures"]), 2)


if __name__ == "__main__":
    unittest.main()
