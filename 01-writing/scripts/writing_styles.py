"""Preview, merge and select local writing preferences distilled by the assistant."""
import argparse
import json
import os
from pathlib import Path
import re
import sys
import unicodedata

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from library_paths import home, local

SECTIONS = set(("* title abstract keywords introduction related-work problem method synthesis system "
                "algorithm theory experiments discussion demo conclusion impact-statement references appendix caption").split())
SCOPES = {"language": {"en", "zh", "*"}, "kind": None, "section": SECTIONS}
KEY = ("style", *SCOPES, "focus")
FIELDS = {*KEY, "rule"}


def library():
    path = local("writing-styles.json")
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise ValueError("写作要求必须是普通文件")
    return path


def validate_kind(value):
    if value == "*":
        return
    if (value.casefold() == "unknown" or value != value.strip()
            or not re.fullmatch(r"[^\W_][\w -]{0,47}", value)):
        raise ValueError("kind 应为 * 或一个自定义风格名（不能用 unknown）。"
                         "请以文字或数字开头，最多 48 字，可含空格、下划线和短横线")


def validate(row, incoming=False):
    allowed = FIELDS | {"replaces"} if incoming else FIELDS
    if isinstance(row, dict) and "kind" not in row:
        raise ValueError("请确认写作要求的适用范围。全局用 kind=*，特定风格请填写名称")
    if not isinstance(row, dict) or not FIELDS <= row.keys() <= allowed:
        raise ValueError("字段应为 style、language、kind、section、focus、rule，更新时可附 replaces")
    for field, value in row.items():
        limit = 240 if field in ("rule", "replaces") else 48
        if (not isinstance(value, str) or not 0 < len(value) <= limit
                or value != value.strip() or not value.isprintable()):
            raise ValueError(f"{field} 应为不超过 {limit} 字的单行文本，不留首尾空格")
        if field == "kind":
            validate_kind(value)
        elif field in SCOPES and value not in SCOPES[field]:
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


def merge(current, validated, accepted_kind=None):
    if accepted_kind is not None:
        known = {r["kind"] for r in current.values()} | {g["kind"] for g in guides()}
        if accepted_kind == "*" or accepted_kind not in known:
            raise ValueError("从认可稿学习时请指定稿件已选的已有个人风格")
        if any(row["kind"] != accepted_kind for _, row in validated):
            raise ValueError("认可稿的整批写法只能合并到所选风格，请另行确认其他范围")
    result = current.copy()
    changes = []
    for key, row in validated:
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


def update(path, incoming, apply, accepted_kind=None):
    if not isinstance(incoming, list) or not incoming:
        raise ValueError("请从标准输入提供非空 JSON 数组")
    validated = [(validate(row, incoming=True), row) for row in incoming]
    if not apply:
        return merge(load(path), validated, accepted_kind)[1]
    # Reserve a single staging file before reading the latest library.
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    staging = path.with_suffix(".json.tmp")
    try:
        fd = os.open(staging, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        raise ValueError("有写入正在进行或存在未完成的临时文件，请核实后重试") from None
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            result, changes = merge(load(path), validated, accepted_kind)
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
        raise ValueError("没有这个命名偏好，请核对 --style")
    if args.kind != "*" and not any(r["kind"] == args.kind for r in rows):
        print("没有这个论文风格，请核对 --kind。仅返回匹配的全局要求", file=sys.stderr)
    selected = {}
    for row in rows:
        if row["style"] not in ("default", args.style):
            continue
        if any(row[field] not in ("*", getattr(args, field)) for field in SCOPES):
            continue
        rank = (row["style"] != "default", row["kind"] != "*",
                row["section"] != "*", row["language"] != "*")
        focus = row["focus"]
        if focus not in selected or rank > selected[focus][0]:
            selected[focus] = (rank, row)
    result = [r for _, r in selected.values()]
    if args.style != "default" and not any(r["style"] == args.style for r in result):
        print("命名偏好没有适用于此范围的写作要求，仅返回匹配的默认项", file=sys.stderr)
    return result


def guides():
    """Index user-created styles. Shared writing guides belong to the skill."""
    folder = local("01-writing/styles")
    for candidate in sorted(folder.glob("*/MODULE.md")):
        kind = candidate.parent.name
        validate_kind(kind)
        path = local(f"01-writing/styles/{kind}/MODULE.md")
        if kind == "*" or not path.is_file():
            raise ValueError("Invalid local writing guide")
        title = next((line[2:].strip() for line in path.read_text(encoding="utf-8-sig").splitlines()
                      if line.startswith("# ")), path.stem)
        yield dict(style="default", language="*", kind=kind, section="*",
                   focus="规范文档 " + path.stem, rule=title, guide=path.relative_to(home()).as_posix())


def catalog(rows):
    styles = {}
    for row in rows:
        kind = row["kind"]
        if kind != "*":
            entry = styles.setdefault(kind, {"kind": kind, "title": kind})
            if "guide" in row:
                entry.update(title=row["rule"], guide=row["guide"])
    return list(styles.values())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("catalog", help="列出已有论文风格及规范入口")
    commands.add_parser("list", help="列出本地写作要求")
    choose = commands.add_parser("resolve", help="选择个人补充要求，guide 相对于个人库，通用规范见写作模块")
    choose.add_argument("--style", default="default", type=lambda s: unicodedata.normalize("NFC", s),
                        help="需要额外选用的命名偏好")
    choose.add_argument("--kind", action="append", help="一个自定义论文风格名，省略时只查全局要求")
    for field, options in SCOPES.items():
        if options is not None:
            choose.add_argument("--" + field, required=True, choices=sorted(options))
    edit = commands.add_parser("merge", allow_abbrev=False, help="从标准输入预览合并，显式指定 --apply 时保存")
    edit.add_argument("--apply", action="store_true")
    edit.add_argument("--accepted-kind", action="append", help="从认可稿学习时，将整批更新限定到已选的一个已有风格")
    args = parser.parse_args()
    if args.command == "resolve":
        if args.kind and len(args.kind) > 1:
            parser.error("一次只能指定一个 --kind")
        args.kind = unicodedata.normalize("NFC", args.kind[0]) if args.kind else "*"
        validate_kind(args.kind)
    path = library()
    if args.command == "merge":
        kind = None
        if args.accepted_kind:
            if len(args.accepted_kind) != 1:
                parser.error("一次只能指定一个 --accepted-kind")
            kind = unicodedata.normalize("NFC", args.accepted_kind[0])
            validate_kind(kind)
        incoming = parse_rules(sys.stdin.buffer.read().decode("utf-8-sig"))
        output = update(path, incoming, args.apply, kind)
    else:
        rows = [*guides(), *load(path).values()]
        if args.command == "catalog":
            output = catalog(rows)
        else:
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
