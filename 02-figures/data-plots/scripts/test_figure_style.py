"""Synthetic plot styles with no dependency on a user's library."""
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))


class PlotStyles(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        work = TemporaryDirectory()
        cls.addClassCleanup(work.cleanup)
        env = patch.dict(os.environ, MPLCONFIGDIR=work.name, MPLBACKEND="Agg")
        env.start()
        cls.addClassCleanup(env.stop)
        import figure_style
        cls.plot = figure_style

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)
        self.home = self.work / "preferences"
        env = patch.dict(os.environ, PAPER_WORKFLOW_HOME=str(self.home))
        env.start()
        self.addCleanup(env.stop)

    def preset(self):
        self.home.mkdir()
        (self.home / "curve.mplstyle").write_text(
            "axes.spines.top: False\nxtick.direction: inout\nlines.markersize: 11\n"
            "axes.prop_cycle: cycler('color', ['123457','432176']) + cycler('marker', ['x','+'])\n"
            "patch.linewidth: 1.25\nsavefig.bbox: tight\n",
            encoding="utf-8")
        spec = {"kind": "data", "text_pt": 11}
        details = dict(aliases=["CurveDemo"], preset="curve.mplstyle", hatches=["x", "o"],
                       bar_edge="#243658", dot_size=12, hollow_edge_width=1.2, zorder_base=3)
        row = self.plot.profiles.save(spec, "Curve", confirmed=True, details=details)
        config = self.home / "02-figures/style-picker/catalog.json"
        config.parent.mkdir(parents=True)
        config.write_text(json.dumps({"defaults": {"data": row["number"]}}), encoding="utf-8")
        return row

    def test_no_library_or_implicit_preset(self):
        p = self.plot
        for selector in (None, "default"):
            with p.paper_context(style=selector):
                self.assertEqual(p.mpl.rcParams["xtick.direction"], p.mpl.rcParamsDefault["xtick.direction"])
                self.assertEqual(len(p.bar_styles(["A", "B"])), 2)
        self.assertFalse(self.home.exists())
        with patch.object(p.profiles, "default_style", side_effect=AssertionError), \
                patch.object(p.profiles, "resolve", side_effect=AssertionError):
            for draft in ({}, {"kind": "data", "marker_fill": "hollow"}):
                with p.paper_context(style=draft):
                    self.assertEqual(p.series_styles(["A"])["A"]["color"], p.COLORS[0])

    def test_legacy_preset_does_not_override_project_layout(self):
        self.preset()
        with (self.home / "curve.mplstyle").open("a", encoding="utf-8") as file:
            file.write("figure.figsize: 8, 3\nfigure.subplot.left: 0.3\nlegend.loc: upper right\n")
        p = self.plot
        for size in ([3, 6], [5, 2]):
            layout = {"figure.figsize": size, "figure.subplot.left": 0.15, "legend.loc": "lower left"}
            with p.mpl.rc_context(layout), p.paper_context(style="Curve@1"):
                self.assertEqual({key: p.mpl.rcParams[key] for key in layout}, layout)
                self.assertEqual(p.mpl.rcParams["lines.markersize"], 11)

    def test_explicit_default_name_precedes_configured_default(self):
        p = self.plot
        self.preset()
        spec = dict(kind="data", palette=["#456123"])
        p.profiles.save(spec, "default", confirmed=True)
        p.profiles.save(dict(spec, palette=["#789456"]), "default", confirmed=True, revise=True)
        with p.paper_context(style="default"):
            self.assertEqual(p.COLORS, ("#789456",))
            with p.paper_context(style=None):
                self.assertEqual(p.COLORS[0], "#123457")
            self.assertEqual(p.COLORS, ("#789456",))
        with p.paper_context(style="default@1"):
            self.assertEqual(p.COLORS, ("#456123",))

    def test_preset_versions_and_nested_draft(self):
        p = self.plot
        saved = self.preset()
        names = ["A", "B"]
        bars = p.bar_styles(names)
        self.assertEqual(bars["A"], dict(color="#123457", edgecolor="#243658", linewidth=1.25, hatch="x"))
        self.assertEqual(p.dot_styles(names)["A"]["markersize"], 12)
        for selector in (None, "default", "CurveDemo", saved["number"], "Curve@1"):
            with p.paper_context(style=selector):
                self.assertEqual(p.mpl.rcParams["xtick.direction"], "inout")
                self.assertIsNone(p.mpl.rcParams["savefig.bbox"])
                self.assertEqual(p.series_styles(names)["B"]["marker"], "+")
                self.assertEqual(p.bar_styles(names), bars)
                with p.paper_context(style={"kind": "data", "axes": "open", "palette": ["#618328"]}):
                    self.assertEqual(p.series_styles(names)["A"]["color"], "#618328")
                    self.assertNotEqual(p.mpl.rcParams["lines.markersize"], 11)
                    with p.paper_context():
                        self.assertEqual(p.bar_styles(names), bars)
                    self.assertFalse(p.mpl.rcParams["axes.spines.top"])
                self.assertEqual(p.mpl.rcParams["lines.markersize"], 11)

    def test_explicit_box_and_marker_compatibility(self):
        from matplotlib.figure import Figure
        p = self.plot
        draft = dict(kind="data", axes="open", markers=["o", "x"], background="#FAF8EF")
        with p.paper_context(style=draft):
            fig = Figure()
            ax = fig.subplots()
            self.assertFalse(ax.spines["top"].get_visible())
            p.enforce_full_box(fig, 4, 2)
            self.assertTrue(all(spine.get_visible() for spine in ax.spines.values()))
            for axis in (ax.xaxis, ax.yaxis):
                tick = axis.get_major_ticks()[0]
                self.assertTrue(tick.tick2line.get_visible())
                self.assertEqual(tick.tick2line.get_markersize(), 4)
                self.assertEqual(tick.get_tickdir(), "in")
            dots = p.dot_styles(["A", "B"], 9, {0})
            self.assertEqual(dots["A"]["markersize"], 9)
            self.assertEqual(dots["A"]["markerfacecolor"], "#FAF8EF")
            self.assertEqual(dots["B"]["markeredgecolor"], dots["B"]["color"])

    def test_revision_palette_keeps_other_preset_encodings(self):
        p = self.plot
        first = self.preset()
        changed = dict(first["visual"], palette=["#345822", "#123486"])
        p.profiles.save(changed, "Curve", confirmed=True, revise=True, details=first["details"])
        with p.paper_context(style="Curve@2"):
            self.assertEqual(p.COLORS, tuple(changed["palette"]))
            self.assertEqual(p.MARKERS, ("x", "+"))
        with p.paper_context(style="Curve@1"):
            self.assertEqual(p.COLORS[0], "#123457")

    def test_invalid_preset_and_duplicate_styles(self):
        p = self.plot
        self.preset()
        with self.assertRaises(p.DuplicateEncoding):
            p.series_styles(["A", "B", "C", "D", "E"])
        with self.assertRaises(ValueError):
            with p.paper_context(style={"kind": "concept", "text_pt": 10}):
                pass
        with self.assertRaises(ValueError):
            p._load_preset("../escape.mplstyle")
        with self.assertRaises(ValueError):
            with p.paper_context(language="unknown"):
                pass

    def test_repair_is_scoped_to_the_active_font(self):
        p = self.plot
        definition = ("/FontType 42 def /FontName /{0} def /FamilyName ({0}) def "
                      "/CharStrings 1 dict dup begin /{1} 2 def end readonly def "
                      "FontName currentdict end definefont pop\n")
        source = definition.format("Alpha", "a") + definition.format("Beta", "b")
        source += "/Alpha 10 selectfont /uni00000001 glyphshow /Beta 12 selectfont /uni00000001 glyphshow"
        with patch.object(p, "_glyph_order", side_effect=[["", "a"], ["", "b"]]):
            self.assertTrue(p._repair_glyphs(source).endswith(
                "/Alpha 10 selectfont /a glyphshow /Beta 12 selectfont /b glyphshow"))
        with self.assertRaises(ValueError):
            p._repair_glyphs(source.replace("uni00000001", "unknown"))

    def test_eps_type42_outside_context(self):
        from matplotlib.figure import Figure
        p = self.plot
        fig = Figure(figsize=(3, 2))
        fig.subplots().set_title("Computations")
        with p.mpl.rc_context(rc={"ps.fonttype": 3}):
            eps = p.save_eps(fig, self.work / "test.eps")
            self.assertIn(b"/FontType 42", eps.read_bytes())
            self.assertEqual(p.mpl.rcParams["ps.fonttype"], 3)


if __name__ == "__main__":
    unittest.main()
