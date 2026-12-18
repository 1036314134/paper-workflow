"""Offline figure screening. A report is not submission approval."""
from __future__ import annotations

import argparse
from datetime import date
import itertools
import json
import math
from pathlib import Path
import re
import sys

from figure_metadata import FORMATS, format_name, inspect
from figure_sources import ROLES, record, unique_fields, verify


def luminance(label):
    if not re.fullmatch(r"#?[0-9a-fA-F]{6}", label):
        raise ValueError("Expected six hex digits for each opaque sRGB color")
    rgb = bytes.fromhex(label.lstrip("#"))
    total = 0.0
    for weight, channel in zip((0.2126, 0.7152, 0.0722), rgb):
        f = channel / 255
        total += weight * (f / 12.92 if f <= 0.04045 else ((f + 0.055) / 1.055) ** 2.4)
    return total


def palette(args):
    if len(args.colors) > 128:
        raise ValueError("Inspect up to 128 colors in a group")
    if not 1 <= args.min_contrast <= 21 or not 0 <= args.gray_gap <= 100:
        raise ValueError("Invalid contrast or gray gap")
    base = luminance(args.background)
    samples, pairs = [], []
    lightness = []
    for index, color in enumerate(args.colors, 1):
        y = luminance(color)
        ratio = (max(y, base) + 0.05) / (min(y, base) + 0.05)
        lightness.append(116 * y**(1/3) - 16 if y > (6/29)**3 else (29/3)**3 * y)
        samples.append(dict(index=index, color=color, contrast=round(ratio, 3),
                            Lstar=round(lightness[-1], 3), review=ratio < args.min_contrast))
    for i, j in itertools.combinations(range(len(samples)), 2):
        gap = abs(lightness[i] - lightness[j])
        if gap < args.gray_gap:
            pairs.append(dict(indices=[i + 1, j + 1], delta_Lstar=round(gap, 3)))
    return dict(background=args.background, samples=samples, similar_gray=pairs,
                min_contrast=args.min_contrast, gray_gap=args.gray_gap,
                note="Screening hints for opaque colors only. Check markings, line styles and actual print size.")


def requirements(args):
    context = args.venue, args.year, args.stage
    if not args.rules:
        if args.strict or any(v is not None for v in context):
            raise ValueError("Supply --rules when selecting a venue context or --strict")
        return None
    doc = json.loads(args.rules.read_text(encoding="utf-8-sig"), object_pairs_hook=unique_fields)
    keys = {"venue", "year", "stage", "source", "checked_on", "limits"}
    if not isinstance(doc, dict) or set(doc) != keys:
        raise ValueError("Expected " + ", ".join(sorted(keys)))
    if (not all(isinstance(doc[k], str) and doc[k].strip() for k in keys - {"year", "limits"})
            or type(doc["year"]) is not int or not 1000 <= doc["year"] <= 9999):
        raise ValueError("Invalid requirement metadata")
    date.fromisoformat(doc["checked_on"])
    if context != (doc["venue"], doc["year"], doc["stage"]):
        raise ValueError("Specify matching --venue, --year and --stage. No rules were applied")
    limits = doc["limits"]
    if not isinstance(limits, dict) or not limits:
        raise ValueError("Expected explicit limits")
    for key, val in limits.items():
        if key == "formats":
            ok = isinstance(val, list) and val and all(
                isinstance(f, str) and format_name(f) in FORMATS for f in val)
        elif key in ("max_bytes", "max_pages"):
            ok = type(val) is int and val > 0
        elif key in ("max_width_mm", "max_height_mm", "min_dpi"):
            ok = type(val) in (float, int) and math.isfinite(val) and val > 0
        elif key in ("allow_alpha", "allow_type3", "require_embedded_fonts"):
            ok = type(val) is bool
        else:
            raise ValueError(f"Unknown requirement {key}")
        if not ok:
            raise ValueError(f"Invalid requirement {key}")
    return doc


