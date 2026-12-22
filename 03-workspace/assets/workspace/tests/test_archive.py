"""Portable regression tests. All writes use synthetic data in a temporary directory."""
import contextlib
import gzip
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import archive
import restore
from recovery import snapshots as s
from recovery.github_release import GitHub, downloads

PIN = "a" * 40
HEAD = "b" * 40
RUN = "20261201T000000Z_example"
DATA = s.RUNS + RUN + "/data.txt"
RECEIPT = s.RUNS + RUN + "/completed.json"


class ArchiveTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.cfg = dict(repository="owner/study", code_url="https://github.com/owner/code.git",
                        paper="papers/demo", code="code", pdf_prefix="Demo", keep_runs=[])
        self.write("archive/workspace.json", json.dumps(self.cfg).encode())
        self.assertEqual(self.cfg, s.config(self.root))
        self.write(RECEIPT, b'{"status":"complete"}')
        self.write(DATA, b"first version")
        self.write(s.INBOX + "note.txt", b"note")
        self.cache = self.root / "working/cache"

    def test_working_directory_and_historical_supervision(self):
        out = self.root / "working/paper-build/demo"
        self.assertEqual(s.safe_output(self.root, self.cfg, out), out)
        with self.assertRaises(ValueError):
            s.safe_output(self.root, self.cfg, self.root / "work/paper-build/demo")
        self.assertEqual(s.historical_target({}, "work/experiment-supervision/run.json"),
                         "working/experiment-supervision/run.json")

    def write(self, path, data):
        dest = self.root / path
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
        return dest

    def chain(self):
        return s.snapshots(self.root, self.cfg)

    def prepare(self, tag, runs=(RUN,), files=(), editions=(), size=37, paper=None):
        chain = self.chain()
        selected, pdfs = s.select(self.root, self.cfg, chain, runs, files, editions, paper)
        result = s.prepare(self.root, self.cfg, chain, tag, selected, pdfs, PIN, size)
        self.assertEqual(self.chain()[-1], result)
        self.cache.mkdir(parents=True, exist_ok=True)
        for item in result["parts"] + result["pdfs"]:
            shutil.copyfile(s.stage_path(self.root, tag) / item["name"], self.cache / item["name"])
        return result

    def restore(self, tag=None, mode="assets", dest=None):
        return s.restore(self.root, self.cfg, s.through(self.chain(), tag), self.cache,
                         downloads(self.root, self.cfg, offline=True), mode, dest)

    def manuscript(self, version="20261126_v1"):
        return self.write(f"papers/demo/Demo_{version}.pdf", b"%PDF-1.5\nManuscript\n%%EOF")

    def receipt(self, name, rows=None):
        path = self.root / name
        if rows is None:
            rows = [(path.name, s.sha(path))]
        lines = [f"# {path.parents[2].name} · {path.parent.name}", "", "稿件版号 20261201v1", "",
                 "投稿日期 2026-12-02", "", "| 文件 | SHA-256 |", "| --- | --- |"]
        lines += [f"| {original} | {digest} |" for original, digest in rows]
        record = path.with_name("submission.md")
        record.write_bytes(("\r\n".join(lines) + "\r\n").encode("utf-8-sig"))
        return record

    def transfer(self):
        papers = s.paper_registry(self.cfg)
        papers["papers/VenueC"] = dict(pdf_prefix="Demo_Journal", source="papers/demo", status="revision")
        papers["papers/demo"]["status"] = "rejected"
        self.cfg.update(paper="papers/VenueC", pdf_prefix="Demo_Journal", papers=papers)
        self.write("archive/workspace.json", s.canonical(self.cfg))
        self.assertEqual(self.cfg, s.config(self.root))

    def test_legacy_configuration_and_registry_rejections(self):
        self.assertEqual(s.paper_registry(self.cfg),
                         {"papers/demo": dict(pdf_prefix="Demo", source="", status="draft")})
        self.transfer()
        for patch_value in (dict(source="bad"), dict(source="papers/VenueC"), dict(pdf_prefix="demo_journal"),
                            dict(pdf_prefix="bad/name"), dict(status="mystery")):
            broken = json.loads(s.canonical(self.cfg))
            broken["papers"]["papers/demo"].update(patch_value)
            with self.subTest(patch_value), self.assertRaises(ValueError):
                s.paper_registry(broken)
        for value in (dict(paper="papers/not-registered"), dict(pdf_prefix="wrong"), dict(papers=[])):
            with self.subTest(value), self.assertRaises(ValueError):
                s.paper_registry(dict(self.cfg, **value))
        with self.assertRaisesRegex(ValueError, "Unregistered"):
            self.prepare("broken", paper="papers/demo/..")

    def test_rename_preserves_old_chain_and_uses_current_names_for_new_assets(self):
        old = self.manuscript()
        first = self.prepare("before", editions=["20261126v1"])
        manifest = s.manifest_path(self.root, "before")
        original = manifest.read_bytes()
        old.parent.joinpath("backups").mkdir()
        saved = old.rename(old.parent / "backups" / old.name)
        paper = self.cfg["paper"]
        self.cfg.update(repository="owner/renamed", repository_id=1)
        with self.assertRaisesRegex(ValueError, "Invalid snapshot"):
            self.chain()
        self.cfg.update(previous_repositories=["owner/study"], pdf_prefix="New",
                        papers={paper: dict(pdf_prefix="New", source="", status="draft")})
        with self.assertRaisesRegex(ValueError, "historical registration"):
            self.chain()
        self.cfg["papers"][paper]["previous_pdf_prefixes"] = ["Demo"]
        self.write("archive/workspace.json", s.canonical(self.cfg))
        self.cfg = s.config(self.root)
        self.assertEqual(self.chain(), [first])
        self.assertNotIn(old.name, s.paper_files(self.root, self.cfg))
        s.rebuild_stage(self.root, self.cfg, first)
        self.write(paper + "/New_20261126_v1.pdf", saved.read_bytes())
        with self.assertRaisesRegex(ValueError, "already recorded under a previous prefix"):
            s.select(self.root, self.cfg, self.chain(), [], [], ["20261126v1"])
        current = self.write(paper + "/New_20261127_v1.pdf", b"%PDF-1.5\nNew\n%%EOF")
        second = self.prepare("after", runs=[], editions=["20261127v1"])
        self.assertEqual(second["repository"], "owner/renamed")
        self.assertEqual(second["pdfs"][0]["name"], current.name)
        self.assertEqual(second["parent_sha256"], s.digest(s.canonical(first)))
        self.assertEqual(manifest.read_bytes(), original)
        out = self.root / "working/restored"
        self.assertEqual(self.restore(dest=out), 4)
        self.assertEqual((out / DATA).read_bytes(), (self.root / DATA).read_bytes())
        for src in (saved, current):
            self.assertEqual((out / paper / "backups" / src.name).read_bytes(), src.read_bytes())
        remote = SimulatedRelease(self.root, self.cfg)
        for wrong in (dict(id=2), dict(full_name="owner/study")):
            with patch.object(remote, "request", return_value={**remote.repo, **wrong}):
                with self.assertRaisesRegex(ValueError, "different research repository"):
                    remote.private()

    def test_rename_rejects_unpinned_repositories_and_ambiguous_prefixes(self):
        for old, repo_id in [(["owner/past"], None), (["owner/past"], True), (["other/study"], 1),
                             (["owner/code"], 1), (["owner/../past"], 1), ("owner/past", 1)]:
            cfg = dict(self.cfg, repository_id=repo_id, previous_repositories=old)
            self.write("archive/workspace.json", s.canonical(cfg))
            with self.subTest(old=old, repo_id=repo_id), self.assertRaises(ValueError):
                s.config(self.root)
        self.transfer()
        for aliases in (["demo"], ["bad/name"], "Old", ["Old", "Old"]):
            self.cfg["papers"][self.cfg["paper"]]["previous_pdf_prefixes"] = aliases
            with self.subTest(aliases=aliases), self.assertRaises(ValueError):
                s.paper_registry(self.cfg)

    def test_two_venues_same_edition_old_manifest_and_offline_cli(self):
        self.manuscript()
        old = self.prepare("initial", runs=[], editions=["20261126v1"])
        # Before multi-venue support the v1 schema had no pdf_paper field.
        old.pop("pdf_paper")
        s.manifest_path(self.root, "initial").write_bytes(gzip.compress(s.canonical(old)))
        self.transfer()
        src = self.root / "papers/demo/Demo_20261126_v1.pdf"
        self.write("papers/demo/working/manuscript_backups/" + src.name, src.read_bytes())
        src.unlink()
        self.write(self.cfg["paper"] + "/backups/Demo_Journal_20261126_v1.pdf",
                   b"%PDF-1.4\nJournal\n%%EOF")
        current = self.prepare("transfer", runs=[], editions=["20261126v1"])
        self.assertEqual(current["pdf_paper"], self.cfg["paper"])
        self.assertEqual(current["parent_sha256"], s.digest(s.canonical(old)))
        self.assertEqual(len(archive.inspect(self.root, self.cfg, self.chain())["local_pdfs"]), 2)
        out = self.root / "working/all"
        self.assertEqual(self.restore(dest=out), 2)
        self.assertEqual((out / "papers/demo/backups/Demo_20261126_v1.pdf").read_bytes(),
                         b"%PDF-1.5\nManuscript\n%%EOF")
        self.assertEqual((out / "papers/VenueC/backups/Demo_Journal_20261126_v1.pdf").read_bytes(),
                         b"%PDF-1.4\nJournal\n%%EOF")
        s.rebuild_stage(self.root, self.cfg, old)
        self.manuscript("20261127_v1")
        before = self.chain()
        args = ["archive.py", "prepare", "--tag", "check", "--paper", "papers/demo",
                "--pdf-version", "20261127v1", "--dry-run"]
        with patch.object(archive, "ROOT", self.root), patch.object(sys, "argv", args):
            preview = io.StringIO()
            with contextlib.redirect_stdout(preview):
                archive.main()
            self.assertEqual(json.loads(preview.getvalue())["pdfs"],
                             ["Demo_20261127_v1.pdf"])
        self.assertEqual(self.chain(), before)
        self.prepare("historical", runs=[], editions=["20261127v1"], paper="papers/demo")
        target = self.root / "working/one"
        args = ["restore.py", "--mode", "pdf", "--paper", "papers/demo", "--offline",
                "--cache", str(self.cache), "--target", str(target)]
        with patch.object(restore, "ROOT", self.root), patch.object(sys, "argv", args):
            with contextlib.redirect_stdout(io.StringIO()):
                restore.main()
        self.assertEqual(len(list((target / "papers/demo/backups").glob("*.pdf"))), 2)
        self.assertFalse((target / "papers/VenueC").exists())
        with self.assertRaisesRegex(ValueError, "No archived PDF"):
            s.restore(self.root, self.cfg, [old], self.cache, None, "pdf", None, self.cfg["paper"])
        with self.assertRaisesRegex(ValueError, "filters"):
            s.restore(self.root, self.cfg, self.chain(), self.cache, None, "assets", None, "papers/demo")

    def test_registry_reassignment_and_legacy_backup_conflict(self):
        self.manuscript()
        self.prepare("edition", runs=[], editions=["20261126v1"])
        name = "Demo_20261126_v1.pdf"
        self.write("papers/demo/working/manuscript_backups/" + name, b"changed")
        with self.assertRaisesRegex(ValueError, "Conflicting"):
            s.paper_files(self.root, self.cfg)
        self.transfer()
        self.cfg["papers"]["papers/demo"]["pdf_prefix"] = "New"
        self.cfg["papers"]["papers/VenueC"]["pdf_prefix"] = self.cfg["pdf_prefix"] = "Demo"
        with self.assertRaisesRegex(ValueError, "reassigned"):
            self.chain()

    def test_explicit_originals_only_and_preserve_current_word(self):
        word = "papers/demo/审阅批注.docx"
        archived = "papers/demo/backups/审阅批注.docx"
        reply = "papers/demo/submissions/round-01/rebuttal.TXT"
        initial = "papers/demo/submissions/initial/attachment.zip"
        self.write(word, b"Word archive fixture")
        self.write(reply, b"Submitted text")
        self.write(initial, b"ZIP archive fixture")
        self.receipt(reply)
        self.receipt(initial)
        self.write("papers/demo/submissions/camera-ready/omitted.pdf", b"not selected")
        self.write("papers/demo/working/preview.tex", b"not selected")
        args = ["archive.py", "prepare", "--tag", "preview", "--file", word, "--dry-run", "--list-files"]
        with patch.object(archive, "ROOT", self.root), patch.object(sys, "argv", args):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                archive.main()
            self.assertEqual(json.loads(out.getvalue())["paths"], [archived])
        rec = self.prepare("originals", runs=[], files=[word, reply, initial])
        self.assertEqual(set(rec["files"]), {archived, reply, initial})
        self.transfer()
        state = archive.inspect(self.root, self.cfg, self.chain())
        self.assertEqual(state["local_originals"][word], "same")
        self.assertEqual(state["working_by_paper"]["papers/demo"], 1)
        self.assertEqual(len(state["local_originals"]), 4)
        out = self.root / "copy"
        self.write("copy/" + word, b"newer revision")
        self.restore(dest=out)
        self.assertEqual((out / word).read_bytes(), b"newer revision")
        self.assertEqual((out / archived).read_bytes(), b"Word archive fixture")
        self.assertEqual((out / reply).read_bytes(), b"Submitted text")
        self.write(archived, (self.root / word).read_bytes())
        self.write(word, b"newer revision")
        s.rebuild_stage(self.root, self.cfg, rec)
        with self.assertRaisesRegex(ValueError, "differs"):
            self.prepare("collision", runs=[], files=[word], paper="papers/demo")
        self.write(reply, b"changed under same submission label")
        with self.assertRaisesRegex(ValueError, "changed"):
            self.prepare("modified", runs=[], files=[reply], paper="papers/demo")
        with self.assertRaisesRegex(ValueError, "inbox"):
            self.prepare("wrong-venue", runs=[], files=[reply])
        for tail in ("working/test.docx", "review/round-01/text.txt", "submissions/round-00/a.pdf",
                     "submissions/initial/config.txt.exe", "submissions/initial/nested/public.pdf",
                     "submissions/initial/../private.docx", "~$file.docx", "submissions/round-01/.env.txt"):
            with self.subTest(tail), self.assertRaises(ValueError):
                self.prepare("invalid", runs=[], files=["papers/demo/" + tail], paper="papers/demo")

    def test_explicit_compressed_originals_checked_before_staging(self):
        name = "papers/demo/submissions/initial/data.zip"
        path = self.write(name, b"")
        for member, payload in (("nested/.env", b"private"), ("../outside", b"bad path"),
                                ("normal.txt", b"ghp_" + b"X" * 40)):
            with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as document:
                document.writestr(member, payload)
            self.receipt(name)
            with self.subTest(member), self.assertRaises(ValueError):
                self.prepare("sensitive", runs=[], files=[name])
        self.assertFalse((self.root / "working/archive-build").exists())
        with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as document:
            document.writestr("data/results.csv", "a,b")
        self.receipt(name)
        self.prepare("clean", runs=[], files=[name])
        out = self.root / "copy"
        self.restore(dest=out)
        self.assertEqual(s.sha(path), s.sha(out / name))

    def test_submission_receipt_required_in_preview_and_actual_selection(self):
        name = "papers/demo/submissions/initial/论文.pdf"
        path = self.write(name, b"first")
        row = (path.name, s.sha(path))
        args = ["archive.py", "prepare", "--tag", "paper", "--file", name]
        for entries, message in ((None, "submission.md"), ([], "empty delivery"),
                                 ([("other.pdf", row[1])], "not registered"),
                                 ([row, row], "Duplicate"),
                                 ([row, ("论文.PDF", row[1])], "Duplicate"),
                                 ([row, ("../other.pdf", row[1])], "Invalid submission"),
                                 ([row, ("script.py", row[1])], "Invalid submission"),
                                 ([(path.name, "1234")], "SHA-256"),
                                 ([(path.name, s.digest(b"other"))], "changed since filing")):
            if entries is not None:
                self.receipt(name, entries)
            for flags in (["--dry-run"], []):
                with self.subTest(rows=entries, flags=flags), patch.object(archive, "ROOT", self.root), \
                        patch.object(sys, "argv", args + flags), self.assertRaisesRegex(ValueError, message):
                    archive.main()
        self.assertFalse((self.root / "working").exists())
        self.assertFalse((self.root / "archive/snapshots").exists())
        receipt = self.receipt(name, [row, ("reply.txt", s.digest(b"text"))])
        self.assertEqual(s.delivery_files(receipt), dict([row, ("reply.txt", s.digest(b"text"))]))
        with patch.object(archive, "ROOT", self.root), patch.object(sys, "argv", args + ["--dry-run", "--list-files"]):
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                archive.main()
            self.assertEqual(json.loads(output.getvalue())["paths"], [name])
        for wrong in ("other", "demo · camera-ready", "demo · round-00"):
            record = self.receipt(name)
            record.write_bytes(record.read_bytes().replace(b"demo \xc2\xb7 initial", wrong.encode()))
            with self.subTest(title=wrong), self.assertRaisesRegex(ValueError, "venue or stage"):
                s.delivery_files(record)

    def test_recheck_filing_after_preview_and_before_packing(self):
        name = "papers/demo/submissions/camera-ready/manuscript.pdf"
        path = self.write(name, b"filed manuscript")
        self.receipt(name)
        selected, pdfs = s.select(self.root, self.cfg, [], [], [name], [])
        path.write_bytes(b"changed after preview")
        with self.assertRaisesRegex(ValueError, "during preparation"):
            s.prepare(self.root, self.cfg, [], "final", selected, pdfs, PIN)
        self.receipt(name)
        with self.assertRaisesRegex(ValueError, "changed since filing"):
            s.prepare(self.root, self.cfg, [], "final", selected, pdfs, PIN)
        self.assertFalse((self.root / "working").exists())
        self.assertFalse((self.root / "archive/snapshots").exists())

    def test_private_release_simulated_multi_venue_originals(self):
        self.transfer()
        self.manuscript()
        reply = "papers/demo/submissions/round-02/rebuttal.txt"
        self.write(reply, b"submitted response")
        receipt = self.receipt(reply)
        record = self.prepare("reply", runs=[], files=[reply], editions=["20261126v1"], paper="papers/demo")
        remote = SimulatedRelease(self.root, self.cfg)
        self.assertEqual(remote.publish(self.chain(), False), "preview only")
        self.assertFalse(remote.events)
        self.receipt(reply, [("rebuttal.txt", s.digest(b"other version"))])
        for apply in (False, True):
            with self.assertRaisesRegex(ValueError, "changed since filing"):
                remote.publish(self.chain(), apply)
        self.assertFalse(remote.events)
        self.receipt(reply)
        self.assertEqual(remote.publish(self.chain(), True), "published and downloaded")
        self.assertEqual(set(remote.items), {x["name"] for x in record["parts"] + record["pdfs"]})
        dest = self.root / "out"
        receipt.unlink()
        self.assertEqual(self.restore(dest=dest), 2)
        self.assertEqual((dest / reply).read_bytes(), b"submitted response")
        self.assertEqual(len(list((dest / "papers/demo/backups").glob("*.pdf"))), 1)
        self.assertFalse((dest / "papers/VenueC").exists())
        remote.items["unlisted"] = {"name": "unlisted"}
        with self.assertRaisesRegex(ValueError, "Unexpected published"):
            remote.publish(self.chain(), True)

    def test_old_git_originals_restore_under_historical_owner(self):
        self.prepare("data")
        self.transfer()
        names = ["papers/demo/notes.docx", "papers/demo/working/manuscript_backups/reviewed.pdf",
                 "papers/demo/Demo_20261126_v1.pdf"]
        self.cfg["originals"] = [dict(path=name, commit=PIN, sha256=s.digest(b"original")) for name in names]
        dest = self.root / "copy"
        live = self.write("copy/papers/demo/notes.docx", b"latest")
        with patch.object(s.subprocess, "check_output", return_value=b"original") as read:
            self.restore(dest=dest)
        self.assertEqual([c.args[0][-1] for c in read.call_args_list], [PIN + ":" + name for name in names])
        for name in names:
            self.assertEqual((dest / "papers/demo/backups" / Path(name).name).read_bytes(), b"original")
        self.assertEqual(live.read_bytes(), b"latest")
        self.assertFalse((dest / "papers/VenueC").exists())

    def test_delta_overlay_and_no_overwrite(self):
        first = self.prepare("base", size=1)
        self.assertEqual(len(first["files"]), 2)
        self.assertGreater(len(first["parts"]), 10)
        self.write(DATA, b"revised")
        self.write(s.RUNS + RUN + "/new.bin", b"\xff")
        updated = self.prepare("supplement", files=[s.INBOX + "note.txt"])
        self.assertNotIn(RECEIPT, updated["files"])
        self.assertEqual(len(updated["files"]), 3)
        old = self.root / "old"
        new = self.root / "new"
        self.assertEqual(self.restore("base", dest=old), 2)
        self.assertEqual(self.restore(dest=new), 5)
        self.assertEqual((old / DATA).read_bytes(), b"first version")
        self.assertEqual((new / DATA).read_bytes(), b"revised")
        self.assertFalse((old / s.INBOX / "note.txt").exists())
        self.assertEqual((new / s.INBOX / "note.txt").read_bytes(), b"note")
        self.assertEqual(self.restore(dest=new), 5)
        with self.assertRaisesRegex(ValueError, "differs"):
            self.restore(dest=old)
        self.assertEqual((old / DATA).read_bytes(), b"first version")
        with self.assertRaisesRegex(ValueError, "Unknown"):
            self.restore("unknown")

    def test_long_member_paths_round_trip(self):
        with tempfile.TemporaryDirectory(dir=s.io_root(self.root)) as source:
            normal = Path(source)
            if os.name == "nt":
                normal = Path(source.removeprefix("\\\\?\\"))
            name = s.RUNS + RUN + "/" + "x" * 105 + "/" + "y" * 105 + "/input.csv"
            target = s.io_root(normal) / name
            self.assertGreater(len(str(target)), 260)
            target.parent.mkdir(parents=True)
            target.write_bytes(b"verified")
            (s.io_root(normal) / RECEIPT).write_bytes(b'{"status":"complete"}')
            selected, pdfs = s.select(normal, self.cfg, [], [RUN], [], [])
            record = s.prepare(normal, self.cfg, [], "long", selected, pdfs, PIN)
            out = normal / "copy"
            s.restore(normal, self.cfg, [record], s.stage_path(normal, "long"),
                      downloads(normal, self.cfg, offline=True), "assets", out)
            self.assertEqual((s.io_root(out) / name).read_bytes(), b"verified")
            self.assertEqual(archive.candidates(archive.inspect(out, self.cfg, [record])), [RUN])

    def test_missing_old_run_is_not_a_tombstone(self):
        self.prepare("initial")
        (self.root / DATA).unlink()
        with self.assertRaisesRegex(ValueError, "Partial run"):
            self.prepare("incomplete")
        (self.root / RECEIPT).unlink()
        (self.root / DATA).parent.rmdir()
        self.prepare("note", runs=[], files=[s.INBOX + "note.txt"])
        self.assertIn(DATA, s.inventory(self.chain()))
        self.assertEqual(archive.inspect(self.root, self.cfg, self.chain())["archive_only_runs"], [RUN])
        dst = self.root / "out"
        self.restore(dest=dst)
        self.assertEqual((dst / DATA).read_bytes(), b"first version")

    def test_archive_chain_tamper_and_fork(self):
        self.prepare("one")
        self.prepare("two", runs=[], files=[s.INBOX + "note.txt"])
        bogus = dict(self.chain()[-1], tag="fork")
        self.write("archive/snapshots/fork.json.gz", gzip.compress(s.canonical(bogus)))
        with self.assertRaisesRegex(ValueError, "same parent"):
            self.chain()
        (self.root / "archive/snapshots/fork.json.gz").unlink()
        altered = dict(self.chain()[0], bytes=100)
        self.write("archive/snapshots/one.json.gz", gzip.compress(s.canonical(altered)))
        with self.assertRaisesRegex(ValueError, "parent"):
            self.chain()

    def test_pdf_only_and_conflict(self):
        self.manuscript()
        r = self.prepare("pdf1", runs=[], editions=["20261126v1"])
        self.assertEqual((len(r["parts"]), len(r["pdfs"])), (0, 1))
        self.assertEqual(self.restore(mode="archive"), 0)
        dst = self.root / "out"
        self.assertEqual(self.restore(mode="pdf", dest=dst), 1)
        self.assertEqual(len(list(dst.rglob("*.pdf"))), 1)
        name = "papers/demo/Demo_20261126_v1.pdf"
        self.write(name, b"%PDF-1.5\nrevised\n%%EOF")
        with self.assertRaisesRegex(ValueError, "changed"):
            self.prepare("retry", runs=[], editions=["20261126v1"])
        (self.root / name).unlink()
        with self.assertRaisesRegex(ValueError, "Missing PDF"):
            self.prepare("retry", runs=[], editions=["20261126v1"])

    def test_bilingual_edition_requires_both_languages(self):
        en = self.manuscript("20261126_v1_en")
        with self.assertRaisesRegex(ValueError, "Incomplete"):
            self.prepare("partial", runs=[], editions=["20261126v1"])
        zh = self.manuscript("20261126_v1_zh")
        record = self.prepare("paired", runs=[], editions=["20261126v1"])
        self.assertEqual({item["name"] for item in record["pdfs"]}, {en.name, zh.name})
        self.manuscript()
        with self.assertRaisesRegex(ValueError, "mixed"):
            self.prepare("mixed", runs=[], editions=["20261126v1"])

    def test_historical_pdf_labels_restore_without_becoming_current(self):
        current = self.manuscript()
        old = self.prepare("historical", runs=[], editions=["20261126v1"])
        name = "Demo_20261126_v1_draft.pdf"
        (self.cache / current.name).rename(self.cache / name)
        old["pdfs"][0]["name"] = name
        s.manifest_path(self.root, "historical").write_bytes(gzip.compress(s.canonical(old)))
        current.rename(current.with_name(name))
        self.assertEqual(s.paper_files(self.root, self.cfg), {})
        with self.assertRaisesRegex(ValueError, "Missing PDF"):
            s.select(self.root, self.cfg, self.chain(), [], [], ["20261126v1"])
        self.assertEqual(archive.inspect(self.root, self.cfg, self.chain())["local_pdfs"], {name: "same"})
        dest = self.root / "restored"
        self.assertEqual(self.restore(mode="pdf", dest=dest), 1)
        self.assertEqual((dest / "papers/demo/backups" / name).read_bytes(), current.with_name(name).read_bytes())
        self.assertFalse((dest / "papers/demo" / name).exists())
        with self.assertRaisesRegex(ValueError, "Invalid manuscript PDF"):
            s.prepare(self.root, self.cfg, [], "bad", {}, {name: current.with_name(name)}, PIN)

    def test_corrupt_or_missing_bytes(self):
        record = self.prepare("packed")
        part = self.cache / record["parts"][0]["name"]
        part.write_bytes(b"invalid")
        with self.assertRaisesRegex(ValueError, "cache"):
            self.restore()
        part.unlink()
        with self.assertRaisesRegex(ValueError, "cache"):
            self.restore()
        (s.stage_path(self.root, "packed") / part.name).write_bytes(b"x")
        with self.assertRaisesRegex(ValueError, "corrupt"):
            s.verify_stage(self.root, record)

    def test_restaging_requires_identical_inputs(self):
        self.manuscript()
        record = self.prepare("round1", editions=["20261126v1"])
        stage = s.stage_path(self.root, "round1")
        manifest = s.manifest_path(self.root, "round1").read_bytes()
        for item in (record["parts"][0], record["pdfs"][0]):
            (stage / item["name"]).unlink()
        s.rebuild_stage(self.root, self.cfg, record)
        s.verify_stage(self.root, record)
        self.assertEqual(manifest, s.manifest_path(self.root, "round1").read_bytes())
        self.write(DATA, b"changed before upload")
        with self.assertRaisesRegex(ValueError, "changed source"):
            s.rebuild_stage(self.root, self.cfg, record)

    def test_inconsistent_receipts(self):
        for marker in (b"{}", b'{"completed":false}', b'{"status":"completed","remaining":2}',
                       b'{"status":"completed","failed":1}', b'{"status":"completed","run_id":"other"}'):
            self.write(RECEIPT, marker)
            with self.assertRaisesRegex(ValueError, "not confirmed"):
                self.prepare("inconsistent")

    def test_incomplete_flat_and_nested_supervisor_receipts(self):
        for obj in (dict(skipped=1), dict(total=10, success=9), dict(expected_count=10, succeeded=4),
                    dict(counts=dict(total=10, success=9, skipped=1)), dict(counts=dict(failed=1)),
                    dict(counts=dict(total=5, success=3)), dict(total=1), dict(counts=dict(remaining=2)),
                    dict(total=0, success=0), dict(total=3, success=2, completed=3)):
            self.write(RECEIPT, s.canonical(dict(obj, status="finished")))
            with self.subTest(obj), self.assertRaisesRegex(ValueError, "not confirmed"):
                self.prepare("partial")
        self.write(RECEIPT, b'{"state":"completed","counts":{"total":3,"success":3,"skipped":0}}')
        self.assertEqual(s.run_state(self.root, RUN), "complete")

    def test_safety_boundaries(self):
        for name in ("/absolute", "a/../file", "a//x", "a/./x", "AUX.doc", "a/CON", ".Git/config",
                     "a./x", "a /x", "a:bad", Path.cwd().anchor + "outside", "folder/NUL", "a\0x"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                s.relative(name)
        for name in ("20260230v1", "20261201v0", "release"):
            with self.assertRaises(ValueError):
                s.edition_id(name)
        for name in ("../bad", "CON", "tag..bad", "20261201v1"):
            with self.assertRaises(ValueError):
                self.prepare(name)
        for folder in ("code", "papers/demo", ".git", "experiments/runs"):
            with self.assertRaises(ValueError):
                s.safe_output(self.root, self.cfg, self.root / folder)
        with self.assertRaisesRegex(ValueError, "inbox"):
            self.prepare("bad", runs=[], files=["papers/demo/main.tex"])
        self.write(s.INBOX + "password.txt", b"ghp_" + b"X"*40)
        with self.assertRaisesRegex(ValueError, "credential"):
            self.prepare("bad", runs=[], files=[s.INBOX + "password.txt"])
        self.write(s.INBOX + ".env", b"x")
        with self.assertRaisesRegex(ValueError, "sensitive"):
            self.prepare("bad", runs=[], files=[s.INBOX + ".env"])
        self.assertFalse((self.root / "archive/snapshots").exists())

    def test_symlinks_refused(self):
        link = self.root / s.INBOX / "borrowed"
        try:
            link.symlink_to(self.root / DATA)
        except OSError:
            if os.name != "nt":
                raise
            # A junction exercises the same Windows reparse-point check without elevated privileges.
            subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
                            "New-Item -ItemType Junction -Path $env:TEST_LINK -Target $env:TEST_DATA "
                            "-ErrorAction Stop | Out-Null"], check=True,
                           env={**os.environ, "TEST_LINK": str(link), "TEST_DATA": str((self.root / DATA).parent)})
        with self.assertRaisesRegex(ValueError, "Unsafe"):
            self.prepare("linked", runs=[], files=[s.INBOX + "borrowed"])

    def test_partial_run_no_changes_and_clean_planner(self):
        self.write(s.RUNS + RUN + "/progress.json", b'{"status":"running"}')
        with self.assertRaisesRegex(ValueError, "not confirmed"):
            self.prepare("partial")
        self.write(s.RUNS + RUN + "/progress.json", b'{"status":"finished"}')
        self.prepare("snapshot")
        with self.assertRaisesRegex(ValueError, "Nothing"):
            self.prepare("no-change")
        self.assertEqual(archive.candidates(archive.inspect(self.root, self.cfg, self.chain())), [RUN])
        with self.assertRaisesRegex(ValueError, "hash"):
            archive.candidates(archive.inspect(self.root, self.cfg, self.chain(), quick=True))
        self.cfg["keep_runs"] = [RUN]
        self.assertEqual(archive.candidates(archive.inspect(self.root, self.cfg, self.chain())), [])
        self.cfg["keep_runs"] = []
        self.write(DATA, b"changed")
        self.assertEqual(archive.candidates(archive.inspect(self.root, self.cfg, self.chain())), [])

    def test_mode_selection(self):
        self.assertEqual(restore.resolve_mode(None, None), "research")
        self.assertEqual(restore.resolve_mode(None, "milestone"), "assets")
        self.assertEqual(restore.resolve_mode(None, "20261201v1"), "paper")
        with self.assertRaises(ValueError):
            restore.resolve_mode("research", "milestone")
        with self.assertRaises(ValueError):
            restore.resolve_mode("pdf", "20261201v1")

    def test_cli_preview_has_no_side_effects(self):
        args = ["archive.py", "prepare", "--tag", "preview", "--run", RUN, "--dry-run"]
        with patch.object(archive, "ROOT", self.root), patch.object(sys, "argv", args):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                archive.main()
            self.assertEqual(json.loads(out.getvalue())["files"], 2)
        self.assertFalse((self.root / "archive/snapshots").exists())
        self.assertFalse((self.root / "working").exists())

    @unittest.skipUnless(shutil.which("zstd"), "Only legacy archives use zstd")
    def test_legacy_zstd_and_gzip_delta(self):
        buf = io.BytesIO()
        old_pdf = "papers/demo/working/manuscript_backups/old.pdf"
        with tarfile.open(fileobj=buf, mode="w") as tar:
            supervision = "work/experiment-supervision/run.json"
            for name in (DATA, old_pdf, supervision):
                meta = tarfile.TarInfo(name)
                meta.size = 3
                tar.addfile(meta, io.BytesIO(b"old"))
        data = subprocess.check_output(["zstd", "-q", "-c"], input=buf.getvalue())
        volumes = [self.write("working/cache/old.001", data[:11]), self.write("working/cache/old.002", data[11:])]
        spec = dict(tag="legacy", repository=self.cfg["repository"], files=3, bytes=9,
                    parts=[s.asset(v) for v in volumes])
        self.write("archive/manifest.json", s.canonical(spec))
        self.write("archive/pdf.json", s.canonical(dict(spec, parts=[])))
        self.write("archive/history.json.gz", gzip.compress(s.canonical({DATA:s.digest(b"old"),
                                                                        old_pdf:s.digest(b"old"),
                                                                        supervision:s.digest(b"old")})))
        self.cfg.update(legacy=True, repository="owner/renamed", repository_id=1,
                        previous_repositories=[spec["repository"]])
        self.transfer()
        self.prepare("new")
        dest = self.root / "out"
        self.assertEqual(self.restore(dest=dest), 5)
        self.assertEqual((dest / "working/experiment-supervision/run.json").read_bytes(), b"old")
        self.assertFalse((dest / "work").exists())
        self.assertEqual((dest / DATA).read_bytes(), b"first version")
        self.assertEqual((dest / "papers/demo/backups/old.pdf").read_bytes(), b"old")
        self.assertFalse((dest / old_pdf).exists())


    def test_mocked_publish_preview_resume_and_idempotency(self):
        self.prepare("review", size=55)
        remote = SimulatedRelease(self.root, self.cfg)
        self.assertEqual(remote.publish(self.chain(), False), "preview only")
        self.assertFalse(remote.events)
        remote.interrupt = True
        with self.assertRaisesRegex(RuntimeError, "interrupted"):
            remote.publish(self.chain(), True)
        self.assertTrue(remote.draft)
        self.assertNotIn("publish", remote.events)
        self.assertEqual(remote.publish(self.chain(), True), "published and downloaded")
        self.assertEqual(remote.events[-2:], ["download", "publish"])
        self.assertEqual(remote.events.count("draft"), 1)
        self.assertEqual(remote.events.count("upload"), len(remote.items))
        self.assertEqual(remote.publish(self.chain(), True), "already published")
        self.assertEqual(remote.events.count("publish"), 1)

    def test_mocked_remote_fails_closed(self):
        record = self.prepare("stop")
        remote = SimulatedRelease(self.root, self.cfg)
        remote.draft = True
        remote.items["other"] = {"name": "other"}
        with self.assertRaisesRegex(ValueError, "Unrecognized"):
            remote.publish(self.chain(), False)
        with self.assertRaisesRegex(ValueError, "Unrecognized"):
            remote.publish(self.chain(), True)
        name = record["parts"][0]["name"]
        remote.items = {name: {"name": name, "state": "starter"}}
        with self.assertRaisesRegex(ValueError, "unfinished"):
            remote.publish(self.chain(), True)
        self.assertNotIn("publish", remote.events)
        remote.draft = False
        remote.items.clear()
        with patch.object(remote, "private", return_value={"id": 42}):
            with self.assertRaisesRegex(ValueError, "repository changed"):
                remote.publish(self.chain(), True)
        self.assertFalse(remote.events)
        with patch.object(remote, "request", return_value={"private": False}):
            with self.assertRaisesRegex(ValueError, "public"):
                remote.private()


