"""Inspect explicit TeX/BibTeX files locally. No fetches, writes or TeX execution."""
from __future__ import annotations

import argparse
from collections import defaultdict
import json
from pathlib import Path
import re
import sys
import unicodedata

from tex_scan import read, scan

START = re.compile(r"(?<![\w.])@([a-zA-Z]+)\s*([{(])")
FIELD = re.compile(r"([\w.-]+)\s*=\s*")
DOI_PREFIX = re.compile(r"^(?:doi\s*:\s*|https?://(?:dx\.)?doi\.org/)", re.I)


def bib_parts(text, pos, closing):
    """Split at top-level commas, preserving quoted fields and nested braces."""
    start, depth, quote, escape = pos, 0, False, False
    parts = []
    while pos < len(text):
        c = text[pos]
        if escape:
            escape = False
        elif c == "\\":
            escape = True
        elif c == '"' and depth == 0:
            quote = not quote
        elif c == "{":
            depth += 1
        elif c == "}" and depth:
            depth -= 1
        elif not depth and not quote and c in (",", closing):
            parts.append(text[start:pos].strip())
            if c == closing:
                return parts, pos + 1
            start = pos + 1
        pos += 1
    raise ValueError("Unterminated BibTeX entry")


def bib_entries(path):
    text = re.sub(r"(?m)^[ \t]*%[^\n]*", "", read(path))
    cursor = 0
    while cursor < len(text):
        match = START.search(text, cursor)
        skipped = text[cursor:match.start() if match else None]
        if re.search(r"(?m)^\s*@", skipped):
            raise ValueError(f"{path}: unrecognized BibTeX entry")
        if not match:
            break
        line = text.count("\n", 0, match.start()) + 1
        try:
            parts, cursor = bib_parts(text, match.end(), "}" if match[2] == "{" else ")")
        except ValueError as exc:
            raise ValueError(f"{path}:{line}: {exc}") from exc
        if match[1].lower() in ("comment", "string", "preamble"):
            continue
        key = parts[0]
        if not key or re.search(r"[\s={}]", key) or len(parts) == 1:
            raise ValueError(f"{path}:{line}: invalid BibTeX key or fields")
        fields = {}
        for part in parts[1:]:
            if not part:
                continue
            m = FIELD.match(part)
            if not m or not part[m.end():].strip() or m[1].lower() in fields:
                raise ValueError(f"{path}:{line}: invalid or repeated BibTeX field")
            fields[m[1].lower()] = part[m.end():].strip().strip('{}"').strip()
        yield dict(key=key, file=str(path), line=line), fields


def normalize(value):
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def compare(entries):
    groups = defaultdict(list)
    for where, data in entries:
        groups["key", where["key"]].append(where)
        doi = DOI_PREFIX.sub("", data.get("doi", "")).casefold()
        title = re.sub(r"[\W_]+", "", normalize(data.get("title", "")))
        if doi:
            groups["doi", doi].append(where)
        if title and "#" not in data.get("title", ""):
            groups["title", title].append(where)
    return [dict(by=kind, value=value, entries=rows) for (kind, value), rows in groups.items()
            if len(rows) > 1]


def evidence_checks(evidence, sources, contexts):
    if not evidence and not sources:
        return []
    if not evidence:
        raise ValueError("--source requires --evidence")
    texts = {}
    for value in sources:
        key, sep, path = value.partition("=")
        if not key or not sep or not path or key in texts:
            raise ValueError("Use one --source KEY=local.txt per reference")
        texts[key] = " ".join(read(path).split())
    rows = json.loads(read(evidence))
    if not isinstance(rows, list) or not rows:
        raise ValueError("Expected a nonempty evidence array")
    checks = []
    for idx, row in enumerate(rows, 1):
        if not isinstance(row, dict) or any(not isinstance(row.get(k), str) or
                                          not row[k].strip() for k in ("key", "claim", "excerpt")):
            raise ValueError(f"Evidence row {idx} needs key, claim and excerpt")
        key = row["key"].strip()
        claim, excerpt = (" ".join(row[k].split()) for k in ("claim", "excerpt"))
        hits = [loc for loc, context in contexts.get(key, []) if claim in context]
        count = texts[key].count(excerpt) if key in texts else None
        checks.append(dict(row=idx, key=key, claim_locations=hits, excerpt_matches=count,
                           semantic_support="not_assessed"))
    return checks


def audit(args):
    if args.evidence and not args.tex:
        raise ValueError("An evidence check also requires a manuscript")
    paths = [p.resolve() for p in args.tex + args.bib]
    if len(set(paths)) != len(paths):
        raise ValueError("Supply each file only once")
    entries = []
    for path in args.bib:
        rows = list(bib_entries(path))
        if not rows:
            raise ValueError(f"No bibliography entries: {path}")
        entries.extend(rows)
    refs = {loc["key"] for loc, _ in entries}
    uses, gaps, contexts = [], [], defaultdict(list)
    for path in args.tex:
        body, rows, partial = scan(path, set(paths[:len(args.tex)]))
        lines = body.splitlines()
        for row in rows:
            if not row["nocite"]:
                i = row["line"] - 1
                context = " ".join(" ".join(lines[max(0, i-1):i+2]).split())
                contexts[row["key"]].append((dict(file=str(path), line=i+1), context))
        uses.extend(rows)
        gaps.extend(partial)
    by_key = {row["key"] for row in uses}
    missing = [row for row in uses if row["key"] not in refs and row["key"] != "*"]
    unused = [] if not args.tex or "*" in by_key or gaps else sorted(refs - by_key)
    duplicates = compare(entries)
    doi_review = [loc for loc, row in entries if "doi" in row and not re.fullmatch(
        r"10\.\d{4,9}/\S+", DOI_PREFIX.sub("", row["doi"]))]
    evidence = evidence_checks(args.evidence, args.source, contexts)
    needs_review = (missing or duplicates or doi_review or any(
        len(r["claim_locations"]) != 1 or r["excerpt_matches"] != 1 for r in evidence))
    if any(r["excerpt_matches"] is None for r in evidence):
        gaps.append(dict(reason="source_not_supplied"))
    return dict(mode="citations" if args.tex else "bibliography_only",
                files=[str(p) for p in args.tex], entry_count=len(entries), citations=uses,
                missing=missing, unused_candidates=unused, duplicates=duplicates,
                doi_syntax_review=doi_review, evidence=evidence, unchecked=gaps,
                external_existence="not_checked", semantic_support="not_assessed",
                exit_code=2 if gaps else 1 if needs_review else 0)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("tex", type=Path, nargs="*", help="Omit for bibliography deduplication only")
    parser.add_argument("--bib", type=Path, nargs="+", action="extend", required=True)
    parser.add_argument("--source", action="append", default=[], metavar="KEY=TEXT_FILE")
    parser.add_argument("--evidence", type=Path)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    try:
        report = audit(args)
    except (OSError, ValueError) as exc:
        report = dict(error=str(exc), exit_code=2)
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        for key, value in report.items():
            if key == "citations":
                print(f"citation occurrences: {len(value)}")
            elif value != []:
                print(key, json.dumps(value, ensure_ascii=False))
    return report["exit_code"]


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
