#!/usr/bin/env python3
"""Check a compiled manuscript using Poppler pdftotext -bbox-layout.

Page numbers are 1-based PDF pages. Coordinates are PDF points from the top.
Text-box yMax is a proxy for alignment, not a typographic baseline. Confirm
the last line's meaning, skipped blocks and visual whitespace on rendered pages.
"""

from __future__ import annotations

import argparse
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET


def find_poppler_pdftotext() -> str:
    """Find a pdftotext binary that supports `-bbox-layout`."""
    candidates: list[str] = []
    for folder in os.get_exec_path():
        if folder and os.path.isabs(folder):
            exe = shutil.which("pdftotext", path=folder)
            if exe:
                candidates.append(exe)

    seen: set[str] = set()
    # Prefer non-mingw64 binaries first because Git for Windows ships Xpdf 4.00 without -bbox-layout
    ordered = sorted(candidates, key=lambda p: ("mingw" in p.lower() or "git" in p.lower()))
    for exe in ordered:
        norm = os.path.normcase(os.path.abspath(exe))
        if norm in seen or not os.path.isfile(exe):
            continue
        seen.add(norm)
        try:
            proc = subprocess.run([exe, "-h"], capture_output=True, text=True, errors="ignore", timeout=10)
        except (OSError, subprocess.TimeoutExpired):
            continue
        help_txt = (proc.stdout or "") + "\n" + (proc.stderr or "")
        if "-bbox-layout" in help_txt:
            return exe
    raise RuntimeError(
        "Cannot run pdftotext with -bbox-layout. Install Poppler or TeX Live, "
        "add its bin directory to PATH and check 'pdftotext -h' for -bbox-layout."
    )


def strip_ns(xml_text: str) -> ET.Element:
    # Strip XML 1.0 illegal control characters emitted by math/symbol fonts in PDF streams
    xml_clean = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", xml_text)
    xml_clean = xml_clean.replace(' xmlns="http://www.w3.org/1999/xhtml"', "")
    idx = xml_clean.find("<html")
    if idx != -1:
        xml_clean = xml_clean[idx:]
    return ET.fromstring(xml_clean)


def line_text(line_el: ET.Element) -> str:
    return " ".join((w.text or "").strip() for w in line_el.findall("word") if (w.text or "").strip())


def infer_columns(blocks: list[ET.Element], page_width: float) -> tuple[str, tuple[float, float], tuple[float, float] | None]:
    """Infer whether page prose is two-column or single-column and return column x-bounds."""
    mid = page_width / 2.0
    left_blocks = []
    right_blocks = []
    wide_blocks = []
    for b in blocks:
        xmin, xmax = float(b.attrib["xMin"]), float(b.attrib["xMax"])
        w = xmax - xmin
        lines = b.findall("line")
        if len(lines) < 3 or w < page_width * 0.28:
            continue
        if xmax <= mid + 12.0:
            left_blocks.append((xmin, xmax))
        elif xmin >= mid - 12.0:
            right_blocks.append((xmin, xmax))
        elif w >= page_width * 0.62:
            wide_blocks.append((xmin, xmax))

    if left_blocks and right_blocks:
        l_min = min(x0 for x0, _ in left_blocks)
        l_max = max(x1 for _, x1 in left_blocks)
        r_min = min(x0 for x0, _ in right_blocks)
        r_max = max(x1 for _, x1 in right_blocks)
        return "two-column", (l_min, l_max), (r_min, r_max)

    if wide_blocks:
        w_min = min(x0 for x0, _ in wide_blocks)
        w_max = max(x1 for _, x1 in wide_blocks)
        return "single-column", (w_min, w_max), None

    return "unknown", (0.0, 0.0), None


def merge_visual_lines(raw_lines: list[ET.Element]) -> list[dict]:
    """Merge superscript/subscript micro-lines that share the same visual baseline row."""
    items = []
    for ln in raw_lines:
        txt = line_text(ln)
        if not txt:
            continue
        ymin, ymax = float(ln.attrib["yMin"]), float(ln.attrib["yMax"])
        xmin, xmax = float(ln.attrib["xMin"]), float(ln.attrib["xMax"])
        words = [w.text or "" for w in ln.findall("word") if (w.text or "").strip()]
        items.append({"xMin": xmin, "xMax": xmax, "yMin": ymin, "yMax": ymax, "words": words, "text": txt})
    if not items:
        return []
    merged = [items[0]]
    for cur in items[1:]:
        prev = merged[-1]
        # Superscript/subscript fragments overlap vertically or sit within 4.5pt of the main line
        if cur["yMin"] < prev["yMax"] - 1.5 or abs(((cur["yMin"] + cur["yMax"]) / 2) - ((prev["yMin"] + prev["yMax"]) / 2)) < 4.5:
            prev["xMin"] = min(prev["xMin"], cur["xMin"])
            prev["xMax"] = max(prev["xMax"], cur["xMax"])
            prev["yMin"] = min(prev["yMin"], cur["yMin"])
            prev["yMax"] = max(prev["yMax"], cur["yMax"])
            prev["words"].extend(cur["words"])
            prev["text"] = f"{prev['text']} {cur['text']}".strip()
        else:
            merged.append(cur)
    return merged


