#!/usr/bin/env python3
"""Manage bilingual terminology and review manuscript text without rewriting it.

See ../references/terminology-banlist.md for levels, coverage and examples.
"""
from __future__ import annotations

import argparse
import bisect
import json
import os
import re
import sys
import tempfile
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

START_MARKER = "<!-- BANLIST_TABLE_START -->"
END_MARKER = "<!-- BANLIST_TABLE_END -->"
SKILL_DIR = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(SKILL_DIR))
from library_paths import DEFAULT, local

LOCAL_HOME = Path(os.environ.get("PAPER_WORKFLOW_HOME") or DEFAULT).expanduser()
DEFAULT_MD = LOCAL_HOME / "terminology.md"
COLUMNS = ["id", "category", "ban_en", "ban_zh", "reason", "prefer_en", "prefer_zh",
           "level", "exceptions"]
HEADERS = ["ID", "分类", "检索词（英文）", "检索词（中文）", "适用场景",
           "英文建议", "中文建议", "级别", "豁免短语"]
LEVELS = ("strict", "review", "style")
SUPPORTED = {".tex", ".md", ".txt", ".rst", ".docx", ".pptx", ".eps"}


def split_terms(raw: str) -> list[str]:
    """Split literal alternatives. Keep slashes inside a term, e.g. paths."""
    raw = re.sub(r"（[^）]*）|\([^)]*\)", "", raw)
    return [s.strip() for s in re.split(r"[、，,;；]+", raw) if s.strip() not in ("", "-")]


def _validate_rows(rows):
    ids = set()
    for row in rows:
        if any(marker in value for marker in (START_MARKER, END_MARKER) for value in row.values()):
            raise ValueError("Reserved table markers cannot be used in a term")
        code = row["id"]
        if not re.fullmatch(r"T\d+", code) or code in ids:
            raise ValueError(f"Invalid or duplicate terminology ID: {code}")
        ids.add(code)
        if row["level"] not in LEVELS:
            raise ValueError(f"{code}: invalid level {row['level']}")
        if not (split_terms(row["ban_en"]) or split_terms(row["ban_zh"])):
            raise ValueError(f"{code}: provide --en or --zh")
        if not row["reason"].strip() or row["reason"].strip() == "-":
            raise ValueError(f"{code}: provide --reason")


def load_banlist(md_path: Path = DEFAULT_MD, *, create=False) -> tuple[str, list[dict[str, str]], str]:
    if md_path == DEFAULT_MD:
        md_path = local("terminology.md")
    if (create or md_path == DEFAULT_MD) and not md_path.exists():
        # Reading the default table never initializes a user directory.
        return "# Terminology\n\n", [], "\n"
    text = md_path.read_text(encoding="utf-8-sig")
    if text.count(START_MARKER) != 1 or text.count(END_MARKER) != 1:
        raise ValueError(f"Expected one terminology table in {md_path}")
    before, rest = text.split(START_MARKER, 1)
    table, after = rest.split(END_MARKER, 1)
    rows = []
    for n, line in enumerate(table.strip().splitlines(), 1):
        if not line.strip():
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if not line.strip().startswith("|") or len(cells) not in (7, 8, 9):
            raise ValueError(f"Malformed terminology table at row {n}")
        if cells[0] == "ID" or set(cells[0]) <= {":", "-", " "}:
            continue
        row = dict(zip(COLUMNS, cells))
        # Support tables created before levels and exceptions were introduced.
        row.setdefault("level", "review")
        row.setdefault("exceptions", "-")
        rows.append(row)
    _validate_rows(rows)
    return before, rows, after


