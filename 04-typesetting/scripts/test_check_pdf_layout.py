"""Run with python -B -m unittest discover -s scripts -p test_check_pdf_layout.py."""
from __future__ import annotations

import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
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


def make_pdf(path, pages, artwork=""):
    """Write real PDF pages with 10pt Courier (6pt per character), no Python dependencies."""
    kids = " ".join(f"{4 + i * 2} 0 R" for i in range(len(pages)))
    objects = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        f"<< /Type /Pages /Kids [{kids}] /Count {len(pages)} >>",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Courier >>",
    ]
    for lines in pages:
        stream = artwork + "".join(f"BT /F1 10 Tf {x} {y} Td ({txt}) Tj ET\n" for x, y, txt in lines)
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


class TemplateTests(unittest.TestCase):
    @staticmethod
    def page(lines):
        blocks = "".join(
            f'<block xMin="{x}" xMax="{x+w}"><line xMin="{x}" xMax="{x+w}" '
            f'yMin="{y}" yMax="{y+8}"><word>{text}</word></line></block>'
            for x, y, w, text in lines)
        return audit.strip_ns(f'<page width="612" height="792">{blocks}</page>')

    def test_footer_ruler_and_in_column_numbers(self):
        lines = [(20, 670 + 12*i, 16, str(i)) for i in range(5)]
        lines += [(55, 705, 10, "1"), (335, 705, 100, "Final words"), (295, 733, 6, "1")]
        report = audit.audit_pages([self.page(lines)], 1, 0, columns=2, target_bottom_y=713)
        self.assertEqual(report["status"], "pass")
        page = report["pages"][0]
        self.assertEqual(page["left_bottom"]["text"], "1")
        self.assertEqual(page["excluded_lines"], {"page_number": 1, "line_number": 5})

    def test_numbered_items_share_one_block_with_hanging_indents(self):
        def row(x, width, text):
            return dict(xMin=x, xMax=x + width, yMin=100, yMax=109, text=text, words=text.split())
        lines = [row(55, 240, "(1) The first contribution"), row(75, 220, FULL), row(75, 115, TAIL),
                 row(55, 240, "(2) The second contribution"), row(75, 70, "a short ending")]
        tails = audit.paragraph_tails(lines, 240, 1, .50, 4)
        self.assertEqual([t["reference_width_pt"] for t in tails], [220, 220])
        self.assertEqual([t["short"] for t in tails], [False, True])
        self.assertEqual(tails[1]["english_word_count"], 3)

    def test_inset_abstract_is_measured_against_its_actual_width(self):
        page = self.page([(130, 100, 60, "Abstract"), (55, 170, 90, "1. Introduction")])
        page.append(audit.strip_ns(
            '<block xMin="75" xMax="275"><line xMin="75" xMax="275" yMin="120" yMax="129">'
            '<word>First</word><word>complete</word><word>line</word></line>'
            '<line xMin="75" xMax="179" yMin="132" yMax="141">'
            '<word>Last</word><word>four</word><word>words</word><word>here.</word></line></block>'))
        report = audit.audit_pages([page], 1, .50, columns=2, column_width=240, text_width=500,
                                   text_left=55, template="icml", min_last_line_words=4)
        self.assertEqual(report["measured_paragraphs"], 1)
        self.assertEqual(report["paragraphs"][0]["reference_width_pt"], 200)
        self.assertEqual(report["paragraphs"][0]["ratio"], .52)
        self.assertEqual(report["short_last_line_count"], 0)

    def test_anonymous_notice_requires_template_and_keeps_ordinary_footnotes(self):
        page = self.page([(56, 630, 4, "1"), (61, 638, 3, "1"),
                          (65, 640, 200, "Anonymous Institution, Anonymous City"),
                          (55, 652, 200, "Anonymous Country. Correspondence to: Anonymous Author"),
                          (55, 670, 200, "Preliminary work. Under review by ICML"),
                          (55, 690, 200, "A real footnote about the dataset.")])
        self.assertEqual(audit.audit_pages([page], 1, 0)["pages"][0]["excluded_lines"], {})
        info = audit.audit_pages([page], 1, 0, template="icml")["pages"][0]
        self.assertEqual(info["excluded_lines"], {"anonymous_notice": 3, "anonymous_marker": 1})
        self.assertEqual(info["end_line"]["text"], "A real footnote about the dataset.")
        ordinary = self.page([(55, 640, 200, "Anonymous Institution, Anonymous City")])
        self.assertFalse(audit.audit_pages([ordinary], 1, 0, template="icml")["pages"][0]["excluded_lines"])

    def test_exact_two_lines_and_template_skip_are_bounded(self):
        page = self.page([(55, 100, 80, "Abstract"), (55, 150, 110, "1. Introduction")])
        def scan(gap, template):
            info = {"page": 1, "widths_pt": {"wide": 500, "left": 240, "right": 240}, "end_column": "right"}
            report = {"pages": [info], "checked_pages": 1, "body_end_y": None, "failures": []}
            pixels = bytearray(1224 * 1584)
            pixels[(300 - int(gap * 2))*1224:300*1224] = b"\xff" * (int(gap * 2)*1224)
            with patch.object(audit.shutil, "which", return_value="renderer"), \
                    patch.object(audit, "render_gray", return_value=(pixels, 1224)):
                audit.check_whitespace(report, [page], None, "extractor", limit=2, pitch=12,
                                       first_page_top=None, text_left=55, text_top=80, target_bottom_y=700,
                                       template=template)
            return info
        self.assertFalse(scan(24, None)["blank_gaps"])
        self.assertEqual(len(scan(24.5, None)["blank_gaps"]), 2)
        measured = scan(25, "icml")
        self.assertEqual(measured["template_spaces"][0]["column"], "left")
        self.assertEqual([g["column"] for g in measured["blank_gaps"]], ["right"])
        self.assertEqual(len(scan(40, "icml")["blank_gaps"]), 2)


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
        with patch.object(audit, "render_gray", side_effect=AssertionError("Unexpected rendering")):
            report = self.check([page], 0, "--strict", "--max-pages", "2")
            self.assertEqual(report["status"], "pass")
            self.assertNotIn("max_blank_lines", report)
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

    geometry = ("--columns", "1", "--text-left", "55", "--text-top", "677", "--text-width", "486",
                "--line-pitch", "12", "--target-bottom-y", "710", "--strict")

    def test_unavailable_renderer_is_inconclusive(self):
        with patch.object(audit.shutil, "which", return_value=None):
            report = self.check([paragraph()], 1, "--expected-pages", "1", "--final-layout", *self.geometry)
        self.assertEqual(report["status"], "unknown")
        self.assertIn("pdftoppm", report["unknown_checks"][0])

    def test_redirected_json_keeps_unicode_under_legacy_encoding(self):
        # StandardEncoding octal 243 is the pound sign.
        make_pdf(self.path, [[(55, 100, r"Example \243")]])
        result = subprocess.run([sys.executable, "-B", audit.__file__, str(self.path), "--json", "--max-pages", "1"],
                                capture_output=True, env=dict(os.environ, PYTHONIOENCODING="ascii"), timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout.decode("utf-8"))["pages"][0]["end_line"]["text"], "Example £")

    @unittest.skipUnless(audit.shutil.which("pdftoppm"), "needs pdftoppm")
    def test_final_scan_covers_earlier_columns_and_stops_at_body(self):
        first = paragraph(55, 156, HALF) + paragraph(335, 156, HALF) + [(335, 84, HALF)]
        final = [(x, y, HALF) for x in (55, 335) for y in range(156, 83, -12)]
        args = ("--final-layout", "--columns", "2", "--text-left", "55", "--text-top", "627",
                "--text-width", "496", "--column-width", "216", "--line-pitch", "12",
                "--target-bottom-y", "710", "--expected-pages", "2", "--strict", "--scope", "body",
                "--body-end-page", "2", "--body-end-column", "right", "--body-end-y", "709.57")
        report = self.check([first, final + [(335, 52, "References")], []], 1, *args)
        self.assertEqual((report["min_last_line_ratio"], report["min_last_line_words"]), (.5, 4))
        self.assertEqual(report["blank_gap_count"], 2)
        self.assertEqual([(g["column"], g["position"]) for g in report["pages"][0]["blank_gaps"]],
                         [("left", "bottom"), ("right", "internal")])
        self.assertEqual(report["pages"][1]["inspected_bounds_pt"]["right"][-1], 709.57)
        self.assertEqual(report["pages"][1]["end_line"]["text"], HALF)
        self.assertEqual(len(report["pages"]), 2)

    @unittest.skipUnless(audit.shutil.which("pdftoppm"), "needs pdftoppm")
    def test_vector_ink_and_title_reservation(self):
        args = ("--expected-pages", "1", "--final-layout", *self.geometry,
                "--text-top", "520", "--first-page-top", "565")
        body = paragraph(55, 220) + paragraph()
        report = self.check([body], 1, *args)
        self.assertEqual(report["blank_gap_count"], 1)
        make_pdf(self.path, [body], artwork="55 120 400 60 re f\n")
        code, report, err = run_cli(self.path, *args)
        self.assertEqual(code, 0, (err, report))
        self.assertEqual(report["blank_gap_count"], 0)


if __name__ == "__main__":
    unittest.main()
