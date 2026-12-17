"""Disposable mixed-layout sources. No project, network, Git commits or history changes."""
from copy import deepcopy
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import migrate_workspace as migration


class MigrationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.old = self.base / "旧 研究"
        self.new = self.base / "新 workspace"
        self.spec = {
            "repository": "example/Private", "code": "Demo", "code_url": "https://github.com/example/Demo.git",
            "paper": "papers/VenueB",
            "papers": {"papers/VenueB": {"from": "paper/manuscript", "pdf_prefix": "Demo_VenueB"}},
        }
        self.write("paper/manuscript/main.tex", b"\\documentclass{article}\n")

    def write(self, rel, data=b"test\n"):
        p = self.old / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
        return p

    def command(self, *flags):
        path = self.base / "mapping.json"
        path.write_text(json.dumps(self.spec), encoding="utf-8")
        proc = subprocess.run([sys.executable, "-B", migration.__file__, "--source", self.old,
                               "--target", self.new, "--spec", path, *flags], capture_output=True)
        result = json.loads(proc.stdout)
        self.assertEqual(proc.returncode, 2 if result["status"] == "blocked" else 0)
        return result

    def test_multivenue_git_ignored_materials_and_repeat(self):
        self.spec["papers"]["papers/VenueB"]["source"] = "papers/VenueA"
        self.spec["papers"]["papers/VenueA"] = {
            "pdf_prefix": "Demo_VenueA", "status": "rejected", "from": "venue-a",
            "rounds": {"round-01": {"sent": "20261201v3", "revised": "20261201v10"}},
            "submissions": {"initial": {"date": "2026-12-01", "version": "20261201v3"}}}
        for name in ("main.tex", "review/round-01/reviews.md",
                     "review/round-01/response.md", "submissions/initial/uploaded.pdf", "supplement/supplement.tex"):
            self.write("venue-a/" + name)
        self.write("venue-a/working/manuscript_backups/commented.docx")
        for version in (3, 10):
            for end in ("pdf", "docx"):
                self.write(f"venue-a/Demo_VenueA_20261201_v{version}.{end}")
        self.write("experiments/runs/run-1/ignored.bin")
        self.write(".gitignore", b"*.bin\n")
        self.write("paper/manuscript/figures/old.eps")
        self.write("src/model.py", b"def demo(): return 3\n")
        self.spec["map"] = {".gitignore": "archive/inbox/config/previous.gitignore", "src/": "Demo/src/"}
        for root in (self.old, self.old / "paper"):
            for args in (("init", "-q"), ("add", "--", ".gitignore" if root == self.old else "manuscript/main.tex")):
                migration.audit.stdout(migration.audit.git(root, *args))
        self.write("paper/manuscript/main.tex", b"Edited working tree")
        previous = migration.inspect_tree(self.old)
        report = self.command()
        self.assertEqual(report.get("status"), "preview", report)
        self.assertEqual(len(report["inventory"]["repositories"]), 2)
        self.assertTrue(report["inventory"]["repositories"][1]["index_sha256"])
        self.assertFalse(self.new.exists())
        copied = self.command("--apply", "--expect", report["fingerprint"])
        self.assertEqual(copied["status"], "copied", copied)
        self.assertFalse(copied["git_history_copied"])
        self.assertEqual((self.new / "papers/VenueB/main.tex").read_bytes(), b"Edited working tree")
        self.assertTrue((self.new / "experiments/runs/run-1/ignored.bin").is_file())
        self.assertTrue((self.new / "Demo/src/model.py").is_file())
        self.assertFalse((self.new / ".git").exists())
        self.assertFalse((self.new / "paper/.git").exists())
        venue = self.new / "papers/VenueA"
        self.assertTrue((venue / "backups/commented.docx").is_file())
        self.assertEqual(len(list((venue / "backups").iterdir())), 3)
        self.assertTrue((venue / "Demo_VenueA_20261201_v10.docx").is_file())
        self.assertTrue((venue / "Demo_VenueA_20261201_v10.pdf").is_file())
        self.assertTrue((venue / "backups/Demo_VenueA_20261201_v3.pdf").is_file())
        self.assertEqual(json.loads((venue / "review/round-01/round.json").read_bytes())["sent"], "20261201v3")
        self.assertIn("uploaded.pdf", (venue / "submissions/initial/submission.md").read_text(encoding="utf-8"))
        self.assertEqual(copied["local_audit"]["status"], "pass")
        self.assertIn("VenueA", (self.new / "papers/README.md").read_text(encoding="utf-8"))
        self.assertEqual(self.command("--verify")["status"], "verified")
        snapshot = migration.inspect_tree(self.new)
        self.assertEqual(self.command("--apply")["status"], "verified")
        self.assertEqual(migration.inspect_tree(self.new), snapshot)
        self.assertEqual(migration.inspect_tree(self.old), previous)

    def test_poster_sources_and_local_exports_preserved(self):
        assets = {"A0/海报.pptx": b"editable", "A0/assets/plot.png": b"plot",
                  "exports/print.pdf": b"print", "exports/preview.png": b"preview"}
        for name, data in assets.items():
            self.write("paper/manuscript/poster/" + name, data)
        report = migration.migrate(self.old, self.new, self.spec, apply=True)
        self.assertEqual(report["status"], "copied", report)
        self.assertEqual(report["local_audit"]["status"], "pass")
        for name, data in assets.items():
            self.assertEqual((self.new / "papers/VenueB/poster" / name).read_bytes(), data)
            self.assertEqual((self.old / "paper/manuscript/poster" / name).read_bytes(), data)
        self.assertEqual(migration.migrate(self.old, self.new, self.spec, verify=True)["status"], "verified")

    def test_mapping_and_dependency_repair(self):
        self.write("results/summary.csv", b"value\n1\n")
        self.write("figs/model.eps")
        self.write("paper/manuscript/main.tex", b"\\includegraphics[width=1cm]{figs/model.eps}\r\n")
        self.write("plot.py", b'file = "results/summary.csv"\n')
        self.spec["map"] = {"results/": "experiments/derived/ablation/", "plot.py": "scripts/papers/plot.py",
                            "figs/": "papers/VenueB/figures/"}
        with self.assertRaisesRegex(ValueError, "path|dependency"):
            migration.migrate(self.old, self.new, self.spec, apply=True)
        self.spec["rewrite"] = {"paper/manuscript/main.tex": {"figs/": "figures/"}}
        with self.assertRaisesRegex(ValueError, "Stale"):
            migration.migrate(self.old, self.new, self.spec, apply=True)
        self.assertFalse(self.new.exists())
        self.spec["rewrite"]["plot.py"] = {"results/": "experiments/derived/ablation/"}
        res = migration.migrate(self.old, self.new, self.spec, apply=True)
        self.assertEqual(res["status"], "copied")
        self.assertEqual((self.new / "papers/VenueB/main.tex").read_bytes(),
                         b"\\includegraphics[width=1cm]{figures/model.eps}\r\n")
        self.assertIn(b"ablation", (self.new / "scripts/papers/plot.py").read_bytes())

    def test_orphans_sensitive_files_duplicates_and_originals(self):
        self.write("secret/.env")
        self.write("old.txt", b"unique")
        self.write("same.txt", b"other")
        blocked = migration.migrate(self.old, self.new, self.spec, apply=True)
        self.assertEqual(blocked["unknown"], ["old.txt", "same.txt", "secret/.env"])
        self.spec["duplicates"] = {"same.txt": "old.txt"}
        self.spec["map"] = {"old.txt": "archive/inbox/annotations/old.txt", "secret/.env": "Demo/configs/renamed"}
        with self.assertRaisesRegex(ValueError, "duplicate"):
            migration.migrate(self.old, self.new, self.spec, apply=True)
        self.write("same.txt", b"unique")
        with self.assertRaisesRegex(ValueError, "Private machine"):
            migration.migrate(self.old, self.new, self.spec, apply=True)
        self.assertFalse(self.new.exists())
        self.spec["map"].pop("secret/.env")
        self.spec["retain_local"] = {"secret/.env": {"sha256": blocked["inventory"]["files"]["secret/.env"],
                                                    "reason": "Local machine credentials remain at source"}}
        result = migration.migrate(self.old, self.new, self.spec, apply=True)
        self.assertEqual(result["status"], "copied")
        self.assertEqual((self.new / "archive/inbox/annotations/old.txt").read_bytes(), b"unique")
        self.assertEqual((self.old / "same.txt").read_bytes(), b"unique")
        self.assertFalse((self.new / "secret").exists())

    def test_reject_aliases_overlaps_and_unsafe_targets(self):
        self.write("x")
        for dst in ("../escape", "Demo/../outside", ".git/config", "Demo/notes.docx", "Demo/tests/unsafe.py",
                    "docs/../xs", "archive/inbox/unknown/x", "papers/VenueB/main.tex",
                    "papers/VenueB/review/round-00/response.md", "papers/Journal/main.tex"):
            with self.subTest(dst=dst), self.assertRaises(ValueError):
                migration.migrate(self.old, self.new, dict(self.spec, map={"x": dst}), apply=True)
        for folder in (self.base, self.old, self.old / "subtree"):
            with self.assertRaisesRegex(ValueError, "independent"):
                migration.migrate(self.old, folder, self.spec, apply=True)
        self.assertFalse(self.new.exists())

    def test_detect_drift_and_refuse_overwrite(self):
        plan = migration.migrate(self.old, self.new, self.spec)
        self.write("paper/manuscript/main.tex", b"modified")
        with self.assertRaisesRegex(ValueError, "Preview"):
            migration.migrate(self.old, self.new, self.spec, apply=True, expect=plan["fingerprint"])
        self.assertFalse(self.new.exists())
        migration.migrate(self.old, self.new, self.spec, apply=True)
        file = self.new / "papers/VenueB/main.tex"
        file.write_bytes(b"person edit")
        (self.new / "unexpected").mkdir()
        for flags in (dict(apply=True), dict(verify=True)):
            with self.assertRaisesRegex(ValueError, "unexpected"):
                migration.migrate(self.old, self.new, self.spec, **flags)
        self.assertEqual(file.read_bytes(), b"person edit")

    def test_preserved_undetermined_edition_and_current_manuscript(self):
        old = "Demo_VenueB_20261101_v1_draft.pdf"
        self.write("paper/manuscript/" + old, b"older original")
        self.write("paper/manuscript/Demo_VenueB_20261201_v1.pdf")
        blocked = migration.migrate(self.old, self.new, self.spec, apply=True)
        self.assertEqual(blocked["unknown"], ["paper/manuscript/" + old])
        self.assertFalse(self.new.exists())
        self.spec["map"] = {"paper/manuscript/" + old: "papers/VenueB/backups/" + old}
        report = migration.migrate(self.old, self.new, self.spec, apply=True)
        self.assertEqual(report["status"], "copied")
        self.assertEqual((self.new / "papers/VenueB/backups" / old).read_bytes(), b"older original")

    def test_extra_source_requires_explicit_handling(self):
        extra = "paper/manuscript/main_draft.tex"
        source = self.write(extra, b"other draft")
        result = migration.migrate(self.old, self.new, self.spec, apply=True)
        self.assertEqual(result["unknown"], [extra])
        self.assertFalse(self.new.exists())
        self.assertEqual(source.read_bytes(), b"other draft")

    def test_document_ambiguity(self):
        first = self.write("paper/manuscript/comments.docx")
        self.write("paper/manuscript/editor.docx")
        with self.assertRaisesRegex(ValueError, "ambiguous"):
            migration.migrate(self.old, self.new, self.spec, apply=True)
        self.spec["papers"]["papers/VenueB"]["keep_word"] = first.name
        self.assertEqual(migration.migrate(self.old, self.new, self.spec, apply=True)["status"], "copied")
        self.assertTrue((self.new / "papers/VenueB/backups/editor.docx").is_file())

    def test_import_old_response_only_with_known_provenance(self):
        self.write("author-response.md")
        self.write("final.txt")
        self.spec["map"] = {"author-response.md": "papers/VenueB/review/round-01/response.md",
                            "final.txt": "papers/VenueB/submissions/round-01/response.txt"}
        venue = self.spec["papers"]["papers/VenueB"]
        with self.assertRaisesRegex(ValueError, "reviewed edition"):
            migration.migrate(self.old, self.new, self.spec, apply=True)
        venue["rounds"] = {"round-01": {"sent": "20261010v2"}}
        with self.assertRaisesRegex(ValueError, "edition and date"):
            migration.migrate(self.old, self.new, self.spec, apply=True)
        venue["submissions"] = {"round-01": {"version": "20261010v1", "date": "2026-10-20"}}
        with self.assertRaisesRegex(ValueError, "inconsistent"):
            migration.migrate(self.old, self.new, self.spec, apply=True)
        self.assertFalse(self.new.exists())
        venue["submissions"]["round-01"]["version"] = "20261010v2"
        report = migration.migrate(self.old, self.new, self.spec, apply=True)
        self.assertEqual(report["local_audit"]["status"], "pass")

    def test_literal_pdf_figure_exception(self):
        self.write("paper/manuscript/figures/f.pdf")
        with self.assertRaisesRegex(ValueError, "literal PDF"):
            migration.migrate(self.old, self.new, self.spec, apply=True)
        self.write("paper/manuscript/main.tex", b"\\includegraphics{figures/f.pdf}\n")
        migration.migrate(self.old, self.new, self.spec, apply=True)
        self.assertIn(b"!/papers/VenueB/figures/f.pdf", (self.new / ".gitignore").read_bytes())

    def test_preserve_private_archives_and_reject_unverified_chain(self):
        self.write("archive/snapshots/invalid.json.gz", b"not an archive")
        with self.assertRaises(OSError):
            migration.migrate(self.old, self.new, self.spec, apply=True)
        self.assertFalse(self.new.exists())

    @unittest.skipUnless(shutil.which("pdflatex"), "pdfLaTeX unavailable")
    def test_disconnected_real_compilation_and_data_reader(self):
        env = dict(os.environ, TEXMFVAR=str(self.base / "texcache"), TEXMFCONFIG=str(self.base / "texconfig"))

        def compile_tex(engine, folder, file):
            build = self.base / "render"
            build.mkdir(exist_ok=True)
            proc = subprocess.run([engine, "-no-shell-escape", "-interaction=nonstopmode", "-halt-on-error",
                                   f"-output-directory={build}", file], cwd=folder, env=env,
                                  capture_output=True, timeout=90)
            self.assertEqual(proc.returncode, 0, proc.stdout[-1500:])
            self.assertNotIn(b"Missing character", proc.stdout)
            doc = (build / Path(file).with_suffix(".pdf")).read_bytes()
            self.assertTrue(doc.startswith(b"%PDF-") and b"%%EOF" in doc[-100:])
            return doc

        (self.base / "chart.tex").write_bytes(
            b"\\documentclass{article}\\pagestyle{empty}\\begin{document}\\rule{2cm}{1cm}\\end{document}")
        self.write("plots/chart.pdf", compile_tex("pdflatex", self.base, "chart.tex"))
        self.write("paper/manuscript/main.tex",
                   b"\\documentclass{article}\\usepackage{graphicx}\\begin{document}Verified"
                   b"\\includegraphics[width=1cm]{plots/chart.pdf}\\end{document}")
        self.write("table/input.csv", b"value\n27\n")
        self.write("plot.py", b'from pathlib import Path\nprint(Path("table/input.csv").read_text().splitlines()[1])\n')
        self.spec["map"] = {"plots/": "papers/VenueB/figures/", "plot.py": "scripts/papers/plot.py",
                            "table/": "experiments/derived/source/"}
        self.spec["rewrite"] = {"paper/manuscript/main.tex": {"plots/": "figures/"},
                                "plot.py": {"table/input.csv": "experiments/derived/source/input.csv"}}
        result = migration.migrate(self.old, self.new, self.spec, apply=True)
        self.assertEqual(result["local_audit"]["status"], "pass")
        self.old.rename(self.base / "disconnected")
        compile_tex("pdflatex", self.new / "papers/VenueB", "main.tex")
        self.assertEqual(subprocess.check_output([sys.executable, "-I", "-B", "scripts/papers/plot.py"],
                                                 cwd=self.new).strip(), b"27")

    def test_metadata_and_path_safety(self):
        self.write("paper/.git", b"gitdir: ../../external\n")
        with self.assertRaisesRegex(ValueError, "External Git"):
            migration.inspect_tree(self.old)
        self.assertEqual(self.command("--inspect")["status"], "blocked")
        self.assertFalse(self.new.exists())

    def test_cycle_and_duplicate_json(self):
        invalid = deepcopy(self.spec)
        invalid["papers"]["papers/VenueB"]["source"] = "papers/VenueB"
        with self.assertRaisesRegex(ValueError, "Cycle"):
            migration.migrate(self.old, self.new, invalid)
        path = self.base / "spec.json"
        path.write_text('{"x":1,"x":2}', encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            migration.read_spec(path)

    def test_documented_migration_recipe(self):
        path = Path(migration.__file__).resolve().parents[1] / "references/migration.md"
        snippet = path.read_text(encoding="utf-8").split("~~~json\n", 1)[1].split("~~~", 1)[0]
        recipe = json.loads(snippet)
        for item in ("oldpaper/main.tex", "oldpaper/response.md", "sent/first.pdf",
                     "sent/reply.txt", "notes/annotated.docx", "results/table.csv", "results/table-copy.csv"):
            self.write(item)
        self.write("src/model.py", b"pass\n")
        self.write("plot.py", b'results = "results/table.csv"\n')
        result = migration.migrate(self.old, self.new, recipe, apply=True)
        self.assertEqual(result["status"], "copied")
        self.assertFalse((self.new / "results").exists())

    def test_exclude_confirmed_cache_inside_directory_mapping(self):
        self.write("src/model.py", b"pass\n")
        cache = self.write("src/__pycache__/model.pyc")
        self.spec["map"] = {"src/": "Demo/src/"}
        self.spec["retain_local"] = {"src/__pycache__/model.pyc": {
            "reason": "Regenerable bytecode", "sha256": migration.s.sha(cache)}}
        result = migration.migrate(self.old, self.new, self.spec, apply=True)
        self.assertEqual(result["status"], "copied")
        self.assertFalse((self.new / "Demo/src/__pycache__").exists())
        self.assertTrue(cache.is_file())

    def test_interruption_preserves_originals(self):
        before = migration.inspect_tree(self.old)
        with patch.object(migration.s, "install", side_effect=PermissionError("locked")):
            with self.assertRaisesRegex(PermissionError, "locked"):
                migration.migrate(self.old, self.new, self.spec, apply=True)
        self.assertEqual(migration.inspect_tree(self.old), before)
        with self.assertRaisesRegex(ValueError, "Target differs"):
            migration.migrate(self.old, self.new, self.spec, apply=True)


if __name__ == "__main__":
    unittest.main()
