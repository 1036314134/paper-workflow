"""Run with python -B 01-writing/scripts/test_terminology_banlist.py."""
import json
from pathlib import Path
import os
import subprocess
import sys
import tempfile
import unittest
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import terminology_banlist as tb


class TerminologyTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name) / "docs"
        self.root.mkdir()
        self.home = self.root.parent / "local"
        self.table = self.home / "terminology.md"
        self.rows = []
        for en, zh, level, exc in [
            ("sampleword", "示例词", "strict", "-"),
            ("widget, widget panel, title bar", "部件, 标准部件", "review", "widget factory, widget factories"),
            ("-", "示例{n}节", "style", "-"),
        ]:
            row = dict.fromkeys(tb.COLUMNS, "-")
            row.update(id=tb.next_id(self.rows), ban_en=en, ban_zh=zh, level=level,
                       reason="synthetic fixture", exceptions=exc)
            self.rows.append(row)
        tb.save_banlist("# Fixture\n\n", self.rows, "\n", self.table)

    def sample(self, text, name="main.tex"):
        path = self.root / name
        path.write_text(text, encoding="utf-8")
        return path

    def run_cli(self, *args, code=0, home=None):
        p = subprocess.run([sys.executable, "-B", str(Path(tb.__file__).resolve()), *map(str, args)],
                           cwd=self.root, capture_output=True, encoding="utf-8",
                           env=dict(os.environ, PAPER_WORKFLOW_HOME=str(home or self.home)))
        self.assertEqual(p.returncode, code, (p.stdout, p.stderr))
        return p.stdout

    def scan(self, *paths, code=0):
        result = json.loads(self.run_cli("scan", *paths, "--json", code=code))
        self.assertEqual(result["exit_code"], code)
        return result

    def test_read_only_empty_and_first_add(self):
        home = self.root.parent / "fresh"
        table = home / "terminology.md"
        doc = self.sample("A sampleword")
        self.assertEqual(json.loads(self.run_cli("list", "--json", home=home)), [])
        result = json.loads(self.run_cli("scan", doc, "--json", home=home))
        self.assertEqual(result["active_rules"], 0)
        self.assertEqual(result["counts"]["scanned"], 1)
        self.assertIn("extraction only", self.run_cli("scan", doc, home=home))
        self.run_cli("scan", self.root / "missing.tex", home=home, code=2)
        self.assertFalse(home.exists())
        self.run_cli("add", "--en", "sampleword", "--reason", "test", "--level", "strict", home=home)
        self.assertTrue(table.is_file())
        self.run_cli("scan", doc, home=home, code=1)
        self.assertEqual(json.loads(self.run_cli("scan", doc, "--lang", "zh", "--json", home=home))["active_rules"], 0)
        self.run_cli("remove", "--id", "T001", home=home)
        self.assertEqual(tb.load_banlist(table)[1], [])

    def test_typo_in_override_is_an_error(self):
        self.run_cli("--file", self.root / "absent.md", "scan", self.sample("example"), code=2)

    def test_no_relative_default_home(self):
        self.run_cli("add", "--en", "example", "--reason", "test", home="relative", code=2)
        self.assertFalse((self.root / "relative").exists())

    def test_directory_scan_ignores_active_table(self):
        rules = self.root / "local.md"
        self.run_cli("--file", rules, "add", "--en", "example", "--level", "strict", "--reason", "test")
        self.sample("The text is readable.")
        result = json.loads(self.run_cli("--file", rules, "scan", self.root, "--json"))
        self.assertEqual(result["counts"]["scanned"], 1)
        self.assertEqual(result["findings"], [])

    def test_package_protected(self):
        from unittest.mock import patch
        with patch.object(tb, "SKILL_DIR", self.root):
            with self.assertRaises(ValueError):
                tb.save_banlist("", self.rows, "", self.root / "nested" / "terms.md")
            self.assertFalse((self.root / "nested").exists())

    def test_levels(self):
        f = self.sample("文中包含示例词。The widget changes. 见示例3节。")
        counts = self.scan(f, code=1)["counts"]
        self.assertEqual([counts[k] for k in tb.LEVELS], [1, 1, 1])

    def test_exempt_in_context_only(self):
        f = self.sample("Visit a Widget\nfactory or widget factories.\nThe widget is green.")
        report = self.scan(f)
        self.assertEqual(report["counts"]["review"], 1)
        self.assertEqual(report["findings"][0]["locations"], ["L3"])

    def test_numbered_pattern(self):
        f = self.sample("本节含三个示例。", "sample.md")
        self.assertEqual(self.scan(f)["findings"], [])
        f = self.sample("示例 1节、示例三节、示例2.1节")
        self.assertEqual(self.scan(f)["counts"]["style"], 3)

    def test_no_nested_or_identifier_matches(self):
        f = self.sample("使用widget panel。A widget_data record and title\nbar.\n标准部件。")
        result = tb.scan_file(f, self.rows)
        self.assertEqual({r["term"] for r in result}, {"widget panel", "title bar", "标准部件"})
        self.assertEqual(sum(r["count"] for r in result), 3)
        self.assertEqual(len(tb.scan_file(f, self.rows, "zh")), 1)

    def test_ignored_source_fields(self):
        f = self.sample(r"""Data in \cite{widget}, \ref{sampleword}, \texttt{./sampleword/labels},
\url{https://example.test/widget}, ./widget/demo.txt and \verb|sampleword|. % widget
\begin{verbatim}
widget
\end{verbatim}
\caption{The comparison is complete.}""")
        m = self.sample("A [reference](./widget/file) and \x60sampleword\x60 [@widget].\n"
                        "\x60\x60\x60python\nwidget\n\x60\x60\x60\nVisible text.", "article.md")
        self.assertEqual(self.scan(f, m)["findings"], [])

    def test_missing_empty_unreadable_and_mixed(self):
        bad = self.root / "bad.tex"
        bad.write_bytes(b"\xff")
        empty = self.root / "empty"
        empty.mkdir()
        masked = self.sample("% just a comment", "blank.tex")
        png = self.sample("", "figure.png")
        good = self.sample("正文含有示例词一词。")
        report = self.scan(self.root / "missing.tex", bad, empty, masked, png, good, code=2)
        self.assertEqual(report["counts"]["incomplete"], 5)
        self.assertEqual(report["counts"]["strict"], 1)
        self.assertEqual(report["counts"]["scanned"], 1)
        self.assertIn("Incomplete", self.run_cli("scan", empty, code=2))

    def test_eps_is_partial_even_with_legible_prose(self):
        f = self.sample("%!PS-Adobe-3.0 EPSF-3.0\n(widget) show\n", "plot.eps")
        report = self.scan(f, code=2)
        self.assertEqual(report["coverage"][0]["status"], "partial")
        self.assertEqual(report["findings"][0]["term"], "widget")
        f = self.sample("%!PS-Adobe-3.0 EPSF-3.0\n/A glyphshow\n", "outlined.eps")
        self.assertEqual(self.scan(f, code=2)["counts"]["scanned"], 0)

    def test_office_text_runs_and_corruption(self):
        doc, slide = self.root / "text.docx", self.root / "figure.pptx"
        with zipfile.ZipFile(doc, "w") as z:
            z.writestr("word/document.xml", '<w:p xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                       '<w:r><w:t>wi</w:t></w:r><w:r><w:t>dget</w:t></w:r></w:p>')
        with zipfile.ZipFile(slide, "w") as z:
            z.writestr("ppt/slides/slide1.xml", '<a:p xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
                       '<a:r><a:t>wi</a:t></a:r><a:r><a:t>dget</a:t></a:r></a:p>')
        self.assertEqual(self.scan(doc, slide)["counts"]["review"], 2)
        self.assertEqual(self.scan(self.sample("broken", "bad.pptx"), code=2)["counts"]["incomplete"], 1)

    def test_directory_respects_explicit_scope(self):
        f = self.sample("A widget term.")
        archived = self.root / "working"
        archived.mkdir()
        old = self.sample("示例词", "working/old.tex")
        self.assertEqual(self.scan(self.root, f)["counts"]["scanned"], 1)
        self.assertEqual(self.scan(old, code=1)["counts"]["strict"], 1)

    def test_custom_rules_round_trip(self):
        rules = self.root / "custom.md"
        tb.save_banlist("# Local\n\n", self.rows, "\n", rules)
        before, rows, after = tb.load_banlist(rules)
        args = ("--file", rules)
        self.run_cli(*args, "add", "--en", "newterm", "--zh", "自拟词", "--level", "strict",
                     "--reason", "test", "--exceptions", "newterm test")
        self.run_cli(*args, "add", "--upsert", "--en", "newterm", "--reason", "revised")
        records = json.loads(self.run_cli(*args, "list", "--query", "newterm", "--level", "strict", "--json"))
        self.assertEqual(records[0]["ban_zh"], "自拟词")
        f = self.sample("newterm test, newterm.")
        report = json.loads(self.run_cli(*args, "scan", f, "--json", code=1))
        self.assertEqual(report["counts"]["strict"], 1)
        code = records[0]["id"]
        self.run_cli(*args, "update", "--id", code, "--level", "style")
        self.assertEqual(json.loads(self.run_cli(*args, "scan", f, "--json"))["counts"]["style"], 1)
        self.run_cli(*args, "remove", "--id", code)
        self.assertEqual(tb.load_banlist(rules), (before, rows, after))

    def test_legacy_table_defaults_do_not_depend_on_id(self):
        path = self.sample(tb.START_MARKER + "\n| T001 | test | old | - | example | - | - |\n"
                           + tb.END_MARKER, "legacy.md")
        row = tb.load_banlist(path)[1][0]
        self.assertEqual((row["level"], row["exceptions"]), ("review", "-"))

    def test_malformed_table_never_clears(self):
        malformed = self.sample(tb.START_MARKER + "\n| T100 | x |\n" + tb.END_MARKER, "broken.md")
        f = self.sample("Sample text.")
        result = json.loads(self.run_cli("--file", malformed, "scan", f, "--json", code=2))
        self.assertIn("error", result)


if __name__ == "__main__":
    unittest.main()