def is_prose_paragraph(vlines: list[dict], target_col_width: float) -> bool:
    """Identify justified multi-line prose paragraphs (excluding figures, tables, centered headers, math)."""
    if len(vlines) < 2 or target_col_width <= 0:
        return False

    widths = [ln["xMax"] - ln["xMin"] for ln in vlines]
    heights = [ln["yMax"] - ln["yMin"] for ln in vlines]
    non_last_widths = widths[:-1]
    max_non_last = max(non_last_widths)

    # Must span close to a full column/text width on at least 60% of non-final lines
    if max_non_last < target_col_width * 0.84:
        return False
    full_like = sum(1 for w in non_last_widths if w >= max_non_last * 0.88)
    if full_like < math.ceil(len(non_last_widths) * 0.6):
        return False

    # Skip giant title blocks or tall multi-row equation arrays
    if sum(heights) / len(heights) > 16.5:
        return False

    first_txt = vlines[0]["text"]
    if first_txt.startswith("[") and "]" in first_txt[:6]:
        return False
    # Skip displayed equation blocks dominated by `=` and single-letter tokens
    all_words = [w for ln in vlines for w in ln["words"]]
    alpha3_words = sum(1 for w in all_words if sum(ch.isalpha() for ch in w) >= 3)
    if all_words and (alpha3_words / len(all_words)) < 0.35:
        return False

    return True


def paragraph_tails(vlines: list[dict], width: float, page: int, min_ratio: float,
                    min_last_line_words: int = 0) -> list[dict]:
    """Measure the last line against the effective column, not the longest line in its block."""
    if not is_prose_paragraph(vlines, width):
        return []
    x_left = min(line["xMin"] for line in vlines)
    starts = [0] + [
        i for i, line in enumerate(vlines[1:], 1)
        if line["xMin"] - x_left > 6.5 and not line["text"].startswith("(")
    ]
    result = []
    for start, stop in zip(starts, starts[1:] + [len(vlines)]):
        if stop - start < 2:
            continue
        last = vlines[stop - 1]
        ratio = (last["xMax"] - last["xMin"]) / width
        # Poppler often groups an entire CJK line into one token. Mixed lines
        # stay subject to the width test but not the English token heuristic.
        english = None
        if not re.search(r"[\u3400-\u9fff\uf900-\ufaff]", last["text"]):
            english = sum(bool(re.search(r"[A-Za-z]", word)) for word in last["words"])
        by_words = english is not None and 0 < english < min_last_line_words
        result.append({
            "page": page, "yMin": round(last["yMin"], 1), "ratio": round(ratio, 4),
            "reference_width_pt": round(width, 2), "word_count": len(last["words"]),
            "last_line_text": last["text"][:90], "para_opening": vlines[start]["text"][:70],
            "english_word_count": english, "short_by_words": by_words,
            "short_by_width": ratio < min_ratio, "short": ratio < min_ratio or by_words,
        })
    return result


def page_geometry(blocks, page_width, columns, column_width, text_width):
    inferred, left, right = infer_columns(blocks, page_width)
    mode = {1: "single-column", 2: "two-column"}.get(columns, inferred)
    if mode == "two-column":
        lw = column_width or (left[1] - left[0] if right else 0.0)
        rw = column_width or (right[1] - right[0] if right else 0.0)
        full = text_width or (right[1] - left[0] if right else 0.0)
        return mode, {"left": lw, "right": rw, "wide": full}
    w = text_width or column_width or (left[1] - left[0] if inferred == "single-column" else 0.0)
    return mode, {"single": w}


