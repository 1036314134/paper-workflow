"""Synthetic, local round trips. No existing paper, style library or network needed."""
from __future__ import annotations

from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from check_figure import main


class Checks(unittest.TestCase):
    def setUp(self):
        out = TemporaryDirectory(dir=Path(__file__).resolve().parent)
        self.addCleanup(out.cleanup)
        self.root = Path(out.name)
        self.rules = self.root / "requirements.json"
        self.args = ["--rules", self.rules, "--venue", "Example", "--year", "2001",
                     "--stage", "initial", "--strict"]

    def cli(self, *argv, status=0):
        stdout, stderr = StringIO(), StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            result = main([str(x) for x in argv])
        self.assertEqual(result, status, stderr.getvalue() or stdout.getvalue())
        return json.loads(stdout.getvalue()) if stdout.getvalue() else None

    def limits(self, **limits):
        doc = dict(venue="Example", year=2001, stage="initial", source="synthetic",
                   checked_on="2000-12-20", limits=limits)
        self.rules.write_text(json.dumps(doc), encoding="utf-8")

    def test_duplicate_limits(self):
        from figure_sources import unique_fields
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            json.loads('{"limits":{"min_dpi":300,"min_dpi":30}}', object_pairs_hook=unique_fields)

    def test_palette(self):
        result = self.cli("palette", "000000", "#000000", "FFFFFF")
        self.assertEqual(result["samples"][0]["contrast"], 21)
        self.assertTrue(result["samples"][2]["review"])
        self.assertEqual(result["similar_gray"], [{"indices": [1, 2], "delta_Lstar": 0}])
        self.cli("palette", "ABC", status=2)
        self.cli("palette", "010101", "--gray-gap", "nan", status=2)

    def test_storage_and_placement(self):
        from PIL import Image
        for name in ("test.png", "test.jpg", "test.tif"):
            with self.subTest(name=name):
                file = self.root / name
                Image.new("RGB", (600, 300)).save(file, dpi=(100, 100))
                info = self.cli("inspect", file, "--width-mm", 50.8)
                self.assertAlmostEqual(info["width_mm"], 152.4, delta=0.1)
                self.assertAlmostEqual(info["placed_height_mm"], 25.4)
                self.assertAlmostEqual(info["effective_dpi"], 300)
                self.assertFalse(info["alpha"])
                self.limits(min_dpi=300, max_width_mm=51, allow_alpha=False)
                self.cli("inspect", file, "--width-mm", 50.8, *self.args)
                self.assertEqual(self.cli("inspect", file, *self.args, status=1)["checks"]["min_dpi"], "review")

    def test_alpha_and_missing_dpi(self):
        from PIL import Image
        png = self.root / "alpha.png"
        self.limits(formats=["PNG"], allow_alpha=False)
        for alpha in (255, 7):
            Image.new("RGBA", (3, 2), (10, 20, 30, alpha)).save(png)
            info = self.cli("inspect", png, *self.args, status=1)
            self.assertTrue(info["alpha"])
            self.assertEqual(info["translucent_pixels"], alpha != 255)
            self.assertNotIn("stored_dpi", info)
            self.assertEqual(info["checks"]["allow_alpha"], "mismatch")

    def test_uninspected_tiff_pages_need_review(self):
        from PIL import Image
        file = self.root / "multipage.tiff"
        Image.new("RGB", (120, 90)).save(file, save_all=True,
                                         append_images=[Image.new("RGBA", (100, 100))])
        self.limits(allow_alpha=False, max_width_mm=12, min_dpi=200)
        info = self.cli("inspect", file, "--width-mm", 10, *self.args, status=1)
        self.assertEqual(info["frames"], 2)
        self.assertEqual(set(info["checks"].values()), {"review"})

    def test_input_errors(self):
        from PIL import Image
        path = self.root / "test.png"
        Image.new("RGB", (100, 100)).save(path, format="JPEG")
        self.cli("inspect", path, status=2)
        self.cli("inspect", path, "--strict", status=2)
        self.cli("inspect", self.root / "absent.pdf", status=2)

    def test_svg(self):
        file = self.root / "vector.svg"
        file.write_text('<svg width="2in" height="96px"><text>abc</text></svg>', encoding="utf-8")
        info = self.cli("inspect", file)
        self.assertTrue(info["text_elements"])
        self.assertEqual(info["width_mm"], 50.8)
        self.assertEqual(info["height_mm"], 25.4)
        file.write_text('<svg viewBox="0 0 5 2"/>', encoding="utf-8")
        self.limits(max_width_mm=25, max_height_mm=10)
        self.cli("inspect", file, *self.args, status=1)
        info = self.cli("inspect", file, "--width-mm", 25, *self.args)
        self.assertIsNone(info["width_mm"])
        self.assertEqual(info["placed_height_mm"], 10)
        file.write_text('<!DOCTYPE svg [<!ENTITY x "x">]><svg/>', encoding="utf-8")
        self.cli("inspect", file, status=2)

    def test_pdf(self):
        from pypdf import PdfWriter
        from pypdf.generic import DictionaryObject, NameObject as N
        file = self.root / "figure.pdf"
        writer = PdfWriter()
        page = writer.add_blank_page(width=144, height=72)
        page.rotate(90)
        font = DictionaryObject({N("/Subtype"): N("/Type3"), N("/Type"): N("/Font")})
        page[N("/Resources")][N("/Font")] = DictionaryObject({N("/F"): font})
        writer.add_blank_page(width=72, height=72)
        writer.write(file)
        self.limits(max_pages=1, allow_type3=False, require_embedded_fonts=True, max_width_mm=90)
        info = self.cli("inspect", file, *self.args, status=1)
        self.assertEqual(info["width_mm"], 25.4)
        self.assertEqual(info["checks"], {"max_pages": "mismatch", "allow_type3": "mismatch",
                                          "require_embedded_fonts": "review", "max_width_mm": "review"})

    def test_eps(self):
        path = self.root / "img.eps"
        path.write_bytes(b"%!PS-Adobe-3.0 EPSF-3.0\n%%BoundingBox: 0 0 180 72\n"
                         b"%%HiResBoundingBox: 0 0 178.50 72.0\n")
        self.limits(formats=["PDF"], max_bytes=5, allow_alpha=False)
        report = self.cli("inspect", path, *self.args[:-1])
        self.assertAlmostEqual(report["width_mm"], 178.5 * 25.4 / 72)
        self.assertEqual(report["checks"], {"formats": "mismatch", "max_bytes": "mismatch",
                                            "allow_alpha": "review"})
        self.cli("inspect", path, "--width-mm", -7, status=2)

    def test_wrong_context_and_typos(self):
        path = self.root / "img.svg"
        path.write_bytes(b'<svg width="10in" height="10in"/>')
        self.limits(max_width_mm=300)
        for i in (3, 5, 7):
            wrong = self.args.copy()
            wrong[i] = "2002"
            self.cli("inspect", path, *wrong, status=2)
        self.limits(max_widh_mm=300)
        self.cli("inspect", path, *self.args, status=2)
        self.limits(max_width_mm=float("inf"))
        self.cli("inspect", path, *self.args, status=2)
        self.cli("inspect", path, "--stage", "initial", status=2)

    def test_sources(self):
        names = ("image.svg", "input.csv", "code.py", "样式.json", "plan.txt")
        for name in names:
            (self.root / name).write_text(name, encoding="utf-8")
        args = ["list.json", "--root", self.root]
        values = ["--figure", names[0], "--data", names[1], "--script", names[2],
                  "--style-file", names[3], "--source", names[4], "--style", "local", "--version", 2]
        doc = self.cli("record", *args, *values)
        self.assertNotIn(self.root.name, json.dumps(doc))
        self.assertEqual(self.cli("verify", *args)["count"], 5)
        self.cli("record", *args, *values, status=2)
        (self.root / names[2]).write_text("changed", encoding="utf-8")
        (self.root / names[0]).rename(self.root / "moved.svg")
        delta = self.cli("verify", *args, status=1)["changes"]
        self.assertEqual([r["state"] for r in delta], ["missing", "changed"])
        doc["files"][0]["path"] = "../out"
        (self.root / "list.json").write_text(json.dumps(doc), encoding="utf-8")
        self.cli("verify", *args, status=2)

    def test_reject_nonlocal_sources(self):
        path = self.root / "test.svg"
        path.write_bytes(b"<svg/>")
        for name in ("../test.svg", r"..\test.svg", "/test.svg", path, r"C:\test.svg", "test.svg:info"):
            self.cli("record", "list.json", "--root", self.root, "--figure", name, status=2)
        self.assertFalse((self.root / "list.json").exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