def save_banlist(before: str, rows: list[dict[str, str]], after: str, md_path: Path = DEFAULT_MD) -> None:
    _validate_rows(rows)
    if md_path == DEFAULT_MD:
        md_path = local("terminology.md")
    elif md_path.is_symlink() or md_path.resolve().is_relative_to(SKILL_DIR):
        raise ValueError("Use the local library or a custom file outside the installed skill")
    md_path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    lines = [START_MARKER, "| " + " | ".join(HEADERS) + " |",
             "| " + " | ".join([":---"] * len(HEADERS)) + " |"]
    for row in rows:
        cells = [row[c].replace("|", "｜").replace("\n", " ").replace("\r", " ").strip() or "-"
                 for c in COLUMNS]
        lines.append("| " + " | ".join(cells) + " |")
    lines.append(END_MARKER)
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=md_path.parent,
                                     delete=False, newline="\n") as out:
        temp = Path(out.name)
        out.write(before + "\n".join(lines) + after)
    try:
        temp.replace(md_path)
    finally:
        temp.unlink(missing_ok=True)


def next_id(rows):
    return f"T{1 + max((int(r['id'][1:]) for r in rows), default=0):03d}"


# Retain visible labels and captions, removing the common machine-readable fields.
TEX_BLOCK = re.compile(r"\\begin\{(verbatim\*?|lstlisting|minted|comment|thebibliography)\}.*?\\end\{\1\}", re.S)
TEX_ARGS = re.compile(
    r"\\(?:[a-zA-Z]*cite[a-zA-Z]*|bibitem|label|[cCvVaA]?[rR]ef|eqref|autoref|pageref|"
    r"url|path|href|includegraphics|input|include|bibliography|bibliographystyle|"
    r"lstinline|texttt|verb|nolinkurl)\*?\s*(?:\[[^\]]*\]\s*)*\{(?:[^{}]|\{[^{}]*\})*\}"
)
CODE = re.compile(r"(\x60+)[^\n]*?\1")
PATHS = re.compile(
    r"(?:https?://|[A-Za-z]:[\\/]|\.{1,2}[\\/]|(?<!\w)/)[^\s{}<>]+"
    r"|(?<!\w)(?:[\w.-]+[\\/])+[\w.-]+\.[a-zA-Z0-9]+"
    r"|(?<!\w)[\w.-]+\.(?:py|tex|bib|json|csv|yaml|yml|md|eps|png|pdf|pptx|docx)\b"
)


def _hide(match):
    return " " + "\n" * match.group().count("\n")


def _prose(text: str, suffix: str) -> list[tuple[str, str]]:
    if suffix == ".tex":
        text = TEX_BLOCK.sub(_hide, text)
        text = re.sub(r"\\(?:verb\*?|lstinline)([^\w\s])([^\n]*?)\1", _hide, text)
        text = re.sub(r"(?<!\\)%[^\n]*", "", text)
        text = TEX_ARGS.sub(_hide, text)
    elif suffix == ".md":
        text = re.sub(r"<!--.*?-->", _hide, text, flags=re.S)
        text = re.sub(r"(?m)^[ \t]{0,3}(\x60{3,}|~{3,})[^\n]*\n(?s:.*?)(?:^[ \t]*\1[ \t]*$|\Z)", _hide, text)
        text = re.sub(r"(?<=\])\([^)\n]*\)|\[[^\[\]\n]*?@[\w:.-]+[^\]\n]*\]", " ", text)
        text = CODE.sub(" ", text)
    result = []
    for i, line in enumerate(text.splitlines(), 1):
        line = PATHS.sub(" ", line).strip()
        if line:
            result.append((f"L{i}", line))
    return result