def inspect_page(page_el, index, min_ratio, columns, column_width, text_width, end_column, end_y,
                 min_last_line_words=0):
    pw, ph = float(page_el.attrib["width"]), float(page_el.attrib["height"])
    blocks = page_el.findall(".//block")
    mode, widths = page_geometry(blocks, pw, columns, column_width, text_width)
    double = mode == "two-column"
    last_side = end_column or ("right" if double else "single")
    bottom = None
    by_side = {}
    tails, dashes = [], []
    n_skipped = n_text_blocks = 0
    for block in blocks:
        x0, x1 = float(block.attrib["xMin"]), float(block.attrib["xMax"])
        side = "single"
        if double:
            if x1 <= pw / 2 + 12:
                side = "left"
            elif x0 >= pw / 2 - 12:
                side = "right"
            else:
                side = "wide"
            if last_side == "left" and side == "right":
                continue
        lines = []
        for ln in block.findall("line"):
            txt = line_text(ln)
            if not txt:
                continue
            y_min, y_max = float(ln.attrib["yMin"]), float(ln.attrib["yMax"])
            if y_min > ph - 50 and re.fullmatch(r"[-–—\s]*\d+[-–—\s]*", txt):
                continue
            # Stop before later references on the same page. In two-column reading
            # order the preceding left column may legitimately run lower.
            if end_y is not None and side in (last_side, "wide") and y_max > end_y + 0.5:
                continue
            lines.append(ln)
            rec = {"yMax": round(y_max, 3), "text": txt[:90]}
            if bottom is None or rec["yMax"] > bottom["yMax"]:
                bottom = rec
            if side not in by_side or rec["yMax"] > by_side[side]["yMax"]:
                by_side[side] = rec
            cleaned = re.sub(r"^(Abstract|Index Terms)\s*\u2014", "", txt).strip()
            if cleaned != "\u2014" and "\u2014" in cleaned:
                dashes.append({"page": index, "yMin": round(y_min, 1), "text": txt[:100]})
        if not lines:
            continue
        n_text_blocks += 1
        measured = paragraph_tails(merge_visual_lines(lines), widths[side], index, min_ratio,
                                   min_last_line_words)
        n_skipped += int(not measured)
        tails.extend(measured)
    summary = {
        "page": index, "layout": mode, "page_height": round(ph, 3), "bottom": bottom,
        "widths_pt": widths, "text_blocks": n_text_blocks, "unmeasured_blocks": n_skipped,
        "measured_paragraphs": len(tails), "end_column": last_side,
        "end_line": by_side.get(last_side),
    }
    if double:
        summary.update(left_bottom=by_side.get("left"), right_bottom=by_side.get("right"))
        if "left" in by_side and "right" in by_side:
            summary["column_bottom_delta_pt"] = round(abs(by_side["left"]["yMax"] - by_side["right"]["yMax"]), 3)
        if "wide" in by_side:
            summary["wide_bottom"] = by_side["wide"]
    return summary, tails, dashes


