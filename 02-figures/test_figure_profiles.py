"""Offline round trips with synthetic references and an isolated local library."""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import figure_profiles as profiles
from concept_style import node_style
from PIL import Image, PngImagePlugin

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "data-plots" / "scripts"))
sys.path.insert(0, str(HERE / "concept-pptx" / "scripts"))


class Figures(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.work = Path(folder.name).resolve()
        self.home = self.work / "preferences"
        ctx = patch.dict(os.environ, PAPER_WORKFLOW_HOME=str(self.home),
                         MPLBACKEND="Agg", MPLCONFIGDIR=str(self.work / "mpl"))
        ctx.start()
        self.addCleanup(ctx.stop)
        self.chart = {"kind": "data", "axes": "open", "markers": ["o", "s"], "ticks": "out"}
        self.diagram = {"kind": "concept", "shape": "ellipse", "fill": "plain"}

    def cli(self, *args, spec=None, ok=True):
        proc = subprocess.run([sys.executable, "-X", "utf8", "-B", str(HERE / "figure_profiles.py"), *args],
                              cwd=self.work, text=True, encoding="utf-8", capture_output=True,
                              input=json.dumps(spec) if spec else "", timeout=60)
        self.assertEqual(proc.returncode == 0, ok, proc.stderr or proc.stdout)
        return proc.stdout

    def test_no_library_needed(self):
        self.assertEqual(json.loads(self.cli("list")), [])
        self.cli("gallery", "--out", "empty.html")
        empty = (self.work / "empty.html").read_text(encoding="utf-8")
        self.assertIn("暂无匹配的风格", empty)
        self.assertNotIn("<article>", empty)
        self.assertTrue(node_style()["text"])
        from figure_style import paper_context, series_styles
        with paper_context():
            self.assertEqual(len(series_styles(["North", "South"])), 2)
        self.assertFalse(self.home.exists())

    def test_local_sample_without_source_or_metadata(self):
        private = "fixture-hidden-text"
        image = Image.new("RGB", (180, 100), "white")
        image.paste("#00609F", (30, 25, 60, 85))
        image.paste("#B43118", (90, 25, 120, 85))
        notes = PngImagePlugin.PngInfo()
        notes.add_text("Comment", private)
        ref = self.work / (private + ".png")
        image.save(ref, pnginfo=notes)
        before = ref.read_bytes()
        sampled = json.loads(self.cli("sample", "--kind", "data", ref))
        self.assertEqual(set(sampled["palette"]), {"#00609F", "#B43118"})
        self.assertEqual(before, ref.read_bytes())
        self.assertFalse(self.home.exists())
        result = self.cli("save", "--name", "Plot", "--confirm", "--draft", "-", spec=sampled)
        self.assertEqual(json.loads(result)["visual"], sampled)
        members = list(profiles.library().iterdir())
        self.assertEqual([p.name for p in members], ["1-1.json"])
        self.assertNotIn(private, members[0].read_text(encoding="utf-8"))
        self.assertNotIn(str(self.work), members[0].read_text(encoding="utf-8"))

    def test_temporary_draft_unchanged_after_saving(self):
        self.cli("preview", "--draft", "-", "--out", "before.png", spec=self.diagram)
        self.assertFalse(self.home.exists())
        self.cli("save", "--name", "样式甲", "--draft", "-", spec=self.diagram, ok=False)
        self.cli("save", "--name", "样式甲", "--con", "--draft", "-", spec=self.diagram, ok=False)
        self.assertFalse(self.home.exists())
        self.cli("save", "--name", "样式甲", "--confirm", "--draft", "-", spec=self.diagram)
        self.cli("preview", "--style", "样式甲@1", "--out", "after.png")
        self.assertEqual((self.work / "before.png").read_bytes(), (self.work / "after.png").read_bytes())
        self.cli("preview", "--style", "1", "--out", "after.png", ok=False)

    def test_legacy_preview_direction_is_not_part_of_new_styles(self):
        legacy = dict(self.diagram, flow="vertical")
        self.assertNotIn("flow", node_style())
        self.assertEqual(node_style(legacy), node_style(self.diagram))
        saved = profiles.save(legacy, "Sample", confirmed=True)
        self.assertEqual(saved["visual"], self.diagram)
        self.assertEqual(legacy["flow"], "vertical")
        path = profiles.library() / "1-1.json"
        path.write_text(json.dumps(dict(saved, visual=legacy)), encoding="utf-8")
        old = profiles.resolve("1@1")
        updated = profiles.save(old["visual"], "Sample", confirmed=True, revise=True)
        self.assertEqual(profiles.resolve("1@1")["visual"], legacy)
        self.assertEqual(updated["visual"], self.diagram)
        self.assertEqual(node_style("1@1"), node_style("1"))
        with self.assertRaises(ValueError):
            profiles.save(dict(kind="concept", flow="horizontal"), "OnlyLayout", confirmed=True)

    def test_stable_number_and_revisions(self):
        first = profiles.save(self.diagram, "甲", confirmed=True)
        profiles.save(self.chart, "乙", confirmed=True)
        with self.assertRaises(ValueError):
            profiles.save(self.chart, "甲", confirmed=True, revise=True)
        updated = dict(self.diagram, shape="rounded")
        with self.assertRaises(ValueError):
            profiles.save(updated, "甲", confirmed=True)
        second = profiles.save(updated, "甲", confirmed=True, revise=True)
        self.assertEqual(profiles.resolve("1@1"), first)
        self.assertEqual(profiles.resolve("甲@2"), second)
        self.assertEqual(profiles.resolve("1"), second)
        self.assertEqual(profiles.save(updated, "甲", confirmed=True, revise=True), second)
        self.assertEqual(len(list(profiles.library().iterdir())), 3)
        with self.assertRaises(ValueError):
            profiles.visual("1", "data")
        self.assertEqual(node_style("1@1")["shape"], "ellipse")
        self.assertEqual(node_style("1")["shape"], "rounded")

    def test_selector_and_history_gallery(self):
        first = profiles.save(self.chart, "Plot A", confirmed=True)
        revised = dict(self.chart, axes="box")
        second = json.loads(self.cli("save", "--name", "plot a", "--confirm", "--revise",
                                     "--draft", "-", spec=revised))
        profiles.save(self.diagram, "Other", confirmed=True)
        for selector in ("用 1 号", "请选择第１号！", "我选1", "Ｐｌｏｔ Ａ"):
            self.assertEqual(profiles.resolve(selector), second)
        self.assertEqual(json.loads(self.cli("show", "请选第１号＠１")), first)
        self.assertEqual(json.loads(self.cli("history", "第１号")), [first, second])
        self.assertEqual(json.loads(self.cli("list", "--kind", "data")), [second])
        self.cli("gallery", "--history", "1号", "--kind", "concept", "--out", "choices.html", ok=False)
        self.cli("gallery", "--history", "Plot A", "--kind", "data", "--out", "choices.html")
        page = (self.work / "choices.html").read_text(encoding="utf-8")
        self.assertLess(page.index("1@1"), page.index("1@2"))
        self.assertEqual(page.count("data:image/png;base64,"), 2)
        self.assertNotIn("Other", page)

    def test_existing_catalog_names_and_order(self):
        root = self.home / "styles"
        root.mkdir(parents=True)
        for number, name in enumerate(("Test A", "TestA", "用1号", "①"), start=1):
            row = dict(schema=1, number=number, revision=1, name=name, visual=self.chart)
            (root / f"{number}-1.json").write_text(json.dumps(row), encoding="utf-8")
            self.assertEqual(profiles.resolve(name), row)
        with self.assertRaises(ValueError):
            profiles.resolve("TEST  A")
        for version in range(2, 11):
            profiles.save(dict(self.chart, text_pt=version + 4), "Test A", confirmed=True, revise=True)
        self.assertEqual([r["revision"] for r in profiles.history("1")], list(range(1, 11)))
        self.assertEqual(profiles.resolve("TestA")["revision"], 1)
        self.assertEqual(profiles.resolve("１")["name"], "Test A")
        self.assertEqual(profiles.save(self.diagram, "选择题", confirmed=True)["number"], 5)

    def test_history_rejects_mismatched_revisions(self):
        profiles.save(self.chart, "Plot", confirmed=True)
        profiles.save(dict(self.chart, axes="box"), "Plot", confirmed=True, revise=True)
        path = profiles.library() / "1-1.json"
        row = json.loads(path.read_text(encoding="utf-8"))
        for change in ({"name": "Other"}, {"visual": self.diagram}):
            path.write_text(json.dumps({**row, **change}), encoding="utf-8")
            with self.assertRaises(ValueError):
                profiles.history("Plot")
            with self.assertRaises(ValueError):
                profiles.resolve("1@1")

    def test_unsafe_or_nonvisual_fields(self):
        for extra in [{"source_path":"x"}, {"notes":"x"}, {"label":"example"},
                      {"palette":["red"]}, {"grid":True}, {"text_pt":float("nan")},
                      {"text.usetex":True}, {"markers":["#"]}]:
            with self.assertRaises(ValueError):
                profiles.save({**self.diagram, **extra}, "Test", confirmed=True)
        for name in ["../bad", "12", "a@b", "x/y", "用1号", "第２号"]:
            with self.assertRaises(ValueError):
                profiles.save(self.diagram, name, confirmed=True)
        with self.assertRaises(ValueError):
            profiles.save(self.chart, "Plot")
        self.assertFalse(self.home.exists())

    def test_rejects_installation_directory(self):
        with patch.dict(os.environ, PAPER_WORKFLOW_HOME=str(HERE)):
            with self.assertRaises(ValueError):
                profiles.library()

    def test_rejects_other_skills_and_git_worktrees(self):
        for subdir, marker in (("skill", "SKILL.md"), ("repo", ".git"), ("checkout", ".git")):
            parent = self.work / subdir
            parent.mkdir()
            if subdir == "repo":
                (parent / marker).mkdir()
            else:
                (parent / marker).touch()
            home = parent / "nested" / "preferences"
            with patch.dict(os.environ, PAPER_WORKFLOW_HOME=str(home)):
                with self.assertRaises(ValueError):
                    profiles.save(self.chart, "Chart", confirmed=True)
            self.assertFalse(home.exists())

    def test_gallery_is_filtered(self):
        profiles.save(self.diagram, "Diagram", confirmed=True)
        profiles.save(self.chart, "Chart", confirmed=True)
        self.cli("gallery", "--kind", "data", "--out", "choices.html")
        page = (self.work / "choices.html").read_text(encoding="utf-8")
        self.assertIn("Chart", page)
        self.assertNotIn("Diagram", page)
        self.assertEqual(page.count("data:image/png;base64,"), 1)
        self.assertNotIn(str(self.home), page)

    def test_data_options_and_export(self):
        from figure_style import paper_context, series_styles, dot_styles, bar_styles, export_figure
        import matplotlib as mpl
        from matplotlib.figure import Figure
        before = mpl.rcParams["axes.spines.top"]
        names = ["West", "East"]
        draft = dict(self.chart, markers=["v", "o"], lines=["--", "-"], text_pt=9, grid="x")
        profiles.save(draft, "Lines", confirmed=True)
        with paper_context(style="Lines@1"):
            fig = Figure(figsize=(3, 2))
            ax = fig.subplots()
            self.assertFalse(ax.spines["top"].get_visible())
            lines = series_styles(names)
            self.assertEqual(lines["West"]["marker"], "v")
            self.assertEqual(dot_styles(names)["East"]["linestyle"], "none")
            self.assertIn("hatch", bar_styles(names)["East"])
            ax.plot([1, 2], [3, 4], **lines["West"])
            files = export_figure(fig, self.work / "figure", formats=("eps", "pdf", "svg"))
            self.assertTrue(all(p.stat().st_size > 100 for p in files))
            self.assertIn(b"/FontType 42", files[0].read_bytes())
        self.assertEqual(before, mpl.rcParams["axes.spines.top"])

    def test_single_series_gallery_does_not_weaken_real_plot_checks(self):
        from figure_style import DuplicateEncoding, paper_context, series_styles
        single = dict(self.chart, markers=["o"], lines=["-"], palette=["#185D80"])
        profiles.save(single, "Single", confirmed=True)
        profiles.save(self.chart, "Other", confirmed=True)
        with paper_context(style="Single"):
            with self.assertRaises(DuplicateEncoding):
                series_styles(["A", "B"])
        self.cli("gallery", "--kind", "data", "--out", "comparison.html")
        html = (self.work / "comparison.html").read_text(encoding="utf-8")
        self.assertEqual(html.count("data:image/png;base64,"), 2)

    def test_concept_audit(self):
        from audit_pptx_style import audit_pptx
        from tests_native_objects import fixture
        path = self.work / "new.pptx"
        fixture(path)
        profiles.save(self.diagram, "Nodes", confirmed=True)
        report = audit_pptx(path, style="Nodes")
        self.assertTrue(any("ellipse" in text for text in report["warnings"]))
        self.assertEqual(report["warnings"], audit_pptx(path, style=self.diagram)["warnings"])


if __name__ == "__main__":
    unittest.main()
