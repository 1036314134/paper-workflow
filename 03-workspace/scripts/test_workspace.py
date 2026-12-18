"""Temporary file and Git-index tests for the user-facing workspace commands."""
from pathlib import Path
import json
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import audit_workspace_layout as audit
import init_workspace as init
import submissions
import workspace


class Workflow(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="workflow-")
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.root = self.base / "私有 root"
        self.first = self.root / "papers/VenueA"
        cfg = init.configuration("example/Study", "Demo", "https://github.com/example/Demo.git",
                                 "papers/VenueA", "Demo_V")
        init.seed(self.root, cfg, True)
        audit.stdout(audit.git(self.root, "init", "-q"))
        for name in ("main.tex", "references.bib"):
            self.write(self.first / name)

    @staticmethod
    def write(path, data="test"):
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_text(data, encoding="utf8")
        return path

    def cmd(self, name, *args):
        return workspace.run([name, "--workspace", str(self.root), *map(str, args)])

    def snapshot(self):
        return {p.relative_to(self.root): p.read_bytes() if p.is_file() else None
                for p in self.root.rglob("*") if ".git" not in p.parts}

    def test_working_is_local_and_legacy_files_are_preserved(self):
        self.write(self.root / "working/local.txt")
        self.assertEqual(self.cmd("audit")["issues"], [])
        old = self.write(self.root / "work/local.txt", "legacy")
        self.assertIn("Unclassified root entry: work", self.cmd("audit")["issues"])
        self.cmd("maintain")
        self.assertEqual(old.read_text(), "legacy")

    def test_daily_organization_and_stable_rerun(self):
        for number in (4, 11):
            for suffix in ("pdf", "docx"):
                self.write(self.first / f"Demo_V_20261213_v{number}.{suffix}", str(number))
        self.write(self.first / "working/manuscript_backups/old.docx")
        self.write(self.first / "working/incoming/model.pptx")
        self.write(self.first / "working/incoming/model.eps")
        self.write(self.first / "main.aux")
        self.assertEqual(self.cmd("audit")["status"], "fail")
        before = self.snapshot()
        preview = self.cmd("maintain")
        self.assertEqual(len(preview["moves"]), 6)
        self.assertEqual(self.snapshot(), before)
        result = self.cmd("maintain", "--apply")
        self.assertEqual(result["moves"], preview["moves"])
        self.assertTrue((self.first / "figures/model.eps").exists())
        self.assertTrue((self.first / "working/latex_build/loose/main.aux").exists())
        self.assertEqual(len(list((self.first / "backups").iterdir())), 3)
        self.assertEqual(self.cmd("audit")["issues"], [])
        after = self.snapshot()
        again = self.cmd("maintain", "--apply")
        self.assertFalse(again["moves"] or again["files"])
        self.assertEqual(self.snapshot(), after)

    def test_unrecognized_drafts_are_preserved_and_reported(self):
        extra = ["main_alternate.tex", "Demo_V_20261213_v2_draft.pdf", "main_alternate.aux"]
        for name in extra:
            self.write(self.first / name, "author edits")
        before = self.snapshot()
        result = self.cmd("maintain", "--apply")
        self.assertIn(extra[1], result["unmanaged"])
        self.assertEqual(self.cmd("audit")["status"], "fail")
        self.assertEqual(self.snapshot(), before)
        self.cmd("transfer", "--venue", "VenueB", "--prefix", "New", "--apply")
        for name in extra:
            self.assertFalse((self.root / "papers/VenueB" / name).exists())
            self.assertEqual((self.first / name).read_text(), "author edits")

    def test_review_and_submission_checks(self):
        rev = self.write(self.base / "审稿.md")
        ans = self.write(self.base / "reply.md")
        reply = self.write(self.base / "response.txt")
        with self.assertRaisesRegex(ValueError, "preceding"):
            self.cmd("review", "--round", 2, "--sent-version", "20261201v1", "--apply")
        args = ["--round", 1, "--sent-version", "20261201v1", "--reviews", rev,
                "--response", ans]
        self.cmd("review", *args, "--apply")
        self.assertEqual(self.cmd("review", *args)["files"], [])
        with self.assertRaisesRegex(ValueError, "cannot be replaced"):
            self.cmd("review", "--round", 1, "--sent-version", "20261207v1", "--apply")
        self.cmd("review", "--round", 1, "--revised-version", "20261208v3", "--apply")
        with self.assertRaisesRegex(ValueError, "edition"):
            self.cmd("submit", "--stage", "round-01", "--date", "2026-12-09",
                     "--version", "20261208v1", "--file", reply, "--apply")
        self.cmd("submit", "--stage", "round-01", "--date", "2026-12-09",
                 "--version", "20261208v3", "--file", reply, "--apply")
        self.assertEqual(self.cmd("audit", "--require-originals")["issues"], [])
        saved = self.first / "submissions/round-01/response.txt"
        self.write(saved, "changed")
        self.assertIn("changed", str(self.cmd("audit")["issues"]))
        saved.rename(self.base / "outside.txt")
        self.assertTrue(self.cmd("audit")["missing_local_originals"])
        self.assertEqual(self.cmd("audit", "--require-originals")["status"], "fail")

    def test_translations_are_optional_and_preserved(self):
        self.write(self.first / "main_zh.tex", "译稿")
        self.write(self.first / "supplement/supplement_zh.tex")
        translated = self.write(self.base / "reply_zh.md")
        with self.assertRaisesRegex(ValueError, "Missing original"):
            self.cmd("review", "--round", 1, "--sent-version", "20261208v1", "--response-zh", translated)
        original = self.write(self.base / "reply.md")
        self.cmd("review", "--round", 1, "--sent-version", "20261208v1", "--response", original,
                 "--response-zh", translated, "--apply")
        self.assertTrue((self.first / "review/round-01/response_zh.md").is_file())
        self.cmd("transfer", "--venue", "Next", "--prefix", "Demo_Next", "--apply")
        new = self.root / "papers/Next"
        self.assertEqual((new / "main_zh.tex").read_text(encoding="utf8"), "译稿")
        self.assertTrue((new / "supplement/supplement_zh.tex").is_file())
        self.assertFalse((new / "review/round-01").exists())

    def test_transfer_does_not_copy_private_drafts_or_old_templates(self):
        self.write(self.first / "old.cls")
        self.write(self.first / "supplement/supplement.tex")
        self.write(self.first / "supplement/figures/s.eps")
        self.write(self.first / "backups/older.docx")
        templates = self.write(self.base / "new/new.cls").parent
        index = self.root / "papers/README.md"
        self.write(index, index.read_text(encoding="utf8") + "\nUser notes.\n")
        args = ["--venue", "VenueC", "--prefix", "Demo_T", "--templates", templates,
                "--previous-status", "rejected"]
        before = self.snapshot()
        self.cmd("transfer", *args)
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            self.cmd("transfer", "--venue", "Other", "--prefix", "demo_v", "--apply")
        self.assertEqual(self.snapshot(), before)
        self.cmd("transfer", *args, "--apply")
        second = self.root / "papers/VenueC"
        self.assertFalse((second / "old.cls").exists())
        self.assertFalse((second / "backups/older.docx").exists())
        self.assertTrue((second / "new.cls").is_file())
        self.assertTrue((second / "supplement/figures/s.eps").is_file())
        self.assertIn("User notes.", index.read_text(encoding="utf8"))
        self.assertEqual(self.cmd("audit")["issues"], [])
        self.write(self.first / "main.aux")
        self.cmd("maintain", "--apply")
        self.assertTrue((self.first / "main.aux").exists())
        self.cmd("select", "--paper", "papers/VenueA", "--apply")
        self.cmd("maintain", "--apply")
        self.assertFalse((self.first / "main.aux").exists())

    def test_poster_sources_local_exports_and_transfer(self):
        self.assertTrue((self.first / "poster").is_dir())
        sources = {"poster/A0 竖版/design.pptx", "poster/A0 竖版/assets/plot.png", "poster/screen/display.tex"}
        local = {"poster/exports/print.pdf", "poster/exports/preview.png", "poster/working/draft.pptx"}
        for rel in sources | local:
            self.write(self.first / rel)
            self.assertEqual(audit.allowed_in_paper_repo(rel), rel in sources, rel)
        self.cmd("transfer", "--venue", "VenueC", "--prefix", "Demo_T", "--apply")
        second = self.root / "papers/VenueC/poster"
        self.assertEqual({p.name for p in second.iterdir()}, {"exports", "working"})
        self.assertFalse(any(p.is_file() for p in second.rglob("*")))
        self.write(second / "new.pptx")
        self.write(second / "exports/new.png")
        self.assertEqual(self.cmd("audit")["issues"], [])
        self.assertTrue(all((self.first / rel).is_file() for rel in sources | local))
        unknown = "poster/A0 竖版/install.exe"
        self.write(self.first / unknown)
        audit.stdout(audit.git(self.root, "add", "--", ".gitignore", "papers"))
        tracked = set(audit.stdout(audit.git(self.first, "ls-files", "-z")).split("\0"))
        self.assertEqual({name for name in tracked if name.startswith("poster/")}, sources)
        self.assertEqual(audit.stdout(audit.git(second, "ls-files", "-z")), "new.pptx\0")
        self.assertIn(unknown, str(self.cmd("audit")["issues"]))

    def test_concurrent_update_and_failed_transfer(self):
        plan = submissions.Plan(self.root)
        args = workspace.parser().parse_args(["transfer", "--workspace", str(self.root),
                                              "--venue", "Other", "--prefix", "Demo_O"])
        submissions.transfer(plan, args)
        plan.metadata()
        self.write(self.first / "main.tex", "edited")
        with self.assertRaisesRegex(ValueError, "Source changed"):
            plan.execute(True)
        before = self.snapshot()
        update = submissions.update
        def interrupt(path, expected, data):
            if path.name == "README.md":
                raise PermissionError("locked")
            return update(path, expected, data)
        with patch.object(submissions, "update", interrupt), self.assertRaises(PermissionError):
            self.cmd("transfer", "--venue", "Other", "--prefix", "Demo_O", "--apply")
        self.assertEqual(before, self.snapshot())

    def test_experiments_never_replace_evidence_or_manuscript(self):
        self.write(self.first / "main.aux")
        folder = self.root / "experiments/runs/a"
        src = self.write(folder / "metrics.csv", "n\n2")
        expected = src.read_bytes()
        receipt = folder / "completed.json"
        args = ["--run", "a", "--derive", "metrics.csv", "--experiments-only", "--apply"]
        for item in ({"status": "running"}, {"status": "complete", "failed": 1},
                     {"status": "complete", "counts": {"total": 2, "success": 1}}):
            self.write(receipt, json.dumps(item))
            with self.assertRaisesRegex(ValueError, "Incomplete"):
                self.cmd("maintain", *args)
        self.write(receipt, '{"status":"complete","total":2,"success":2}')
        result = self.cmd("maintain", *args)
        self.assertFalse(result["remote_verified"])
        self.assertEqual(result["files"], ["experiments/derived/a/metrics.csv"])
        self.assertEqual(self.cmd("maintain", *args)["files"], [])
        self.write(src, "changed")
        with self.assertRaisesRegex(ValueError, "Destination differs"):
            self.cmd("maintain", *args)
        self.assertEqual((self.root / result["files"][0]).read_bytes(), expected)
        self.assertTrue((self.first / "main.aux").exists())

    def test_index_ignores_sensitive_and_unknown_material(self):
        known = ["review/round-01/response.md", "review/round-22/round.json",
                 "review/round-99/figures/table.eps", "supplement/supplement.tex",
                 "submissions/camera-ready/submission.md", "submissions/initial/submission.md"]
        excluded = ["review/round-00/response.tex", "review/round-01/notes.md",
                    "review/round-03/result.zip", "working/response.tex", "review/round-01/reviews.pdf",
                    "backups/draft.docx", "submissions/initial/response.txt", "review/round-01/.env"]
        for rel in known + excluded:
            self.write(self.first / rel)
            self.assertEqual(audit.allowed_in_paper_repo(rel), rel in known)
        audit.stdout(audit.git(self.root, "add", "--", ".gitignore", "papers"))
        actual = audit.stdout(audit.git(self.first, "ls-files", "-z")).split("\0")
        self.assertTrue(set(known) <= set(actual))
        self.assertFalse(set(excluded) & set(actual))
        self.assertEqual(self.cmd("audit")["status"], "fail")

    def test_unregistered_file_invalid_path_and_edited_index(self):
        self.write(self.root / "papers/old/notes.txt")
        self.write(self.root / "forgotten.csv")
        self.assertEqual(len(self.cmd("audit")["issues"]), 2)
        index = self.root / "papers/README.md"
        self.write(index, index.read_text(encoding="utf8").replace("VenueA", "Renamed"))
        before = self.snapshot()
        with self.assertRaisesRegex(ValueError, "Manually edited"):
            self.cmd("maintain", "--apply")
        for venue in ("../Other", "Other/Model", "README.md", "CON", "Demo*"):
            with self.assertRaises(ValueError):
                self.cmd("transfer", "--venue", venue, "--prefix", "Next", "--apply")
        self.assertEqual(self.snapshot(), before)

    def test_frozen_venue_and_prefix_are_protected(self):
        from paper_rules import registered_target
        from paper_pdfs import organize
        import paper_commit
        self.cmd("transfer", "--venue", "VenueB", "--prefix", "Demo_I", "--apply")
        registered_target(self.root, self.first, prefix="Demo_V")
        with self.assertRaisesRegex(ValueError, "Inactive"):
            paper_commit.manuscript_root(self.first)
        with self.assertRaisesRegex(ValueError, "prefix"):
            organize(self.first, "Demo_I", True)

    def test_rebuttal_cannot_rebind_filed_material_or_add_conflicting_format(self):
        md = self.write(self.base / "answer.md")
        tex = self.write(self.base / "answer.tex")
        reply = self.write(self.base / "submitted.txt")
        self.cmd("review", "--round", 1, "--sent-version", "20261211v1", "--response", md, "--apply")
        self.cmd("submit", "--stage", "round-01", "--date", "2026-12-11",
                 "--version", "20261211v1", "--file", reply, "--apply")
        before = self.snapshot()
        with self.assertRaisesRegex(ValueError, "filed"):
            self.cmd("review", "--round", 1, "--revised-version", "20261211v2", "--apply")
        with self.assertRaisesRegex(ValueError, "one editable"):
            self.cmd("review", "--round", 1, "--response", tex, "--apply")
        self.assertEqual(self.snapshot(), before)
        self.write(self.first / "review/round-01/response.tex")
        self.assertEqual(self.cmd("audit")["status"], "fail")

    def test_legacy_transfer_and_ignore_scope(self):
        cfg = init.configuration("example/private", "Demo", "https://github.com/example/Demo.git",
                                 "paper", "Legacy")
        self.root = self.base / "legacy"
        init.seed(self.root, cfg, True)
        audit.stdout(audit.git(self.root, "init", "-q"))
        self.write(self.root / "paper/main.tex")
        self.cmd("transfer", "--venue", "VenueC", "--prefix", "Demo_T", "--apply")
        index = (self.root / "papers/README.md").read_text(encoding="utf8")
        self.assertIn("[paper](../paper/)", index)
        for name in ("random/unknown.txt", "VenueC/figures/~$source.pptx",
                     "VenueC/figures/model.local.eps", "VenueC/.env.bib"):
            self.assertEqual(audit.git(self.root, "check-ignore", "-q", "--no-index", "--",
                                       "papers/" + name).returncode, 0, name)
        self.assertEqual(self.cmd("audit")["issues"], [])

    def test_stray_experiment_output_is_reported_and_preserved(self):
        self.write(self.root / "experiments/temporary.log")
        self.write(self.root / "experiments/derived/a/raw.npy")
        before = self.snapshot()
        self.assertEqual(len(self.cmd("audit")["issues"]), 2)
        self.cmd("maintain", "--apply")
        self.assertEqual(before, self.snapshot())

    def test_experiment_can_finish_with_unmounted_old_venue(self):
        self.cmd("transfer", "--venue", "VenueC", "--prefix", "Demo_T", "--apply")
        self.first.rename(self.base / "unmounted")
        folder = self.root / "experiments/runs/test"
        self.write(folder / "completed.json", '{"status":"complete"}')
        self.write(folder / "data.csv", "x")
        self.cmd("maintain", "--experiments-only", "--run", "test", "--derive", "data.csv", "--apply")
        self.assertTrue((self.root / "experiments/derived/test/data.csv").exists())
        self.assertFalse(self.first.exists())

    def test_filing_receipt_checked_by_installed_archive_preview(self):
        source = self.write(self.base / "正式原件.txt", "original reply")
        self.cmd("submit", "--stage", "initial", "--version", "20261210v3", "--date", "2026-12-10",
                 "--file", source, "--apply")
        folder = self.first / "submissions/initial"

        def preview(name):
            return subprocess.run([sys.executable, "-X", "utf8", "-I", "-B", "scripts/archive.py",
                                   "prepare", "--tag", "check", "--file",
                                   (folder / name).relative_to(self.root).as_posix(), "--list-files", "--dry-run"],
                                  cwd=self.root, capture_output=True, timeout=30)

        good = preview(source.name)
        self.assertEqual(good.returncode, 0, good.stderr)
        self.assertEqual(len(json.loads(good.stdout)["paths"]), 1)
        self.write(folder / source.name, "tampered")
        self.assertNotEqual(preview(source.name).returncode, 0)
        self.write(folder / "unlisted.txt", "extra")
        self.assertNotEqual(preview("unlisted.txt").returncode, 0)
        self.assertFalse((self.root / "working/archive-build").exists())

    def test_tampered_date_and_unlisted_original(self):
        source = self.write(self.base / "preview.pdf")
        self.cmd("submit", "--stage", "initial", "--version", "20261210v3", "--date", "2026-12-10",
                 "--file", source, "--apply")
        folder = self.first / "submissions/initial"
        record = folder / "submission.md"
        self.write(record, record.read_text(encoding="utf8").replace("2026-12-10", "2026-13-40"))
        self.assertEqual(self.cmd("audit")["status"], "fail")
        self.write(record, record.read_text(encoding="utf8").replace("2026-13-40", "2026-12-10"))
        self.write(folder / "extra.txt")
        self.assertIn("Unlisted", str(self.cmd("audit")["issues"]))

    def test_cli_reports_blocked_or_failed_checks(self):
        def invoke(*args):
            r = subprocess.run([sys.executable, "-B", workspace.__file__, *args, "--workspace", self.root],
                               capture_output=True, timeout=30)
            return r.returncode, json.loads(r.stdout)["status"]
        self.assertEqual(invoke("audit"), (0, "pass"))
        self.write(self.first / "unknown.pdf")
        self.assertEqual(invoke("audit"), (1, "fail"))
        self.assertEqual(invoke("select", "--paper", "papers/missing"), (2, "blocked"))


if __name__ == "__main__":
    unittest.main()