def audit_pages(pages, expected_pages, min_ratio, *, scope="total", max_pages=None,
                body_end_page=None, body_end_column=None, body_end_y=None, columns=None,
                column_width=None, text_width=None, target_bottom_y=None,
                bottom_tolerance=2.5, max_column_delta=None,
                min_last_line_words=0, fail_em_dash=False):
    total = len(pages)
    if total == 0:
        raise ValueError("No PDF pages returned by pdftotext -bbox-layout.")
    if scope == "body" and (body_end_page is None or not 1 <= body_end_page <= total):
        raise ValueError(f"--scope body needs --body-end-page between 1 and {total}, verified on this PDF.")
    if scope == "total" and any(v is not None for v in (body_end_page, body_end_column, body_end_y)):
        raise ValueError("Body boundary options require --scope body.")
    end_page = body_end_page if scope == "body" else total
    failures, unknown = [], []
    check_tails = bool(min_ratio or min_last_line_words)
    check_layout = check_tails or target_bottom_y is not None or max_column_delta is not None
    page_ok = None
    if expected_pages is not None:
        page_ok = end_page == expected_pages
    elif max_pages is not None:
        page_ok = end_page <= max_pages
    elif not check_layout and not fail_em_dash:
        unknown.append("No page limit or optional layout criteria specified.")
    if target_bottom_y is not None and max_column_delta is None:
        max_column_delta = 2.5
    if page_ok is False:
        failures.append(f"{scope} page count {end_page} violates the specified page quota.")
    summaries, tails, dashes = [], [], []
    for i, page in enumerate(pages[:end_page], 1):
        last = i == end_page
        info, measured, hits = inspect_page(
            page, i, min_ratio, columns, column_width, text_width,
            body_end_column if last else None, body_end_y if last else None,
            min_last_line_words,
        )
        summaries.append(info)
        tails.extend(measured)
        dashes.extend(hits)
        if not check_layout and not fail_em_dash:
            continue
        if info["bottom"] is None:
            unknown.append(f"Page {i}: no usable text. Check the rendering and PDF text layer.")
        elif check_layout and info["layout"] == "unknown":
            unknown.append(f"Page {i}: cannot infer columns. Specify --columns and the template width.")
        elif check_tails and not measured:
            unknown.append(f"Page {i}: no measurable prose. Inspect figures, formulas or references manually.")
    short = [t for t in tails if t["short"]]
    if short:
        failures.append(f"{len(short)} candidate short paragraph ending(s).")
    if fail_em_dash and dashes:
        failures.append(f"{len(dashes)} em dash candidate(s).")

    final = summaries[-1]
    double = final["layout"] == "two-column"
    if body_end_column and final["layout"] != "unknown" and double == (body_end_column == "single"):
        raise ValueError("--body-end-column conflicts with the detected layout. Verify --columns.")
    if body_end_y is not None and body_end_y > final["page_height"]:
        raise ValueError("--body-end-y lies outside the final page.")
    if target_bottom_y is not None and target_bottom_y > final["page_height"]:
        raise ValueError("--target-bottom-y lies outside the final page.")
    if double and target_bottom_y is not None and final["end_column"] == "left":
        failures.append("Body ends in the left column instead of the right column.")
    final_line = final["end_line"]
    if final_line is None:
        if body_end_y is not None or target_bottom_y is not None or body_end_column:
            unknown.append("No text in the final column. Verify the end page and column.")
    elif body_end_y is not None and abs(final_line["yMax"] - body_end_y) > 0.5:
        unknown.append("No text line within 0.5 pt of --body-end-y. Verify the observed yMax on the new PDF.")
    if max_column_delta is not None and not double and target_bottom_y is None:
        unknown.append("Column alignment needs a two-column final page.")
    if double and max_column_delta is not None:
        delta = final.get("column_bottom_delta_pt")
        if delta is None:
            unknown.append("Both column bottoms are required to measure alignment.")
        elif delta > max_column_delta:
            failures.append(f"Final column bottoms differ by {delta:g} pt (limit {max_column_delta:g} pt).")
        if final.get("wide_bottom") and (not final_line or final["wide_bottom"]["yMax"] > final_line["yMax"]):
            unknown.append("A spanning block follows the final column. Inspect the rendering.")
    if target_bottom_y is not None:
        checks = {"left": final.get("left_bottom"), "right": final.get("right_bottom")} if double else {"single": final_line}
        gaps = {}
        for side, observed in checks.items():
            if observed:
                gap = round(target_bottom_y - observed["yMax"], 3)
                gaps[side] = gap
                if abs(gap) > bottom_tolerance:
                    failures.append(f"Final {side} bottom gap {gap:g} pt exceeds tolerance +/-{bottom_tolerance:g} pt.")
        final["bottom_gaps_pt"] = gaps
    return {
        "status": "fail" if failures else "unknown" if unknown else "pass",
        "failures": failures, "unknown_checks": unknown,
        "scope": scope, "total_pages": total, "checked_pages": end_page,
        "expected_pages": expected_pages, "max_pages": max_pages, "page_quota_ok": page_ok,
        "target_bottom_y": target_bottom_y, "bottom_tolerance": bottom_tolerance,
        "max_column_delta": max_column_delta, "body_end_y": body_end_y,
        "min_last_line_words": min_last_line_words, "fail_em_dash": fail_em_dash,
        "min_last_line_ratio": min_ratio, "measured_paragraphs": len(tails), "paragraphs": tails,
        "short_last_line_count": len(short), "short_last_lines": short,
        "em_dash_count": len(dashes), "em_dash_hits": dashes, "pages": summaries,
        "manual_review": "Verify the semantic endpoint, unmeasured blocks and whitespace on rendered pages.",
    }


