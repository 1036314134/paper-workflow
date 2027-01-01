"""Run with python -B 01-writing/scripts/test_writing_styles.py."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().with_name("writing_styles.py")
RULE = dict(style="default", language="en", kind="empirical", section="introduction",
            focus="开篇", rule="先交代评测目标。")


class WritingStyleTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.home = self.root / "local"
        self.library = self.home / "writing-styles.json"

    def run_cli(self, *args, rows=None, code=0, home=None):
        result = subprocess.run(
            [sys.executable, "-B", str(SCRIPT), *args], cwd=self.root,
            env=dict(os.environ, PAPER_WORKFLOW_HOME=str(home or self.home), PYTHONUTF8="1"),
            input="" if rows is None else json.dumps(rows, ensure_ascii=False),
            capture_output=True, encoding="utf-8")
        self.assertEqual(result.returncode, code, (result.stdout, result.stderr))
        self.stderr = result.stderr
        return result.stdout

    def resolve(self, language="en", kind="empirical", section="introduction", style=None, code=0):
        args = ["resolve", "--language", language, "--kind", kind, "--section", section]
        if style:
            args.extend(["--style", style])
        output = self.run_cli(*args, code=code)
        if code == 0:
            return json.loads(output)

    def test_empty_library_and_preview_are_read_only(self):
        self.assertEqual(json.loads(self.run_cli("list")), [])
        self.assertEqual(self.resolve(), [])
        self.assertIn("--kind", self.stderr)
        self.assertEqual(self.resolve(kind="*"), [])
        self.assertEqual(self.stderr, "")
        self.run_cli("merge", rows=[RULE])
        self.assertFalse(self.home.exists())

    def test_saving_requires_the_complete_flag(self):
        self.run_cli("merge", "--a", rows=[RULE], code=2)
        self.assertFalse(self.home.exists())

    def test_old_reference_copies_do_not_shadow_shared_guides(self):
        refs = self.home / "01-writing/references"
        refs.mkdir(parents=True)
        for name in ("general-writing", "contribution-narrative", "chinese-writing", "english-writing"):
            (refs / f"{name}.md").write_text("# Legacy copy", encoding="utf-8")
        self.assertEqual(json.loads(self.run_cli("list")), [])
        self.assertEqual(self.resolve(kind="*", language="zh"), [])
        self.assertEqual(self.resolve(kind="*"), [])
        row = dict(RULE, kind="*")
        self.run_cli("merge", "--apply", rows=[row])
        self.assertEqual(self.resolve(kind="*"), [row])
        self.assertEqual(self.resolve(kind="*", language="zh"), [])

    def test_saving_twice_preserves_manual_preferences(self):
        self.home.mkdir()
        manual = self.home / "writing.md"
        manual.write_text("每段围绕一个问题。", encoding="utf-8")
        before = manual.read_bytes()
        for _ in range(2):
            self.run_cli("merge", "--apply", rows=[RULE])
        self.assertTrue(self.library.is_file())
        self.assertEqual(json.loads(self.run_cli("list")), [RULE])
        self.assertEqual(manual.read_bytes(), before)

    def test_scope_isolation(self):
        self.run_cli("merge", "--apply", rows=[RULE])
        self.assertEqual(self.resolve(), [RULE])
        self.assertEqual(self.resolve(language="zh"), [])
        self.assertEqual(self.resolve(kind="method"), [])
        self.assertEqual(self.resolve(section="abstract"), [])
        self.resolve(style="不存在", code=2)

    def test_accepted_revision_refines_one_section_of_an_existing_guide(self):
        guide = self.home / "01-writing/styles/empirical/MODULE.md"
        guide.parent.mkdir(parents=True)
        guide.write_text("# 实证研究\n", encoding="utf-8")
        args = ("merge", "--accepted-kind", "empirical")
        row = dict(RULE, language="zh")
        preview = self.run_cli(*args, rows=[row])
        self.assertFalse(self.library.exists())
        self.assertEqual(self.run_cli(*args, "--apply", rows=[row]), preview)
        revision = dict(row, rule="先说明要比较的能力，再交代比较条件。")
        self.run_cli(*args, "--apply", rows=[dict(revision, replaces=row["rule"])])
        self.assertEqual(self.resolve(language="zh")[1:], [revision])
        self.assertEqual(self.resolve(language="zh", section="method"), self.resolve())
        self.assertEqual(self.resolve(language="zh", kind="*"), [])
        self.assertEqual(json.loads(self.run_cli(*args, "--apply", rows=[revision])), [])

    def test_accepted_revision_rejects_mixed_or_unknown_kinds(self):
        self.run_cli("merge", "--apply", rows=[RULE, dict(RULE, kind="other")])
        before = self.library.read_bytes()
        row = dict(RULE, focus="过渡", rule="用具体观察引出研究问题。")
        args = ("merge", "--accepted-kind", "empirical")
        for other in ("*", "other", "new"):
            batch = [row, dict(row, kind=other)]
            self.run_cli(*args, rows=batch, code=2)
            self.run_cli(*args, "--apply", rows=batch, code=2)
        for unknown in ("*", "new"):
            self.run_cli("merge", "--accepted-kind", unknown, "--apply",
                         rows=[dict(row, kind=unknown)], code=2)
        self.run_cli(*args, "--accepted-kind", "other", "--apply", rows=[row], code=2)
        self.assertEqual(self.library.read_bytes(), before)
        self.run_cli(*args, "--apply", rows=[row])
        self.assertEqual(self.resolve(), [RULE, row])

    def test_impact_and_appendix_keep_their_own_scopes(self):
        impact = dict(RULE, section="impact-statement", focus="用途", rule="交代预期用途。")
        appendix = dict(RULE, kind="*", section="appendix", focus="证明", rule="标明证明对应的命题。")
        self.run_cli("merge", "--apply", rows=[impact, appendix])
        self.assertEqual(self.resolve(section="impact-statement"), [impact])
        self.assertEqual(self.resolve(section="impact-statement", kind="*"), [])
        self.assertEqual(self.resolve(section="appendix"), [appendix])
        self.assertEqual(self.resolve(section="appendix", kind="*"), [appendix])
        self.assertEqual(self.resolve(section="conclusion"), [])

    def test_general_writing_needs_no_genre(self):
        general = dict(RULE, kind="*", rule="用一句话提出研究问题。")
        survey = dict(RULE, kind="review", rule="指出文献之间的分歧。")
        synthesis = dict(survey, section="synthesis", rule="按主题对照证据。")
        self.run_cli("merge", "--apply", rows=[RULE, general, survey, synthesis])
        out = self.run_cli("resolve", "--language", "en", "--section", "introduction")
        self.assertEqual(json.loads(out), [general])
        self.assertEqual(self.resolve(kind="review"), [survey])
        self.assertEqual(self.resolve(kind="review", section="synthesis"), [synthesis])
        self.assertEqual(self.resolve(kind="method"), [general])

    def test_retired_genre_is_preserved_but_never_generalized(self):
        self.home.mkdir()
        old = dict(RULE, kind="retired-topic")
        self.library.write_text(json.dumps([old]), encoding="utf-8")
        self.assertEqual(self.resolve(), [])
        self.assertEqual(self.resolve(kind="*"), [])
        self.assertEqual(self.resolve(kind="retired-topic"), [old])
        self.run_cli("merge", "--apply", rows=[RULE])
        self.assertEqual(json.loads(self.run_cli("list")), [old, RULE])
        self.assertEqual(self.resolve(), [RULE])

    def test_custom_kind_is_created_by_first_rule_and_isolated(self):
        shared = dict(RULE, kind="*", section="*", focus="共同要求")
        local = dict(RULE, kind="中文 风格-2")
        other = dict(RULE, kind="Field_A")
        rows = [shared, local, other]
        self.run_cli("merge", rows=rows)
        self.assertFalse(self.home.exists())
        self.run_cli("merge", "--apply", rows=rows)
        self.assertCountEqual(self.resolve(kind=local["kind"]), [shared, local])
        self.assertEqual(self.stderr, "")
        self.assertCountEqual(self.resolve(kind=other["kind"]), [shared, other])
        self.assertEqual(self.resolve(kind=local["kind"], section="method"), [shared])
        self.assertEqual(self.resolve(kind="field_a"), [shared])
        self.assertIn("--kind", self.stderr)
        self.assertEqual(self.resolve(kind="*"), [shared])
        self.assertEqual(json.loads(self.run_cli("list")), rows)

    def test_kind_must_be_given_for_writes_and_selects_one_style(self):
        missing = RULE.copy()
        del missing["kind"]
        invalid = [missing] + [dict(RULE, kind=value) for value in (
            "", None, "Unknown", "a,b", "甲、乙", "甲，乙", "a/b", "a\\b", "x" * 49,
            "https://example.invalid", "../foo", "name@server")]
        for row in invalid:
            with self.subTest(row=row):
                self.run_cli("merge", "--apply", rows=[RULE, row], code=2)
                self.assertFalse(self.home.exists())
        self.resolve(kind="a,b", code=2)
        self.run_cli("resolve", "--language", "en", "--section", "title",
                     "--kind", "A", "--kind", "B", code=2)

    def test_named_then_kind_then_section_then_language(self):
        general = dict(RULE, kind="*")
        local = dict(RULE, kind="个人风格", language="*", section="*")
        language = dict(local, language="en")
        section = dict(local, section="introduction")
        named = dict(general, style="可选", language="*", section="*")
        self.run_cli("merge", "--apply", rows=[local, general])
        self.assertEqual(self.resolve(kind=local["kind"]), [local])
        self.run_cli("merge", "--apply", rows=[language, section, named])
        self.assertEqual(self.resolve(kind=local["kind"]), [section])
        self.assertEqual(self.resolve(kind=local["kind"], section="title"), [language])
        self.assertEqual(self.resolve(kind=local["kind"], style="可选"), [named])
        self.assertEqual(self.resolve(kind="*"), [general])

    def test_named_style_overrides_only_the_same_focus(self):
        broad = dict(RULE, language="*", kind="*", section="*", rule="说明研究背景。")
        other = dict(broad, focus="结尾", rule="说明适用范围。")
        named = dict(RULE, style="实例引入", rule="用具体例子引出评测目标。")
        self.run_cli("merge", "--apply", rows=[named, RULE, broad, other])
        self.assertCountEqual(self.resolve(), [RULE, other])
        self.assertCountEqual(self.resolve(style="实例引入"), [named, other])
        self.assertCountEqual(self.resolve(language="zh"), [broad, other])
        self.assertEqual(self.resolve(section="*", style="实例引入"), [broad, other])
        self.assertEqual(self.resolve(kind="*"), [broad, other])

    def test_conflict_rejects_entire_batch_until_exact_replacement(self):
        self.run_cli("merge", "--apply", rows=[RULE])
        before = self.library.read_bytes()
        extra = dict(RULE, focus="过渡", rule="由任务引出比较条件。")
        update = dict(RULE, rule="先说明比较对象。")
        for conflict in (update, dict(update, replaces="已过时的要求。")):
            self.run_cli("merge", "--apply", rows=[extra, conflict], code=2)
            self.assertEqual(self.library.read_bytes(), before)
        change = dict(update, replaces=RULE["rule"])
        self.run_cli("merge", rows=[extra, change])
        self.assertEqual(self.library.read_bytes(), before)
        self.run_cli("merge", "--apply", rows=[extra, change])
        self.assertCountEqual(json.loads(self.run_cli("list")), [extra, update])
        self.assertNotIn("replaces", self.library.read_text(encoding="utf-8"))

    def test_collision_in_one_batch_or_with_another_writer(self):
        self.run_cli("merge", "--apply", rows=[RULE, dict(RULE, rule="其他写法。")], code=2)
        self.assertFalse(self.library.exists())
        staging = self.home / "writing-styles.json.tmp"
        staging.write_bytes(b"busy")
        self.run_cli("merge", "--apply", rows=[RULE], code=2)
        self.assertFalse(self.library.exists())
        self.assertEqual(staging.read_bytes(), b"busy")

    def test_rejects_invalid_input(self):
        for rows in ([], RULE, [dict(RULE, source="示例")], [dict(RULE, language="unknown")],
                     [dict(RULE, kind="unknown")], [dict(RULE, section="unknown")],
                     [dict(RULE, rule="https://example.invalid/paper")], [dict(RULE, rule="x" * 241)],
                     [dict(RULE, rule="a\nb")], [dict(RULE, replaces="旧文")]):
            with self.subTest(rows=rows):
                self.run_cli("merge", "--apply", rows=rows, code=2)
                self.assertFalse(self.library.exists())

    def test_rejects_relative_and_in_package_homes(self):
        self.run_cli("merge", "--apply", rows=[RULE], home="relative", code=2)
        self.assertFalse((self.root / "relative").exists())
        self.run_cli("list", home=SCRIPT.parent, code=2)
        (self.root / ".git").mkdir()
        self.run_cli("merge", "--apply", rows=[RULE], code=2)
        self.assertFalse(self.home.exists())

    def test_malformed_library_is_not_overwritten(self):
        self.home.mkdir()
        self.library.write_bytes(b"[{")
        self.run_cli("list", code=2)
        self.run_cli("merge", "--apply", rows=[RULE], code=2)
        self.assertEqual(self.library.read_bytes(), b"[{")


if __name__ == "__main__":
    unittest.main()
