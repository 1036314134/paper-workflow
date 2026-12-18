"""Run with python -B 01-writing/scripts/test_check_revision.py."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


class RevisionTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def check(self, before, after, *args, code=1, suffix=".tex"):
        paths = [self.root / (name + suffix) for name in ("before", "after")]
        for path, text in zip(paths, (before, after)):
            path.write_text(text, encoding="utf-8")
        proc = subprocess.run([sys.executable, "-X", "utf8", "-B",
                               str(Path(__file__).with_name("check_revision.py")),
                               *paths, *args, "--json"], cwd=self.root, capture_output=True, encoding="utf-8")
        self.assertEqual(proc.returncode, code, (proc.stderr, proc.stdout))
        self.assertEqual([f.read_text(encoding="utf-8") for f in paths], [before, after])
        return json.loads(proc.stdout)

    def test_numbers_and_signs(self):
        report = self.check(r"Result: -3.1e-2; \geq 96\%.", "Result: 3.1e-2; ≥96%.", suffix=".txt")
        self.assertEqual({r["value"] for r in report["differences"]["numbers"]},
                         {"-3.1e-2", "3.1e-2"})

    def test_changed_order(self):
        rows = self.check("A 2, B 5", "A 5, B 2")["differences"]["numbers"]
        self.assertEqual(rows[0]["reason"], "order_changed")

    def test_spaces_after_signs(self):
        diff = self.check("Value $- 0.23$", "Value $0.23$")["differences"]
        self.assertEqual({r["value"] for r in diff["numbers"]}, {"-0.23", "0.23"})
        self.check(r"$<\, -\,0.23$, $+\thinspace 5$, $\pm\,2$", "$<-0.23$, $+5$, $±2$", code=0)
        self.check("Value −\t.23", "Value + 0.23", suffix=".txt")

    def test_citations_move(self):
        diff = self.check(r"One \cite{src}. Two.", r"One. Two \cite{src}.")
        self.assertEqual(diff["differences"]["citations"][0]["after"][0]["sentence"], 2)
        self.check("One \\cite{src}.\nMore.", "One\n\\cite{src}. More.", code=0)

    def test_citation_swap_and_nocite(self):
        self.check(r"One \cite{a,b}", r"One \cite{b,a}")
        self.check(r"One \cite{a}", r"One \nocite{a}")

    def test_bilingual(self):
        report = self.check(r"Error $\leq 8\%$ \citep{r2}.", r"误差 $≤8\%$ \citep{r2}。",
                            "--pair", "Error=误差", "--bilingual", code=0)
        self.assertEqual(report["mode"], "bilingual")
        self.assertEqual(report["semantic_fidelity"], "not_assessed")

    def test_literal_terms(self):
        diff = self.check("A+ and A+", "A+", "--protect", "A+")["differences"]
        self.assertEqual(diff["protected_terms"][0]["before"], [1, 1])
        self.check("No.", "No.", "--protect", "Missing")
        self.check("text", "text", "--pair", "missing", code=2)

    def test_translation_blocks(self):
        info = self.check(r"\section{Results}\begin{table}A\end{table}",
                          r"\section{结果}", "--bilingual")
        self.assertEqual(info["differences"]["translation_blocks"][0]["value"], "table")

    def test_label_and_figure_file(self):
        report = self.check(r"\ref{fig:a1} \includegraphics[width=2cm]{plot8}",
                            r"\ref{fig:a2} \includegraphics[width=3cm]{plot9}")
        self.assertTrue(report["differences"]["labels_and_refs"])
        self.assertEqual(report["before"]["numbers"], [])

    def test_hidden_and_incomplete(self):
        self.check("A % 14\nB", "A % 3\nB", code=0)
        self.check(r"\input{x}", "Text", code=2)
        self.check("A", " ", code=2)
        self.check("A", "B", suffix=".docx", code=2)


if __name__ == "__main__":
    unittest.main()
