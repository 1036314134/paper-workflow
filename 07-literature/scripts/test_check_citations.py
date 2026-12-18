"""Self-contained tests with fictitious local references."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from tex_scan import scan

ENTRY = r'@article{one, title={A {nested, title}}, year=2020, doi={10.0000/EX}}'


class CitationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.write("refs.bib", ENTRY)
        self.write("main.tex", r"Signal is absent \cite{one}.")

    def write(self, name, data):
        (self.root / name).write_text(data, encoding="utf-8")

    def run_cli(self, *args, code=0, bib_only=False):
        before = {p: p.read_bytes() for p in self.root.iterdir()}
        proc = subprocess.run([sys.executable, "-X", "utf8", "-B",
                               str(Path(__file__).with_name("check_citations.py")),
                               *([] if bib_only else ["main.tex"]), *args, "--json"], cwd=self.root,
                              capture_output=True, encoding="utf-8")
        self.assertEqual(proc.returncode, code, (proc.stderr, proc.stdout))
        self.assertEqual(before, {p: p.read_bytes() for p in self.root.iterdir()})
        return json.loads(proc.stdout)

    def test_real_lines_and_comments(self):
        self.write("main.tex", r"""% \cite{bad}
\begin{document}
\verb|\cite{x}| and \begin{verbatim}\cite{v}\end{verbatim}
Rate 50\% \citep*[see][p. 2]{one,other}. % \cite{ignore}
\end{document}""")
        report = self.run_cli("--bib", "refs.bib", code=1)
        self.assertEqual([(r["key"], r["line"]) for r in report["citations"]], [("one", 4), ("other", 4)])
        self.assertEqual(report["missing"][0]["key"], "other")

    def test_nested_duplicates(self):
        self.write("other.bib", r'@book(two,title="A nested, Title",doi="https://doi.org/10.0000/ex")')
        report = self.run_cli("--bib", "refs.bib", "other.bib", code=1)
        self.assertEqual({r["by"] for r in report["duplicates"]}, {"doi", "title"})
        self.assertEqual(report["unused_candidates"], ["two"])
        self.write("other.bib", "@misc{one,year=2022}")
        self.assertEqual(self.run_cli("--bib", "other.bib", "--bib", "refs.bib", code=1)
                         ["duplicates"][0]["by"], "key")

    def test_nocite(self):
        self.write("main.tex", r"\nocite{*}")
        report = self.run_cli("--bib", "refs.bib")
        self.assertEqual(report["unused_candidates"], [])
        self.assertEqual(report["external_existence"], "not_checked")

    def test_bib_only(self):
        report = self.run_cli("--bib", "refs.bib", bib_only=True)
        self.assertEqual(report["mode"], "bibliography_only")
        self.assertEqual(report["unused_candidates"], [])

    def test_missing_file_and_malformed_data(self):
        self.run_cli("--bib", "missing.bib", code=2)
        for b in ("", "@article{abc, title={Bad}", "unparsed", "@article{a,bad}",
                  ENTRY + "\n@article oops"):
            self.write("refs.bib", b)
            self.run_cli("--bib", "refs.bib", code=2)

    def test_input_must_be_explicit(self):
        self.write("main.tex", r"\input{part}")
        self.write("part.tex", r"\cite{one}")
        self.assertFalse(self.run_cli("--bib", "refs.bib", code=2)["citations"])
        report = self.run_cli("part.tex", "--bib", "refs.bib")
        self.assertEqual(report["citations"][0]["file"], "part.tex")

    def test_embedded_names_never_probe_filesystem(self):
        self.write("main.tex", r"""\input{./part}
\include{unlisted}
\subfile{//example.invalid/share/hidden.tex}
\input{C:/unlisted.tex}
\input{ }""")
        main = self.root / "main.tex"
        with patch.object(Path, "resolve", side_effect=AssertionError("unexpected resolve")), \
             patch.object(Path, "stat", side_effect=AssertionError("unexpected stat")):
            self.assertEqual(len(scan(main)[2]), 5)
            gaps = scan(main, {self.root / "part.tex"})[2]
            self.assertEqual([g["line"] for g in gaps], [2, 3, 4, 5])

    def test_unrecognized(self):
        for value in (r"\customcite{x}", r"\cite{\identifier}", r"\cite{}", r"\input x"):
            self.write("main.tex", value)
            self.assertTrue(self.run_cli("--bib", "refs.bib", code=2)["unchecked"])

    def test_evidence_does_not_judge_semantics(self):
        self.write("e.json", json.dumps([dict(key="one", claim="Signal is absent",
                                              excerpt="Signal is present")]))
        self.write("local.txt", "Signal is\npresent.")
        args = ["--bib", "refs.bib", "--evidence", "e.json"]
        self.run_cli(*args, code=2)
        report = self.run_cli(*args, "--source", "one=local.txt")
        self.assertEqual(report["evidence"][0]["excerpt_matches"], 1)
        self.assertEqual(report["evidence"][0]["semantic_support"], "not_assessed")
        self.write("local.txt", "Signal is present. Signal is present.")
        self.run_cli(*args, "--source", "one=local.txt", code=1)
        self.write("local.txt", "Different passage.")
        self.run_cli(*args, "--source", "one=local.txt", code=1)

    def test_unavailable_context(self):
        self.write("e.json", json.dumps([dict(key="one", claim="Different claim", excerpt="Text")]))
        self.write("local.txt", "Text")
        report = self.run_cli("--bib", "refs.bib", "--evidence", "e.json", "--source", "one=local.txt", code=1)
        self.assertEqual(report["evidence"][0]["claim_locations"], [])


if __name__ == "__main__":
    unittest.main()
