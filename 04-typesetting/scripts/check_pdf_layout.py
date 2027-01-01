#!/usr/bin/env python3
"""Check a compiled manuscript using Poppler pdftotext and optional pdftoppm.

Page numbers are 1-based PDF pages. Coordinates are PDF points from the top.
Text-box yMax is a proxy for alignment, not a typographic baseline. Confirm
the last line's meaning, skipped blocks and visual whitespace on rendered pages.
"""

from __future__ import annotations

import argparse
from collections import Counter
import json
import math
import os
from pathlib import Path
import re
import shutil
from statistics import median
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


def margin_lines(blocks, index, pw, ph, text_left, text_width, text_top, target, template):
    """Identify furniture by position AND content. Keep in-column digits and real notes."""
    excluded = {}
    left = text_left if text_left is not None else .07 * pw
    right = left + text_width if text_left is not None and text_width else .93 * pw
    digits = {"left": [], "right": []}
    notes = []
    for block in blocks:
        lines = block.findall("line")
        for line in lines:
            x0, x1, y0, y1 = (float(line.get(k)) for k in ("xMin", "xMax", "yMin", "yMax"))
            text = line_text(line)
            if text_top is not None and y1 < text_top:
                excluded[line] = "above_text"
            elif (len(lines) == 1 and y0 > .90 * ph and (target is None or y0 > target)
                  and abs((x0 + x1 - pw) / 2) < .035 * pw
                  and text.strip(" -–—") == str(index)):
                excluded[line] = "page_number"
            elif re.fullmatch(r"[0-9]{1,6}", text) and (x1 < left or x0 > right):
                digits["left" if x1 < left else "right"].append((y0, int(text), line))
            elif template == "icml" and index == 1 and x1 < pw / 2 and y0 > .75 * ph:
                notes.append(line)
    for group in digits.values():
        group.sort(key=lambda item: item[0])
        if len(group) < 5:
            continue
        step = (group[-1][0] - group[0][0]) / (len(group) - 1)
        if step > 0 and all(b[1] == a[1] + 1 and abs(b[0] - a[0] - step) < 1
                            for a, b in zip(group, group[1:])):
            excluded.update((line, "line_number") for _, _, line in group)
    # Match only the anonymous template strings. A nearby real footnote stays eligible.
    notice = " ".join(line_text(line) for line in notes)
    if ("Anonymous Institution" in notice and "Anonymous Author" in notice
            and "Under review" in notice and "ICML" in notice):
        for line in notes:
            text = line_text(line)
            if text.startswith(("Anonymous Institution,", "Anonymous Country. Correspondence",
                                "<anon.email@domain.com>", "Preliminary work. Under review",
                                "on Machine Learning (ICML). Do not distribute.")):
                excluded[line] = "anonymous_notice"
            if text.startswith("Anonymous Institution,"):
                # Poppler may split the raised affiliation number into a separate block.
                x, y = float(line.get("xMin")), float(line.get("yMin"))
                for marker in notes:
                    if (line_text(marker) == "1" and 0 <= x - float(marker.get("xMax")) <= 2
                            and float(marker.get("yMin")) < y < float(marker.get("yMax")) < float(line.get("yMax"))):
                        excluded[marker] = "anonymous_marker"
    return excluded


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
    # Poppler can put several numbered items in one block. Continuation lines
    # share a hanging indent and must not start a fresh paragraph each time.
    label = re.compile(r"^(?:\((?:[0-9]+|[ivx]+|[a-z])\)|[0-9]+[.)]|[•▪◦])\s+", re.I)
    hanging = label.match(vlines[0]["text"]) and vlines[1]["xMin"] - x_left > 6.5
    if hanging:
        starts = [i for i, line in enumerate(vlines)
                  if line["xMin"] - x_left < 3 and label.match(line["text"])]
    else:
        starts = [0] + [
            i for i, line in enumerate(vlines[1:], 1)
            if line["xMin"] - x_left > 6.5 and not line["text"].startswith("(")
        ]
    result = []
    for start, stop in zip(starts, starts[1:] + [len(vlines)]):
        if stop - start < 2:
            continue
        last = vlines[stop - 1]
        effective = width
        if hanging:
            indent = median(line["xMin"] for line in vlines[start + 1:stop]) - x_left
            if 0 < indent < width:
                effective -= indent
        ratio = (last["xMax"] - last["xMin"]) / effective
        # Poppler often groups an entire CJK line into one token. Mixed lines
        # stay subject to the width test but not the English token heuristic.
        english = None
        if not re.search(r"[\u3400-\u9fff\uf900-\ufaff]", last["text"]):
            english = sum(bool(re.search(r"[A-Za-z]", word)) for word in last["words"])
        by_words = english is not None and 0 < english < min_last_line_words
        result.append({
            "page": page, "yMin": round(last["yMin"], 1), "ratio": round(ratio, 4),
            "reference_width_pt": round(effective, 2), "word_count": len(last["words"]),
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
                 min_last_line_words=0, *, text_left=None, text_top=None, target=None, template=None):
    pw, ph = float(page_el.attrib["width"]), float(page_el.attrib["height"])
    blocks = page_el.findall(".//block")
    mode, widths = page_geometry(blocks, pw, columns, column_width, text_width)
    excluded = margin_lines(blocks, index, pw, ph, text_left, text_width, text_top, target, template)
    double = mode == "two-column"
    abstract = None
    if template == "icml" and index == 1 and double and text_left is not None:
        abstract = icml_abstract_bounds(page_el, text_left, text_left + widths["left"])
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
            if ln in excluded:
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
        visual = merge_visual_lines(lines)
        width = widths[side]
        if (abstract and side == "left" and len(visual) > 1
                and abstract[0] <= visual[0]["yMin"] and visual[-1]["yMax"] <= abstract[1]):
            # ICML sets its abstract in a symmetrically inset quote.
            inset = median(line["xMin"] for line in visual) - text_left
            if 0 < inset < width / 4:
                width -= 2 * inset
        measured = paragraph_tails(visual, width, index, min_ratio, min_last_line_words)
        n_skipped += int(not measured)
        tails.extend(measured)
    summary = {
        "page": index, "layout": mode, "page_height": round(ph, 3), "bottom": bottom,
        "widths_pt": widths, "text_blocks": n_text_blocks, "unmeasured_blocks": n_skipped,
        "measured_paragraphs": len(tails), "end_column": last_side,
        "end_line": by_side.get(last_side),
        "excluded_lines": dict(Counter(excluded.values())),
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
                min_last_line_words=0, fail_em_dash=False, text_left=None, text_top=None,
                template=None):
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
            min_last_line_words, text_left=text_left, text_top=text_top, target=target_bottom_y,
            template=template,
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


def render_gray(exe, path, number, width, height):
    """Render one page in memory at two pixels per PDF point, including vector artwork."""
    proc = subprocess.run([exe, "-gray", "-singlefile", "-r", "144", "-f", str(number),
                           "-l", str(number), str(path.resolve())], capture_output=True, timeout=60)
    header = re.match(rb"P5\s+(\d+)\s+(\d+)\s+255\r?\n", proc.stdout)
    if proc.returncode or not header:
        raise RuntimeError("pdftoppm did not return a grayscale PGM page")
    w, h = map(int, header.groups())
    pixels = proc.stdout[header.end():]
    if len(pixels) != w * h or abs(w - width * 2) > 1 or abs(h - height * 2) > 1:
        raise RuntimeError("rendered size differs from text geometry")
    return pixels, w


def blank_runs(pixels, stride, left, right, top, bottom):
    """Yield continuous white strips, including empty columns and both boundaries."""
    x0, x1 = round(left * 2), round(right * 2)
    first, stop = round(top * 2), round(bottom * 2)
    if x1 <= x0 or stop <= first:
        raise ValueError("Empty column crop. Verify the text bounds and body end.")
    start = first
    for y in range(first, stop):
        offset = y * stride
        if min(pixels[offset + x0:offset + x1]) < 200:
            if y > start:
                yield start / 2, y / 2
            start = y + 1
    if start < stop:
        yield start / 2, stop / 2


def icml_abstract_bounds(page, left, right):
    """Find the inset text between the abstract heading and the first section."""
    start = None
    for line in sorted(page.findall(".//line"), key=lambda ln: float(ln.get("yMin"))):
        if float(line.get("xMin")) < left - 1 or float(line.get("xMax")) > right + 1:
            continue
        text = line_text(line).casefold()
        if text == "abstract":
            start = float(line.get("yMax"))
        elif start is not None and re.fullmatch(r"1\.?\s+introduction", text):
            return start, float(line.get("yMin"))
    return None


def check_whitespace(report, pages, pdf_path, extractor, *, limit, pitch, first_page_top,
                     text_left, text_top, target_bottom_y, template=None, **_):
    renderer = shutil.which("pdftoppm", path=str(Path(extractor).parent)) or shutil.which("pdftoppm")
    report.update(max_blank_lines=limit, line_pitch_pt=pitch, blank_gap_count=0,
                  pdftoppm_binary=renderer)
    if not renderer:
        report["unknown_checks"].append("Missing pdftoppm. Cannot measure visible whitespace.")
        return
    for page, info in zip(pages, report["pages"]):
        number = info["page"]
        pw, ph = float(page.get("width")), float(page.get("height"))
        top = first_page_top if number == 1 and first_page_top is not None else text_top
        widths = info["widths_pt"]
        if "wide" in widths:
            spans = {"left": (text_left, text_left + widths["left"]),
                     "right": (text_left + widths["wide"] - widths["right"], text_left + widths["wide"])}
        else:
            spans = {"single": (text_left, text_left + widths["single"])}
        if not top < target_bottom_y <= ph or any(not 0 <= a < b <= pw for a, b in spans.values()):
            raise ValueError(f"Page {number}: invalid text bounds. Check the template measurements.")
        try:
            pixels, stride = render_gray(renderer, pdf_path, number, pw, ph)
        except (OSError, subprocess.SubprocessError, RuntimeError) as exc:
            report["unknown_checks"].append(f"Page {number}: whitespace not measured ({exc}).")
            continue
        info.update(blank_gaps=[], template_spaces=[], inspected_bounds_pt={})
        for side, (left, right) in spans.items():
            bottom = target_bottom_y
            if number == report["checked_pages"]:
                if side == "right" and info["end_column"] == "left":
                    continue
                if side == info["end_column"] and report["body_end_y"] is not None:
                    bottom = min(bottom, report["body_end_y"])
            info["inspected_bounds_pt"][side] = [left, top, right, bottom]
            abstract = None
            if template == "icml" and number == 1 and side == "left":
                abstract = icml_abstract_bounds(page, left, right)
            for start, end in blank_runs(pixels, stride, left, right, top, bottom):
                # Round the threshold up to the next raster row, not a whole text line.
                height = end - start
                if height * 2 <= math.ceil(limit * pitch * 2):
                    continue
                kind = "bottom" if abs(end - bottom) <= .25 else "top" if abs(start - top) <= .25 else "internal"
                gap = dict(column=side, position=kind, yMin=start, yMax=end, height_pt=height,
                           lines=round(height / pitch, 3))
                if abstract and abs(end - abstract[1]) <= 1 and height - .12 * 72 <= limit * pitch:
                    info["template_spaces"].append(dict(gap, reason="ICML abstract skip", reserved_pt=8.64))
                    continue
                info["blank_gaps"].append(gap)
                report["blank_gap_count"] += 1
                report["failures"].append(f"Page {number} {side}: {kind} blank {start:g} to {end:g} pt "
                                          f"({height / pitch:.2f} lines, limit {limit:g}).")


def analyze_pdf(pdf_path: Path, expected_pages: int | None, min_ratio: float, *,
                max_blank_lines=None, line_pitch=None, first_page_top=None, **options) -> dict:
    exe = find_poppler_pdftotext()
    proc = subprocess.run([exe, "-bbox-layout", str(pdf_path.resolve()), "-"],
                          capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode:
        raise RuntimeError(f"pdftotext failed ({proc.returncode}): {proc.stderr.strip()[:500]}")
    root = strip_ns(proc.stdout)
    pages = root.findall(".//doc/page")
    report = audit_pages(pages, expected_pages, min_ratio, **options)
    if max_blank_lines is not None:
        check_whitespace(report, pages, pdf_path, exe, limit=max_blank_lines, pitch=line_pitch,
                         first_page_top=first_page_top, **options)
        report["status"] = "fail" if report["failures"] else "unknown" if report["unknown_checks"] else "pass"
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
    if "max_blank_lines" in report:
        print(f"Blank runs over {report['max_blank_lines']:g} lines: {report['blank_gap_count']}")
        for page in report["pages"]:
            for space in page.get("template_spaces", []):
                print(f"  p.{page['page']} verify template space: {space}")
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
    parser.add_argument("--template", choices=("icml",), help="Recognize ICML anonymous notice and abstract skip")
    parser.add_argument("--final-layout", action="store_true",
                        help="Check exact length, alignment, tails (0.50 and 4 words) and blank runs (2 lines)")
    parser.add_argument("--max-blank-lines", type=float, help="Maximum continuous whitespace in body line pitches")
    parser.add_argument("--line-pitch", type=float, help="Measured normal body baseline distance in PDF points")
    parser.add_argument("--text-left", type=float, help="Left edge of the text area, from the left of the page")
    parser.add_argument("--text-top", type=float, help="Top edge of the text area, excluding running headers")
    parser.add_argument("--first-page-top", type=float, help="Start first-page scan below a reserved title block")
    parser.add_argument("--target-bottom-y", type=float, help="Template target yMax measured from the top")
    parser.add_argument("--bottom-tolerance", type=float, default=2.5, help="Allowed absolute bottom gap (pt)")
    parser.add_argument("--max-column-delta", type=float, help="Column difference limit in pt (2.5 with target bottom, otherwise off)")
    parser.add_argument("--min-last-line-ratio", type=float, dest="min_ratio",
                        help="Minimum ending width / effective width (0.50 in final mode, otherwise off)")
    parser.add_argument("--min-last-line-words", type=int,
                        help="Minimum English word count on a paragraph end (4 in final mode, otherwise off)")
    parser.add_argument("--fail-em-dash", action="store_true",
                        help="Treat extracted em dash candidates as failures (default: report only)")
    parser.add_argument("--json", action="store_true", help="Emit report including per-paragraph measurements")
    parser.add_argument("--strict", action="store_true", help="Exit 1 for failed or inconclusive checks, 2 for input/tool errors")
    args = parser.parse_args()
    if not args.pdf.is_file():
        parser.error(f"PDF not found: {args.pdf}")
    final = args.final_layout
    if final and args.expected_pages is None:
        parser.error("--final-layout requires --expected-pages. Use --max-pages alone for a page limit.")
    if final and args.max_blank_lines is None:
        args.max_blank_lines = 2
    if args.min_ratio is None:
        args.min_ratio = .5 if final else 0.
    if args.min_last_line_words is None:
        args.min_last_line_words = 4 if final else 0
    for name in ("expected_pages", "max_pages", "body_end_page", "body_end_y", "column_width", "text_width",
                 "target_bottom_y", "bottom_tolerance", "max_column_delta", "min_ratio", "max_blank_lines",
                 "line_pitch", "text_left", "text_top", "first_page_top"):
        val = getattr(args, name)
        if val is None:
            continue
        allow_zero = name in ("bottom_tolerance", "max_column_delta", "min_ratio", "text_left", "text_top",
                              "first_page_top")
        if not math.isfinite(val) or val < 0 or (not allow_zero and val == 0):
            parser.error(f"Invalid value for {name}: {val}")
    if args.min_ratio > 1:
        parser.error("--min-last-line-ratio must be in [0,1].")
    if args.min_last_line_words < 0:
        parser.error("--min-last-line-words must be nonnegative.")
    if args.column_width and args.text_width and args.column_width > args.text_width:
        parser.error("--column-width cannot exceed --text-width.")
    if args.max_blank_lines is not None:
        required = ["columns", "text_width", "text_left", "text_top", "target_bottom_y", "line_pitch"]
        if args.columns == 2:
            required.append("column_width")
        missing = ["--" + key.replace("_", "-") for key in required if getattr(args, key) is None]
        if missing:
            parser.error("Blank checks require measured template geometry: " + ", ".join(missing))
        if args.columns == 2 and 2 * args.column_width > args.text_width:
            parser.error("Two columns cannot exceed --text-width.")
        if args.first_page_top is not None and args.first_page_top < args.text_top:
            parser.error("--first-page-top cannot precede --text-top.")
    try:
        report = analyze_pdf(**{k: v for k, v in vars(args).items() if k not in {"json", "strict", "pdf", "final_layout"}},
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
    # Preserve manuscript glyphs in redirected output even on legacy Windows code pages.
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    raise SystemExit(main())