def extract_segments_from_file(path: Path) -> list[tuple[str, str]]:
    suffix = path.suffix.lower()
    if suffix in {".md", ".tex", ".txt", ".rst"}:
        return _prose(path.read_text(encoding="utf-8-sig"), suffix)
    segs = []
    if suffix == ".docx":
        w = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
        m = "{http://schemas.openxmlformats.org/officeDocument/2006/math}"
        with zipfile.ZipFile(path) as zf:
            root = ET.fromstring(zf.read("word/document.xml"))
        for idx, para in enumerate(root.iter(w + "p"), 1):
            txt = "".join(el.text or "" for el in para.iter() if el.tag in (w + "t", m + "t"))
            if txt.strip():
                segs.append((f"P{idx}", txt))
    elif suffix == ".pptx":
        a = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
        with zipfile.ZipFile(path) as zf:
            slides = sorted(n for n in zf.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml", n))
            for sname in slides:
                root = ET.fromstring(zf.read(sname))
                for idx, para in enumerate(root.iter(a + "p"), 1):
                    txt = "".join(x.text or "" for x in para.iter(a + "t"))
                    if txt.strip():
                        segs.append((f"{Path(sname).stem}:P{idx}", txt))
    elif suffix == ".eps":
        # Parse simple visible PostScript string commands statically, never run them.
        for i, line in enumerate(path.read_bytes().splitlines(), 1):
            if line.lstrip().startswith(b"%"):
                continue
            for match in re.finditer(rb"\(((?:[^()\\]|\\.)*)\)\s*(?:[a-zA-Z]*show|S)\b", line):
                s = re.sub(rb"\\([0-7]{1,3})", lambda x: bytes([int(x[1], 8) % 256]), match[1])
                segs.append((f"L{i}", s.decode("utf-8", errors="replace")))
    else:
        raise ValueError("Unsupported format. Check an editable source or inspect manually.")
    return [(loc, clean) for loc, s in segs if (clean := PATHS.sub(" ", s).strip())]


def _paragraphs(segments):
    """Join soft wraps and retain offsets for locating each individual match."""
    starts, labels, chunks = [], [], []
    previous = None
    length = 0
    for label, text in segments:
        number = int(label[1:]) if label.startswith("L") else None
        if chunks and (previous is None or number != previous + 1):
            yield "".join(chunks), starts, labels
            starts, labels, chunks, length = [], [], [], 0
        if chunks and not ("\u3400" <= chunks[-1][-1] <= "\u9fff" and "\u3400" <= text[0] <= "\u9fff"):
            chunks.append(" ")
            length += 1
        starts.append(length)
        labels.append(label)
        chunks.append(text)
        length += len(text)
        previous = number
    if chunks:
        yield "".join(chunks), starts, labels


def _literal(term: str) -> str:
    # Python's Unicode word boundaries also treat adjacent Han text as word characters.
    left = r"(?<![A-Za-z0-9_])" if re.match(r"[A-Za-z0-9_]", term) else ""
    right = r"(?![A-Za-z0-9_])" if re.search(r"[A-Za-z0-9_]$", term) else ""
    phrase = r"[\s~‐‑-]+".join(re.escape(x) for x in term.split())
    number = r"\s*(?:[0-9]+(?:[.-]\d+)*|[一二三四五六七八九十百]+)\s*"
    return left + phrase.replace(re.escape("{n}"), number) + right


def _patterns(rows, lang):
    result = []
    for row in rows:
        terms = [(s, lang_id) for lang_id in ("en", "zh") if lang in ("both", lang_id)
                 for s in split_terms(row["ban_" + lang_id])]
        if not terms:
            continue
        # Consume the longest phrase first so nested names count only once.
        terms.sort(key=lambda pair: len(pair[0]), reverse=True)
        pat = re.compile("|".join("(" + _literal(s) + ")" for s, _ in terms), re.I)
        exc = split_terms(row["exceptions"])
        exemptions = re.compile("|".join(map(_literal, exc)), re.I) if exc else None
        result.append((row, terms, pat, exemptions))
    return result


def _find(path, segments, rules):
    results = {}
    for text, starts, labels in _paragraphs(segments):
        for row, terms, pattern, exceptions in rules:
            skipped = [m.span() for m in exceptions.finditer(text)] if exceptions else []
            for match in pattern.finditer(text):
                if any(s <= match.start() and match.end() <= e for s, e in skipped):
                    continue
                term, lang_id = terms[match.lastindex - 1]
                key = (row["id"], term, lang_id)
                loc = labels[bisect.bisect_right(starts, match.start()) - 1]
                item = results.setdefault(key, {
                    "file": str(path), "id": row["id"], "level": row["level"], "term": term,
                    "lang": lang_id, "count": 0, "locations": [], "reason": row["reason"],
                    "prefer": row["prefer_" + lang_id],
                    "sample": text[max(0, match.start() - 50):match.end() + 65],
                })
                item["count"] += 1
                if loc not in item["locations"]:
                    item["locations"].append(loc)
    return list(results.values())


def scan_file(path: Path, rows: list[dict[str, str]], lang: str = "both") -> list[dict[str, object]]:
    """Return just the matches. Use scan_targets to audit input coverage."""
    return _find(path, extract_segments_from_file(path), _patterns(rows, lang))


def scan_targets(targets, rows, lang="both", *, rule_file=None):
    coverage, findings, seen = [], [], set()
    rule_file = rule_file.resolve() if rule_file else None
    rules = _patterns(rows, lang)

    def record(path, status, note, size=0):
        coverage.append({"file": str(path), "status": status, "note": note, "segments": size})

    def check(path):
        if path.absolute() in seen:
            return
        seen.add(path.absolute())
        if not path.is_file():
            record(path, "error", "Missing or unreadable file")
            return
        if path.suffix.lower() not in SUPPORTED:
            record(path, "unverified", "Unsupported format. Inspect editable source or verify manually.")
            return
        try:
            segments = extract_segments_from_file(path)
        except (OSError, ValueError, KeyError, RuntimeError, zipfile.BadZipFile, ET.ParseError) as err:
            record(path, "error", str(err))
            return
        suffix = path.suffix.lower()
        if suffix == ".eps":
            record(path, "partial", "EPS plaintext only. Check editable source and rendered labels manually.", len(segments))
        elif not segments:
            record(path, "unverified", "No prose extracted. Inspect source or verify manually.")
        else:
            note = "Native text only. Inspect image labels separately." if suffix in {".pptx", ".docx"} else "Prose"
            record(path, "scanned", note, len(segments))
        findings.extend(_find(path, segments, rules))

    for path in targets:
        if not path.is_dir():
            check(path)
            continue
        found = False
        for root, dirs, names in os.walk(path, onerror=lambda e: record(e.filename, "error", str(e))):
            dirs[:] = sorted(d for d in dirs if d not in {".git", ".paper-workflow", "working", "__pycache__"})
            for name in sorted(names):
                item = Path(root, name)
                if item.suffix.lower() in SUPPORTED and not name.startswith("~$"):
                    if rule_file and item.resolve() == rule_file:
                        continue
                    check(item)
                    found = True
        if not found:
            record(path, "unverified", "Directory has no supported documents")
    counts = {level: sum(item["count"] for item in findings if item["level"] == level) for level in LEVELS}
    counts["scanned"] = sum(item["status"] == "scanned" for item in coverage)
    counts["incomplete"] = len(coverage) - counts["scanned"]
    exit_code = 2 if not counts["scanned"] or counts["incomplete"] else int(counts["strict"] > 0)
    return {"exit_code": exit_code, "active_rules": len(rules), "counts": counts,
            "coverage": coverage, "findings": findings}


def _show_report(report):
    if not report["active_rules"]:
        print("No active terminology rules. Checked text extraction only.")
    for entry in report["coverage"]:
        if entry["status"] != "scanned" or entry["note"] != "Prose":
            print(f"[{entry['status'].upper()}] {entry['file']} | {entry['note']}")
    for item in report["findings"]:
        print(f"[{item['level'].upper()}] {item['file']} | {item['id']} '{item['term']}' "
              f"(count={item['count']} @ {','.join(item['locations'])})\n"
              f"  {item['sample']}\n  {item['reason']} | {item['prefer']}")
    print("Summary: " + ", ".join(f"{k}={v}" for k, v in report["counts"].items()))
    if report["exit_code"] == 2:
        print("Incomplete coverage. Resolve the reported files before claiming clearance.")


def _parser():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--file", type=Path, default=DEFAULT_MD, help="Custom terminology table")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("list", help="Search entries")
    p.add_argument("--category", default="")
    p.add_argument("--query", default="")
    p.add_argument("--level", choices=LEVELS)
    p.add_argument("--json", action="store_true")
    for action in ("add", "update"):
        p = sub.add_parser(action)
        if action == "update":
            p.add_argument("--id", required=True)
        else:
            p.add_argument("--upsert", action="store_true")
        p.add_argument("--category")
        p.add_argument("--en", dest="ban_en")
        p.add_argument("--zh", dest="ban_zh")
        p.add_argument("--reason", required=action == "add")
        p.add_argument("--prefer-en")
        p.add_argument("--prefer-zh")
        p.add_argument("--level", choices=LEVELS, help="New rules default to review")
        p.add_argument("--exceptions", help="Literal exempt phrases, separated by commas")
    p = sub.add_parser("remove")
    p.add_argument("--id", required=True)
    p = sub.add_parser("scan", help="Scan file(s) or directory trees")
    p.add_argument("targets", nargs="+", type=Path)
    p.add_argument("--lang", choices=["both", "en", "zh"], default="both")
    p.add_argument("--json", action="store_true", help="Report coverage, findings, counts and exit code")
    return parser


def _execute(args):
    args.file = args.file.expanduser()
    before, rows, after = load_banlist(args.file, create=args.cmd == "add")
    if args.cmd == "list":
        selected = [r for r in rows if (not args.level or args.level == r["level"])
                    and args.category.casefold() in r["category"].casefold()
                    and any(args.query.casefold() in v.casefold() for v in r.values())]
        if args.json:
            print(json.dumps(selected, ensure_ascii=False, indent=2))
        else:
            for row in selected:
                print(f"{row['id']} [{row['level']}] [{row['category']}] {row['ban_en']} | {row['ban_zh']} "
                      f"=> {row['prefer_en']} | {row['prefer_zh']} (exceptions: {row['exceptions']})")
            print(f"Total matched: {len(selected)} / {len(rows)}")
        return 0
    if args.cmd == "scan":
        report = scan_targets(args.targets, rows, args.lang, rule_file=args.file)
        if args.json:
            print(json.dumps(report, ensure_ascii=False, indent=2))
        else:
            _show_report(report)
        return report["exit_code"]

    if args.cmd == "add":
        keys = {k: getattr(args, k).strip().casefold() for k in ("ban_en", "ban_zh")
                if getattr(args, k) and getattr(args, k).strip() not in ("", "-")}
        if not keys:
            raise ValueError("Provide at least one of --en or --zh")
        existing = [r for r in rows if any(r[k].casefold() == v for k, v in keys.items())]
        if len(existing) > 1:
            raise ValueError("Ambiguous match. Choose an explicit ID with update.")
        if existing and not args.upsert:
            print(f"Already exists ({existing[0]['id']}). Use --upsert or update.", file=sys.stderr)
            return 1
        if existing:
            target = existing[0]
        else:
            target = dict.fromkeys(COLUMNS, "-")
            target.update(id=next_id(rows), category="自定义新增", level="review")
            rows.append(target)
    else:
        target = next((r for r in rows if r["id"] == args.id.upper()), None)
        if target is None:
            print(f"Unknown ID {args.id}", file=sys.stderr)
            return 1
    if args.cmd == "remove":
        rows.remove(target)
    else:
        for key in COLUMNS[1:]:
            value = getattr(args, key)
            if value is not None:
                target[key] = value.strip() or "-"
    save_banlist(before, rows, after, args.file)
    print(f"{args.cmd}: {target['id']}")
    return 0


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    args = _parser().parse_args()
    try:
        return _execute(args)
    except (OSError, ValueError) as err:
        if getattr(args, "json", False):
            print(json.dumps({"exit_code": 2, "error": str(err)}, ensure_ascii=False))
        else:
            print(f"Error: {err}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
