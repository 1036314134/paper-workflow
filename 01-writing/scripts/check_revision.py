"""Flag differences in two local drafts. No rewriting or semantic certification."""
from __future__ import annotations

from collections import Counter, defaultdict
import argparse
import json
from pathlib import Path
import re
import sys
import unicodedata

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "07-literature" / "scripts"))
from tex_scan import blank, read, scan

# Mask common identifiers and layout dimensions. Preserve formula and table data.
META = re.compile(r"\\(?:label|ref|eqref|autoref|pageref|cref|Cref|url|"
                  r"bibliography|bibliographystyle|addbibresource|"
                  r"includegraphics|vspace|hspace|setlength)\*?(?:\s*\[[^\]]*\])?\s*\{[^{}]*\}"
                  r"|\\href\s*\{[^{}]*\}|\b\d+(?:\.\d+)?(?:pt|em|ex|mm|cm|in)\b")
ANCHOR = re.compile(r"\\(label|ref|eqref|autoref|pageref|cref|Cref)\s*\{([^{}]+)\}")
BLOCK = re.compile(r"\\((?:sub)*section|chapter|caption)\b|"
                   r"\\begin\s*\{(abstract|figure|table|algorithm|equation|theorem|proof|appendix)\*?\}")
MATH_SPACE = r"(?:[ \t]|\\[,;:! ]|\\(?:thinspace|medspace|thickspace)\b)*"
NUMBER = re.compile(
    rf"(?:(?P<relation>\\(?:leq?|geq?|pm|approx)(?![a-zA-Z])|[<>]=?|[≤≥±≈]){MATH_SPACE})?"
    rf"(?:(?P<sign>[+-]){MATH_SPACE})?"
    r"(?P<value>(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?|\.\d+)"
    r"(?P<exponent>[eE][+-]?\d+)?(?P<percent>\s*\\?%)?")
RELATIONS = {r"\le": "≤", r"\leq": "≤", "<=": "≤", r"\ge": "≥", r"\geq": "≥",
             ">=": "≥", r"\pm": "±", r"\approx": "≈"}


def numbers(text):
    text = unicodedata.normalize("NFKC", text).replace("−", "-")
    result = []
    for i, line in enumerate(text.splitlines(), 1):
        for m in NUMBER.finditer(line):
            rel = m["relation"] or ""
            value = m["value"].replace(",", "")
            if value.startswith("."):
                value = "0" + value
            token = (RELATIONS.get(rel, rel) + (m["sign"] or "") + value +
                     (m["exponent"] or "").lower() + ("%" if m["percent"] else ""))
            result.append(dict(value=token, line=i))
    return result


def extract(path, protected):
    if path.suffix.lower() == ".tex":
        body, citations, gaps = scan(path)
        anchors = [dict(value=m[1] + ":" + m[2], line=body.count("\n", 0, m.start()) + 1)
                   for m in ANCHOR.finditer(body)]
        blocks = [dict(value=m[1] or m[2], line=body.count("\n", 0, m.start()) + 1)
                  for m in BLOCK.finditer(body)]
        body = META.sub(blank, body)
    elif path.suffix.lower() in (".txt", ".md"):
        body, citations, anchors, blocks = read(path), [], [], []
        gaps = [dict(file=str(path), reason="citation_syntax_not_parsed")] if re.search(
            r"\\[a-zA-Z]*cite|\[@", body, re.I) else []
    else:
        raise ValueError("Expected UTF-8 .tex, .md or .txt")
    terms = {term: [i for i, text in enumerate(body.splitlines(), 1)
                    for _ in range(text.count(term))] for term in protected}
    return dict(file=str(path), numbers=numbers(body), terms=terms, citations=citations,
                anchors=anchors, blocks=blocks, unchecked=gaps)


def deltas(before, after):
    left = Counter(item["value"] for item in before)
    right = Counter(item["value"] for item in after)
    changes = []
    for token in sorted(left.keys() | right.keys()):
        if left[token] != right[token]:
            changes.append(dict(value=token,
                                before=[i["line"] for i in before if i["value"] == token],
                                after=[i["line"] for i in after if i["value"] == token]))
    if not changes:
        for i, (a, b) in enumerate(zip(before, after)):
            if a["value"] != b["value"]:
                changes.append(dict(reason="order_changed", index=i + 1, before=a, after=b))
    return changes


def citation_changes(before, after):
    def grouped(rows):
        positions = defaultdict(list)
        for i, r in enumerate(rows, 1):
            positions[r["key"]].append({k: r[k] for k in
                                        ("line", "paragraph", "sentence", "nocite")} | {"order": i})
        return positions

    def signature(positions):
        return [(r["paragraph"], r["sentence"], r["order"], r["nocite"]) for r in positions]

    left, right = grouped(before), grouped(after)
    return [dict(key=k, before=left[k], after=right[k]) for k in sorted(left.keys() | right.keys())
            if signature(left[k]) != signature(right[k])]


def audit(args):
    pairs = [(k, k) for k in args.protect]
    for mapping in args.pair:
        key, sep, value = mapping.partition("=")
        if not sep or not key.strip() or not value.strip():
            raise ValueError("Use --pair 'source term=translated term'")
        pairs.append((key, value))
    if any(not k.strip() for k in args.protect):
        raise ValueError("Protected terms must be nonempty")
    left = extract(args.before, [k for k, _ in pairs])
    right = extract(args.after, [v for _, v in pairs])
    term_changes = []
    for src, dest in pairs:
        a, b = left["terms"][src], right["terms"][dest]
        if len(a) != len(b) or not a:
            term_changes.append(dict(source=src, target=dest, before=a, after=b))
    differences = dict(numbers=deltas(left["numbers"], right["numbers"]),
                       protected_terms=term_changes,
                       citations=citation_changes(left["citations"], right["citations"]),
                       labels_and_refs=deltas(left["anchors"], right["anchors"]))
    if args.bilingual:
        differences["translation_blocks"] = deltas(left["blocks"], right["blocks"])
    code = (2 if left["unchecked"] or right["unchecked"] else
            1 if any(differences.values()) else 0)
    return dict(mode="bilingual" if args.bilingual else "revision",
                before=left, after=right, differences=differences,
                semantic_fidelity="not_assessed", exit_code=code)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("before", type=Path, help="Earlier or source draft")
    parser.add_argument("after", type=Path, help="Revised or translated draft")
    parser.add_argument("--protect", action="append", default=[], help="Case-sensitive literal")
    parser.add_argument("--pair", action="append", default=[], help="Source=translation, repeatable")
    parser.add_argument("--bilingual", action="store_true", help="Also compare common TeX block sequences")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    try:
        report = audit(args)
    except (OSError, ValueError) as exc:
        report = dict(error=str(exc), exit_code=2)
    if not args.json and "differences" in report:
        for side in ("before", "after"):
            row = report[side]
            report[side] = dict(file=row["file"], unchecked=row["unchecked"],
                                counts={k: len(row[k]) for k in ("numbers", "citations", "anchors")})
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return report["exit_code"]


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
