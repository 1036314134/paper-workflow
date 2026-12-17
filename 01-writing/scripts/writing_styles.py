"""Preview, merge and select local writing preferences distilled by the assistant."""
import argparse
import json
import os
from pathlib import Path
import re
import sys
import unicodedata

WRITING = Path(__file__).resolve().parents[1]
KINDS = {"*"} | {p.stem for p in (WRITING / "methods").glob("*.md") if p.stem != "index"}
SECTIONS = set(("* title abstract keywords introduction related-work problem method synthesis system "
                "algorithm theory experiments discussion demo conclusion references caption").split())
SCOPES = {"language": {"en", "zh", "*"}, "kind": KINDS, "section": SECTIONS}
KEY = ("style", *SCOPES, "focus")
FIELDS = {*KEY, "rule"}


def library():
    home = Path(os.getenv("PAPER_WORKFLOW_HOME") or Path.home() / ".paper-workflow").expanduser()
    if not home.is_absolute():
        raise ValueError("PAPER_WORKFLOW_HOME 必须是包外私人目录的绝对路径")
    home = home.resolve()
    for parent in (home, *home.parents):
        if parent == WRITING.parent or (parent / "SKILL.md").is_file() or (parent / ".git").exists():
            raise ValueError("请在技能和 Git 仓库之外选择私人目录")
    path = home / "writing-styles.json"
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise ValueError("写作要求必须是普通文件")
    return path


def validate(row, incoming=False):
    allowed = FIELDS | {"replaces"} if incoming else FIELDS
    if not isinstance(row, dict) or not FIELDS <= row.keys() <= allowed:
        raise ValueError("字段应为 style、language、kind、section、focus、rule，更新时可附 replaces")
    for field, value in row.items():
        limit = 240 if field in ("rule", "replaces") else 48
        if (not isinstance(value, str) or not 0 < len(value) <= limit
                or value != value.strip() or not value.isprintable()):
            raise ValueError(f"{field} 应为不超过 {limit} 字的单行文本，不留首尾空格")
        # Keep retired scopes readable without applying them to a broader genre.
        if field == "kind" and not incoming and re.fullmatch(r"[a-z][a-z0-9-]*", value):
            continue
        if field in SCOPES and value not in SCOPES[field]:
            raise ValueError(f"{field} 可用值为 {', '.join(sorted(SCOPES[field]))}")
        if re.search(r"://|[\\@]|(?:^|\s)(?:[A-Za-z]:|~|\.\.?)?/|(?:doi:\s*)?10\.\d{4,9}/", value, re.I):
            raise ValueError("请移除路径、链接、邮箱或 DOI，只保留抽象写法")
    return tuple(row[k] for k in KEY)


def parse_rules(text):
    def unique_fields(pairs):
        if len(pairs) != len(dict(pairs)):
            raise ValueError("同一条写作要求中不能重复指定字段")
        return {k: unicodedata.normalize("NFC", v) if isinstance(v, str) else v for k, v in pairs}

    return json.loads(text, object_pairs_hook=unique_fields)


def load(path):
    if not path.exists():
        return {}
    rows = parse_rules(path.read_text(encoding="utf-8-sig"))
    if not isinstance(rows, list):
        raise ValueError("写作要求应为 JSON 数组")
    result = {}
    for row in rows:
        key = validate(row)
        if key in result:
            raise ValueError("现有写作要求存在重复项，请先核对")
        result[key] = row
    return result


def merge(current, incoming):
    result = current.copy()
    changes = []
    for row in incoming:
        key = validate(row, incoming=True)
        updated = {k: row[k] for k in (*KEY, "rule")}
        old = result.get(key)
        if old == updated:
            continue
        if old != current.get(key):
            raise ValueError("同一批次对同一写作要求有不同改法，请先合并")
        if row.get("replaces") != (old and old["rule"]):
            raise ValueError("同名要求冲突或原文已变，请先核对，确认替换时用 replaces 指明当前规则")
        result[key] = updated
        changes.append({"before": old and old["rule"], "after": updated})
    return result, changes


def update(path, incoming, apply):
    if not isinstance(incoming, list) or not incoming:
        raise ValueError("请从标准输入提供非空 JSON 数组")
    if not apply:
        return merge(load(path), incoming)[1]
    # Reserve a single staging file before reading the latest library.
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    staging = path.with_suffix(".json.tmp")
    try:
        fd = os.open(staging, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        raise ValueError("有写入正在进行或存在未完成的临时文件，请核实后重试") from None
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            result, changes = merge(load(path), incoming)
            if changes:
                json.dump(list(result.values()), stream, ensure_ascii=False, indent=2)
                stream.write("\n")
        if changes:
            os.replace(staging, path)
        else:
            staging.unlink()
        return changes
    except (OSError, ValueError, KeyboardInterrupt):
        staging.unlink(missing_ok=True)
        raise


def resolve(rows, args):
    if args.style != "default" and not any(r["style"] == args.style for r in rows):
        raise ValueError("没有这个写作风格，请核对名称")
    selected = {}
    for row in rows:
        if row["style"] not in ("default", args.style):
            continue
        if any(row[field] not in ("*", getattr(args, field)) for field in SCOPES):
            continue
        exact = tuple(row[field] != "*" for field in ("section", "kind", "language"))
        rank = (row["style"] != "default", sum(exact), exact)
        focus = row["focus"]
        if focus not in selected or rank > selected[focus][0]:
            selected[focus] = (rank, row)
    result = [r for _, r in selected.values()]
    if args.style != "default" and not any(r["style"] == args.style for r in result):
        print("指定风格没有适用于此范围的写作要求，仅返回匹配的默认项", file=sys.stderr)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list", help="列出本地写作要求")
    choose = commands.add_parser("resolve", help="选择本次写作要求")
    choose.add_argument("--style", default="default", type=lambda s: unicodedata.normalize("NFC", s))
    for field, options in SCOPES.items():
        choose.add_argument("--" + field, required=field != "kind", choices=sorted(options),
                            default="*" if field == "kind" else None)
    edit = commands.add_parser("merge", allow_abbrev=False, help="从标准输入预览合并，显式指定 --apply 时保存")
    edit.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    path = library()
    if args.command == "merge":
        incoming = parse_rules(sys.stdin.buffer.read().decode("utf-8-sig"))
        output = update(path, incoming, args.apply)
    else:
        rows = list(load(path).values())
        if any(row["kind"] not in KINDS for row in rows):
            print("库中有当前未启用的写作范围。已保留原规则，用 list 核对后再决定是否调整。", file=sys.stderr)
        output = resolve(rows, args) if args.command == "resolve" else rows
    print(json.dumps(output, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    try:
        main()
    except (OSError, ValueError) as exc:
        print(f"写作要求处理失败，{exc}", file=sys.stderr)
        sys.exit(2)