class SimulatedRelease(GitHub):
    """No network, credentials, Git writes, tags or repository creation."""

    def __init__(self, root, cfg):
        self.root, self.cfg = root, cfg
        self.repo = dict(id=1, private=True, full_name=cfg["repository"])
        self.items, self.payloads, self.checked, self.events = {}, {}, {}, []
        self.draft = self.live = self.interrupt = False
        self.tag = s.snapshots(root, cfg)[-1]["tag"]

    def verify_branch(self, root, cfg):
        return HEAD, PIN

    def verify_history(self, records):
        if records != s.snapshots(self.root, self.cfg):
            raise ValueError("History changed")

    def fetch(self, listing, items, cache):
        self.events.append("download")
        for item in items:
            self.match(listing[item["name"]], item)
            s.install(cache / item["name"], io.BytesIO(self.payloads[item["name"]]), item["sha256"])

    def request(self, method, path, **kwargs):
        release = dict(tag_name=self.tag, target_commitish=HEAD, draft=self.draft, id=1)
        if method == "GET":
            if not path:
                return self.repo
            if path.startswith("/releases/tags/"):
                return release if self.live else None
            if path.startswith("/git/ref/tags/"):
                return {"object":{"sha":HEAD}} if self.live else None
            if path.startswith("/releases?"):
                return [release] if self.draft else []
            if path.startswith("/releases/1/assets?"):
                return list(self.items.values())
        if method == "POST" and path == "/releases" and kwargs["json"]["draft"]:
            self.events.append("draft")
            self.draft = True
            return dict(release, draft=True)
        if method == "POST" and path == "/releases/1/assets":
            if self.interrupt and self.items:
                self.interrupt = False
                raise RuntimeError("interrupted")
            name = kwargs["params"]["name"]
            if name in self.items or not self.draft:
                raise AssertionError("Duplicate upload or no draft")
            self.events.append("upload")
            data = self.payloads[name] = kwargs["data"].read()
            self.items[name] = dict(state="uploaded", size=len(data), name=name, digest="sha256:" + s.digest(data))
            return self.items[name]
        if method == "PATCH" and path == "/releases/1" and kwargs["json"]["draft"] is False:
            self.events.append("publish")
            self.live, self.draft = True, False
            return dict(release, draft=False)
        raise AssertionError((method, path))


if __name__ == "__main__":
    unittest.main()