def analyze_pdf(pdf_path: Path, expected_pages: int | None, min_ratio: float, **options) -> dict:
    exe = find_poppler_pdftotext()
    proc = subprocess.run([exe, "-bbox-layout", str(pdf_path.resolve()), "-"],
                          capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode:
        raise RuntimeError(f"pdftotext failed ({proc.returncode}): {proc.stderr.strip()[:500]}")
    root = strip_ns(proc.stdout)
    report = audit_pages(root.findall(".//doc/page"), expected_pages, min_ratio, **options)
    return {"pdf": str(pdf_path), "pdftotext_binary": exe, **report}


def print_report(report):
    print(f"PDF: {report['pdf']} | automated checks: {report['status']}")
    print(f"Pages: {report['total_pages']} total, {report['checked_pages']} checked ({report['scope']}); "
          f"quota OK: {report['page_quota_ok']}")
    final = report["pages"][-1]
    print(f"Final page {final['page']} [{final['layout']}], last {final['end_column']} line: {final['end_line']}")
    if final["layout"] == "two-column":
        print(f"Left: {final['left_bottom']} | Right: {final['right_bottom']}")
        print(f"Column bottom delta: {final.get('column_bottom_delta_pt')} pt")
    if "bottom_gaps_pt" in final:
        print(f"Signed gaps to target (pt): {final['bottom_gaps_pt']}")
    skipped = sum(p["unmeasured_blocks"] for p in report["pages"])
    print(f"Measured paragraphs: {report['measured_paragraphs']}; text blocks without measurements: {skipped}")
    for item in report["short_last_lines"]:
        print(f"  p.{item['page']} y={item['yMin']} ratio={item['ratio']:.1%} "
              f"({item['word_count']} tokens): {item['last_line_text']}")
    for item in report["em_dash_hits"]:
        print(f"  p.{item['page']} y={item['yMin']} em dash: {item['text']}")
    for label, messages in (("FAIL", report["failures"]), ("UNKNOWN", report["unknown_checks"])):
        for msg in messages:
            print(f"{label}: {msg}")
    print(report["manual_review"])


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pdf", type=Path, help="Compiled PDF file")
    quota = parser.add_mutually_exclusive_group()
    quota.add_argument("--expected-pages", type=int, help="Exact page count in selected scope")
    quota.add_argument("--max-pages", type=int, help="Upper bound in selected scope")
    parser.add_argument("--scope", choices=("total", "body"), default="total",
                        help="Count the whole PDF (default) or pages 1 through the verified body end")
    parser.add_argument("--body-end-page", type=int, help="Last page of body, required for --scope body")
    parser.add_argument("--body-end-column", choices=("single", "left", "right"), help="Observed last body column")
    parser.add_argument("--body-end-y", type=float, help="Observed yMax of last body line, for a shared page")
    parser.add_argument("--columns", type=int, choices=(1, 2), help="Template column count, otherwise inferred")
    parser.add_argument("--column-width", type=float, help="Effective width of a single column in PDF points")
    parser.add_argument("--text-width", type=float, help="Effective width of full-width text in PDF points")
    parser.add_argument("--target-bottom-y", type=float, help="Template target yMax measured from the top")
    parser.add_argument("--bottom-tolerance", type=float, default=2.5, help="Allowed absolute bottom gap (pt)")
    parser.add_argument("--max-column-delta", type=float, help="Column difference limit in pt (2.5 with target bottom, otherwise off)")
    parser.add_argument("--min-last-line-ratio", type=float, default=0.0, dest="min_ratio",
                        help="Minimum ending width / effective width (default: off)")
    parser.add_argument("--min-last-line-words", type=int, default=0,
                        help="Minimum English word count on a paragraph end (default: off)")
    parser.add_argument("--fail-em-dash", action="store_true",
                        help="Treat extracted em dash candidates as failures (default: report only)")
    parser.add_argument("--json", action="store_true", help="Emit report including per-paragraph measurements")
    parser.add_argument("--strict", action="store_true", help="Exit 1 for failed or inconclusive checks, 2 for input/tool errors")
    args = parser.parse_args()
    if not args.pdf.is_file():
        parser.error(f"PDF not found: {args.pdf}")
    for name in ("expected_pages", "max_pages", "body_end_page", "body_end_y", "column_width", "text_width",
                 "target_bottom_y", "bottom_tolerance", "max_column_delta", "min_ratio"):
        val = getattr(args, name)
        if val is None:
            continue
        allow_zero = name in ("bottom_tolerance", "max_column_delta", "min_ratio")
        if not math.isfinite(val) or val < 0 or (not allow_zero and val == 0):
            parser.error(f"Invalid value for {name}: {val}")
    if args.min_ratio > 1:
        parser.error("--min-last-line-ratio must be in [0,1].")
    if args.min_last_line_words < 0:
        parser.error("--min-last-line-words must be nonnegative.")
    if args.column_width and args.text_width and args.column_width > args.text_width:
        parser.error("--column-width cannot exceed --text-width.")
    try:
        report = analyze_pdf(**{k: v for k, v in vars(args).items() if k not in {"json", "strict", "pdf"}},
                             pdf_path=args.pdf)
    except (ET.ParseError, OSError, ValueError, RuntimeError, KeyError, subprocess.SubprocessError) as exc:
        print(f"PDF layout check error: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print_report(report)
    return int(args.strict and report["status"] != "pass")


if __name__ == "__main__":
    raise SystemExit(main())
