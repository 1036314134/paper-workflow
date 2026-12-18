"""Synthetic review, response and manuscript versions."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


class Rebuttal(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for name, content in {"q.txt": "定义？\n基线？", "answer.md": "已增加说明。\n理由见附录。",
                              "old.tex": "旧定义。", "new.tex": "正文。\n新定义。"}.items():
            (self.root / name).write_text(content, encoding="utf-8")
        self.change = dict(original="old.tex", revision="new.tex", before="旧定义。", after="新定义。")
        self.reply = dict(id="Q1", answer="已增加说明。", status="revised", changes=[self.change])
        self.plan = dict(round="1", comments="q.txt", response="answer.md",
                         questions=[dict(id="Q1", quote="定义？"), dict(id="Q2", quote="基线？")],
                         replies=[self.reply, dict(id="Q2", answer="理由见附录。", status="clarified")])

    def cli(self, expected, *flags):
        (self.root / "plan.json").write_text(json.dumps(self.plan), encoding="utf-8")
        script = Path(__file__).resolve().with_name("check_rebuttal.py")
        result = subprocess.run([sys.executable, "-I", "-B", script, "plan.json", *flags], cwd=self.root,
                                capture_output=True, encoding="utf-8", timeout=15)
        self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
        self.assertEqual(json.loads(result.stdout)["exit_code"], expected)
        return json.loads(result.stdout)

    def test_complete_then_stale(self):
        data = self.cli(0, "--record", "check.json")
        self.assertEqual(data["checks"]["Q1"]["changes"][0]["revision_line"], 2)
        self.cli(0, "--verify", "check.json")
        (self.root / "new.tex").write_text("正文。\n新定义。其他内容。", encoding="utf-8")
        self.cli(1, "--verify", "check.json")

    def test_reused_excerpts_need_review(self):
        self.plan["replies"][1]["answer"] = self.reply["answer"]
        self.plan["questions"][1]["quote"] = self.plan["questions"][0]["quote"]
        self.assertEqual(len(self.cli(1)["issues"]), 2)

    def test_missing_and_unregistered(self):
        self.reply["id"] = "Q3"
        self.assertEqual(len(self.cli(1)["issues"]), 2)
        self.reply["id"] = "Q2"
        self.cli(2)

    def test_missing_or_ambiguous_quotes(self):
        self.reply["answer"] = "不存在"
        self.cli(1)
        self.reply["answer"] = "。"
        self.cli(1)

    def test_pending_and_unsupported_change(self):
        self.reply["changes"] = []
        self.cli(1)
        self.reply["status"] = "planned"
        self.cli(1, "--record", "check.json")
        self.assertFalse((self.root / "check.json").exists())
        self.reply["status"] = "declined"
        self.cli(0)

    def test_old_or_missing_changes(self):
        for revised in ("旧定义。", "旧定义。新定义。", "其他。", "新定义。新定义。"):
            (self.root / "new.tex").write_text(revised, encoding="utf-8")
            self.cli(1)


if __name__ == "__main__":
    unittest.main()
