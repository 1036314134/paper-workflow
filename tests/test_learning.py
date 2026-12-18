"""Exercise a new installation in a disposable repository using synthetic data only."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
WRITE = "01-writing/scripts/writing_styles.py"
TERMS = "01-writing/scripts/terminology_banlist.py"
FIG = "02-figures/figure_profiles.py"
PICK = "02-figures/style-picker/picker.py"


class Installation(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.base = Path(scratch.name).resolve()
        self.skill = self.base / "installed"
        self.lib = self.skill / "library"
        for name in (WRITE, TERMS, FIG, PICK, "library_paths.py", "SKILL.md", ".gitignore",
                     "02-figures/concept_style.py", "02-figures/data-plots/scripts/figure_style.py",
                     "02-figures/style_preview.py", "02-figures/style-picker/picker.html"):
            path = self.skill / name
            path.parent.mkdir(exist_ok=True, parents=True)
            shutil.copyfile(ROOT / name, path)
        (self.skill / ".git").mkdir()
        self.env = dict(os.environ, PYTHONUTF8="1", MPLBACKEND="Agg")
        self.env.pop("PAPER_WORKFLOW_HOME", None)

    def run_tool(self, script, *args, data=None, failure=False, raw=False):
        p = subprocess.run([sys.executable, "-X", "utf8", "-B", self.skill / script, *args],
                           input=json.dumps(data) if data is not None else None, encoding="utf-8",
                           capture_output=True, cwd=self.base, env=self.env, timeout=45)
        if failure:
            self.assertNotEqual(p.returncode, 0)
            self.assertNotIn("Traceback", p.stderr)
            return
        self.assertEqual(p.returncode, 0, p.stderr)
        return p.stdout if raw else json.loads(p.stdout)

    def test_empty_and_external(self):
        for cmd in [(WRITE, "catalog"), (TERMS, "list", "--json"), (FIG, "list")]:
            self.assertEqual(self.run_tool(*cmd), [])
        self.run_tool(PICK, "--scene", "method", "--out", "empty.html", raw=True)
        self.assertIn("暂无", (self.base / "empty.html").read_text(encoding="utf-8"))
        self.assertFalse(self.lib.exists())
        self.run_tool(TERMS, "add", "--en", "testword", "--reason", "test", raw=True)
        self.assertTrue((self.lib / "terminology.md").is_file())
        self.assertEqual(len(self.run_tool(TERMS, "list", "--json")), 1)
        self.env["PAPER_WORKFLOW_HOME"] = str(self.base / "other")
        self.assertEqual(self.run_tool(TERMS, "list", "--json"), [])
        self.env["PAPER_WORKFLOW_HOME"] = str(self.skill / "other")
        self.run_tool(TERMS, "add", "--en", "testword", "--reason", "test", failure=True)

    def test_distilled_rule_extends_existing_guide(self):
        guide = "01-writing/styles/简报/MODULE.md"
        path = self.lib / guide
        path.parent.mkdir(parents=True)
        path.write_text("# 中文简报\n", encoding="utf-8")
        self.assertEqual(self.run_tool(WRITE, "catalog"),
                         [dict(kind="简报", title="中文简报", guide=guide)])
        rule = dict(style="default", language="zh", kind="简报", section="abstract",
                    focus="范围", rule="交代对象。")
        self.run_tool(WRITE, "merge", data=[rule])
        self.assertFalse((self.lib / "writing-styles.json").exists())
        self.run_tool(WRITE, "merge", "--apply", data=[rule])
        self.run_tool(WRITE, "merge", "--apply", data=[dict(rule, rule="明确对象。", replaces=rule["rule"])])
        cmd = (WRITE, "resolve", "--language", "zh", "--section", "abstract")
        rows = self.run_tool(*cmd, "--kind", "简报")
        self.assertEqual(rows[0]["guide"], guide)
        self.assertEqual(rows[1]["rule"], "明确对象。")
        self.assertEqual(self.run_tool(*cmd), [])
        self.assertEqual(len(self.run_tool(WRITE, "catalog")), 1)

    def test_style_details_history_and_picker(self):
        from PIL import Image
        self.lib.mkdir()
        Image.new("RGB", (12, 8), "white").save(self.lib / "sample.png")
        (self.lib / "guide.md").write_text("# Example", encoding="utf-8")
        details = dict(aliases=["试样"], guide="guide.md", samples={"sample.png": "Example"})
        meta = self.base / "details.json"
        meta.write_text(json.dumps(details), encoding="utf-8")
        save = (FIG, "save", "--name", "示例", "--draft", "-", "--confirm")
        visual = dict(kind="concept", shape="rect")
        self.run_tool(*save, "--details", meta, data=visual)
        self.run_tool(*save, "--revise", data=dict(visual, shape="ellipse"))
        self.assertEqual(self.run_tool(FIG, "show", "试样@1")["visual"], visual)
        self.assertEqual(self.run_tool(FIG, "show", "1@2")["details"], details)
        details["cue"] = "文字修订"
        meta.write_text(json.dumps(details), encoding="utf-8")
        self.run_tool(*save, "--revise", "--details", meta, data=dict(visual, shape="ellipse"))
        self.assertEqual(len(self.run_tool(FIG, "history", "试样")), 3)
        self.run_tool(FIG, "save", "--name", "新图", "--draft", "-", "--confirm", data=visual)
        self.run_tool(PICK, "--scene", "method", "--out", "preview.html", raw=True)
        html = (self.base / "preview.html").read_text(encoding="utf-8")
        self.assertIn("文字修订", html)
        self.assertIn("独立参数示例", html)
        self.assertEqual(html.count("data:image/webp;base64,"), 2)
        self.assertNotIn(str(self.lib), html)
        for name in ("../SKILL.md", str(self.skill / "SKILL.md"), "sample.png"):
            meta.write_text(json.dumps(dict(guide=name)), encoding="utf-8")
            self.run_tool(*save, "--revise", "--details", meta, data=visual, failure=True)
        self.assertEqual(len(self.run_tool(FIG, "history", "示例")), 3)


if __name__ == "__main__":
    unittest.main()