def screen(info, limits):
    results = {}
    for key, limit in limits.items():
        if key == "formats":
            ok = info["format"] in [format_name(x) for x in limit]
        elif key == "allow_alpha":
            ok = None if "alpha" not in info else not info["alpha"]
            if limit:
                ok = True
            elif ok and info.get("frames", 1) > 1:
                ok = None
        elif key in ("allow_type3", "require_embedded_fonts"):
            fonts = info.get("fonts", [])
            if (key == "allow_type3" and limit) or (key == "require_embedded_fonts" and not limit):
                ok = True
            elif not fonts:
                ok = None
            else:
                if key == "allow_type3":
                    values = [f["kind"] != "Type3" if f["kind"] else None for f in fonts]
                else:
                    values = [f["embedded"] for f in fonts]
                ok = False not in values
                if ok and (None in values or info["pages"] > 1):
                    ok = None
        else:
            field = {"max_width_mm": "placed_width_mm", "max_height_mm": "placed_height_mm",
                     "min_dpi": "effective_dpi", "max_bytes": "bytes", "max_pages": "pages"}[key]
            actual = info.get(field)
            if actual is None:
                ok = None
            elif key == "min_dpi":
                ok = actual >= limit or math.isclose(actual, limit)
                if ok and info.get("frames", 1) > 1:
                    ok = None
            else:
                ok = actual <= limit or (field.startswith("placed_") and math.isclose(actual, limit))
                if ok and field.startswith("placed_") and (info.get("pages", 1) > 1 or info.get("frames", 1) > 1):
                    ok = None
        results[key] = "review" if ok is None else "met" if ok else "mismatch"
    return results


def parser():
    root = argparse.ArgumentParser(description=__doc__)
    sub = root.add_subparsers(dest="command", required=True)
    p = sub.add_parser("inspect", help="Measure one file, optionally screen explicit venue rules")
    p.add_argument("file", type=Path)
    p.add_argument("--width-mm", type=float, help="Actual placed width, preserving aspect ratio")
    p.add_argument("--rules", type=Path, help="Explicit requirements as local JSON")
    p.add_argument("--venue")
    p.add_argument("--year", type=int)
    p.add_argument("--stage")
    p.add_argument("--strict", action="store_true", help="Return 1 for unresolved or unmet explicit rules")
    p = sub.add_parser("palette", help="Check opaque sRGB colors against one background")
    p.add_argument("colors", nargs="+")
    p.add_argument("--background", default="FFFFFF")
    p.add_argument("--min-contrast", type=float, default=3.0)
    p.add_argument("--gray-gap", type=float, default=10.0)
    for action in ("verify", "record"):
        p = sub.add_parser(action, help=f"{action} a local source record using project-relative paths")
        p.add_argument("manifest", help="Path relative to --root")
        p.add_argument("--root", required=True, type=Path)
        if action == "record":
            for role in ROLES:
                p.add_argument("--" + role.replace("_", "-"), action="append", required=role == "figure")
            p.add_argument("--style")
            p.add_argument("--version", help="Style revision")
            p.add_argument("--run", help="Run identifier")
    return root


def main(argv=None):
    args = parser().parse_args(argv)
    status = 0
    try:
        if args.command == "inspect":
            rules = requirements(args)
            report = inspect(args.file, args.width_mm)
            if rules:
                report["requirements"] = rules
                report["checks"] = screen(report, rules["limits"])
                if args.strict and any(v != "met" for v in report["checks"].values()):
                    status = 1
        elif args.command == "palette":
            report = palette(args)
        elif args.command == "record":
            report = record(args)
        else:
            report = verify(args)
            status = int(bool(report["changes"]))
        print(json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False))
        return status
    except Exception as exc:
        # Third-party readers have their own parse exceptions. Never turn errors into passes.
        print(f"{type(exc).__name__}: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
