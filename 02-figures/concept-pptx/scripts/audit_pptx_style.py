#!/usr/bin/env python3
"""Audit an academic PPTX figure against universal and style-specific rules using Python's stdlib.

Universal checks (always active across all styles):
1. Forbidden text auto-shrinking (`a:normAutofit` / `a:spAutoFit`) [ERROR];
2. Non-math font family cap: at most 2 distinct non-math font families across the entire figure [WARN];
3. Forbidden cartoon/handwriting fonts (`Comic Sans MS`, etc.) [WARN];
4. Font-size tier count (including inherited default 18 pt shape text) [WARN];
5. Hairline borders (< 0.55 pt) [WARN];
6. Slide-subtitle provenance boilerplate (`seed 42`, `test set`, etc.) [WARN].

Optionally check a local concept style or a temporary visual JSON file.
"""

from __future__ import annotations

import argparse
from collections import Counter
import colorsys
import json
from pathlib import Path
import re
import sys
import xml.etree.ElementTree as ET
from zipfile import ZipFile

NS = {
    "p": "http://schemas.openxmlformats.org/presentationml/2006/main",
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
}
FORBIDDEN_CARTOON_FONTS = {"Comic Sans MS", "Kristen ITC", "Chalkboard", "Bradley Hand ITC"}
MATH_FONT_NAMES = {
    "cambria math",
    "latin modern math",
    "stix two math",
    "stixgeneral",
    "asana math",
    "xits math",
    "symbol",
    "segoe ui symbol",
    "mt extra",
}
WEIGHT_SUFFIX_RE = re.compile(
    r"\s+(semibold|semi bold|bold|medium|regular|light|thin|black|heavy|demibold|condensed|narrow)$",
    flags=re.I,
)

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from figure_profiles import catalog, draft, visual


def _normalize_font_family(typeface: str) -> str:
    fam = typeface.strip()
    while True:
        cleaned = WEIGHT_SUFFIX_RE.sub("", fam).strip()
        if cleaned == fam or not cleaned:
            return fam
        fam = cleaned


def _load_theme_helpers(zf: ZipFile):
    scheme: dict[str, str] = {}
    clr_map: dict[str, str] = {"bg1": "lt1", "tx1": "dk1", "bg2": "lt2", "tx2": "dk2"}
    theme_fonts: dict[str, str] = {}
    if "ppt/theme/theme1.xml" in zf.namelist():
        theme = ET.fromstring(zf.read("ppt/theme/theme1.xml"))
        cs = theme.find(".//a:clrScheme", NS)
        if cs is not None:
            for ch in cs:
                tag = ch.tag.split("}")[-1]
                srgb = ch.find("a:srgbClr", NS)
                sysc = ch.find("a:sysClr", NS)
                if srgb is not None and srgb.get("val"):
                    scheme[tag] = srgb.get("val", "").upper()
                elif sysc is not None and sysc.get("lastClr"):
                    scheme[tag] = sysc.get("lastClr", "").upper()
        fs = theme.find(".//a:fontScheme", NS)
        if fs is not None:
            mj_lat = fs.find("a:majorFont/a:latin", NS)
            mn_lat = fs.find("a:minorFont/a:latin", NS)
            if mj_lat is not None and mj_lat.get("typeface"):
                theme_fonts["+mj-lt"] = mj_lat.get("typeface", "")
            if mn_lat is not None and mn_lat.get("typeface"):
                theme_fonts["+mn-lt"] = mn_lat.get("typeface", "")
    if "ppt/slideMasters/slideMaster1.xml" in zf.namelist():
        sm = ET.fromstring(zf.read("ppt/slideMasters/slideMaster1.xml"))
        cm = sm.find("p:clrMap", NS)
        if cm is not None:
            clr_map.update(cm.attrib)

    def resolve_solid_fill(parent: ET.Element | None) -> str | None:
        if parent is None or parent.find("a:noFill", NS) is not None:
            return None
        sf = parent.find("a:solidFill", NS)
        if sf is None or len(sf) == 0:
            return None
        c = sf[0]
        ctag = c.tag.split("}")[-1]
        base_hex: str | None = None
        if ctag == "srgbClr":
            base_hex = (c.get("val") or "").upper()
        elif ctag == "schemeClr":
            key = c.get("val") or ""
            mapped = clr_map.get(key, key)
            base_hex = scheme.get(mapped)
        if not base_hex or len(base_hex) != 6:
            return None
        lum_mod = c.find("a:lumMod", NS)
        lum_off = c.find("a:lumOff", NS)
        if lum_mod is None and lum_off is None:
            return base_hex
        r, g, b = int(base_hex[0:2], 16) / 255.0, int(base_hex[2:4], 16) / 255.0, int(base_hex[4:6], 16) / 255.0
        h, l, s = colorsys.rgb_to_hls(r, g, b)
        if lum_mod is not None and lum_mod.get("val"):
            l *= int(lum_mod.get("val", "100000")) / 100000.0
        if lum_off is not None and lum_off.get("val"):
            l += int(lum_off.get("val", "0")) / 100000.0
        l = max(0.0, min(1.0, l))
        nr, ng, nb = colorsys.hls_to_rgb(h, l, s)
        return f"{round(nr * 255):02X}{round(ng * 255):02X}{round(nb * 255):02X}"

    def resolve_typeface(raw_tf: str | None) -> str:
        if not raw_tf:
            return theme_fonts.get("+mn-lt", "<theme>")
        return theme_fonts.get(raw_tf, raw_tf)

    return resolve_solid_fill, resolve_typeface


def audit_pptx(
    pptx_path: Path,
    style: str | dict | None = None,
    max_base_tiers: int = 7,
    max_non_math_fonts: int = 2,
    min_stroke_pt: float = 0.55,
) -> dict:
    profile = visual(style, "concept")
    label = "draft" if isinstance(style, dict) else style or "universal-only"
    errors: list[str] = []
    warnings: list[str] = []

    with ZipFile(pptx_path) as zf:
        resolve_color, resolve_typeface = _load_theme_helpers(zf)
        pres = ET.fromstring(zf.read("ppt/presentation.xml"))
        sld_sz = pres.find("p:sldSz", NS)
        width_px = round(int(sld_sz.get("cx", "0")) / 9525.0, 1) if sld_sz is not None else 0.0
        height_px = round(int(sld_sz.get("cy", "0")) / 9525.0, 1) if sld_sz is not None else 0.0

        slides = sorted(
            n for n in zf.namelist() if n.startswith("ppt/slides/slide") and n.endswith(".xml")
        )
        autofit_shapes: list[str] = []
        shadow_shapes: list[str] = []
        cartoon_font_shapes: list[str] = []
        subtitle_boilerplate: list[str] = []
        base_sizes_pt: Counter[float] = Counter()
        script_sizes_pt: Counter[float] = Counter()
        typeface_usage: Counter[str] = Counter()
        non_math_families: Counter[str] = Counter()
        ink_colors: Counter[str] = Counter()
        geom_counts: Counter[str] = Counter()
        thin_strokes: list[dict] = []

        for slide_name in slides:
            root = ET.fromstring(zf.read(slide_name))
            for sp in root.findall(".//p:sp", NS):
                c_nv = sp.find("p:nvSpPr/p:cNvPr", NS)
                sp_name = c_nv.get("name", "<unnamed>") if c_nv is not None else "<unnamed>"
                if sp_name.lower().endswith("-shadow") or sp_name.lower().endswith("_shadow"):
                    shadow_shapes.append(f"{slide_name}:{sp_name}")

                body_pr = sp.find("p:txBody/a:bodyPr", NS)
                if body_pr is not None:
                    if body_pr.find("a:normAutofit", NS) is not None or body_pr.find("a:spAutoFit", NS) is not None:
                        autofit_shapes.append(f"{slide_name}:{sp_name}")

                sp_pr = sp.find("p:spPr", NS)
                if sp_pr is not None:
                    if sp_pr.find(".//a:outerShdw", NS) is not None or sp_pr.find(".//a:prstShdw", NS) is not None:
                        shadow_shapes.append(f"{slide_name}:{sp_name}")
                    prst = sp_pr.find("a:prstGeom", NS)
                    if prst is not None:
                        geom_counts[prst.get("prst", "unknown")] += 1
                    ln = sp_pr.find("a:ln", NS)
                    if ln is not None and resolve_color(ln) is not None and ln.get("w"):
                        lw_pt = round(int(ln.get("w")) / 12700.0, 2)
                        if 0 < lw_pt < min_stroke_pt:
                            thin_strokes.append({"shape": f"{slide_name}:{sp_name}", "width_pt": lw_pt})

                for p_el in sp.findall(".//p:txBody/a:p", NS):
                    para_txt = "".join((t.text or "") for t in p_el.findall(".//a:t", NS)).strip()
                    if para_txt and re.search(
                        r"\b(seed\s*\d+|test\s+set|calibration\s+origins?|method\s+errors\s+are)\b",
                        para_txt,
                        flags=re.I,
                    ):
                        subtitle_boilerplate.append(f"{sp_name}:{para_txt[:42]}")
                    def_rpr = p_el.find("a:pPr/a:defRPr", NS)
                    end_rpr = p_el.find("a:endParaRPr", NS)
                    fallback_sz = (
                        (def_rpr.get("sz") if def_rpr is not None and def_rpr.get("sz") else None)
                        or (end_rpr.get("sz") if end_rpr is not None and end_rpr.get("sz") else None)
                        or "1800"
                    )
                    for r in p_el.findall("a:r", NS):
                        t_el = r.find("a:t", NS)
                        txt = (t_el.text or "").strip() if t_el is not None else ""
                        if not txt:
                            continue
                        rpr = r.find("a:rPr", NS)
                        if rpr is None:
                            continue
                        sz_raw = rpr.get("sz") or fallback_sz
                        baseline = int(rpr.get("baseline", "0"))
                        sz_pt = round(int(sz_raw) / 100.0, 2)
                        if baseline != 0:
                            script_sizes_pt[sz_pt] += 1
                        else:
                            base_sizes_pt[sz_pt] += 1
                        lat = rpr.find("a:latin", NS)
                        tf = resolve_typeface(lat.get("typeface") if lat is not None else None)
                        if tf in FORBIDDEN_CARTOON_FONTS:
                            cartoon_font_shapes.append(f"{slide_name}:{sp_name}({tf})")
                        is_i = rpr.get("i") in ("1", "true")
                        has_math_italic_cp = any(0x1D434 <= ord(ch) <= 0x1D7FF for ch in txt)
                        if has_math_italic_cp:
                            tf_label = f"{tf} (Unicode Math Italic)"
                        elif is_i:
                            tf_label = f"{tf} Italic"
                        else:
                            tf_label = tf
                        typeface_usage[tf_label] += 1

                        tf_lower = tf.lower()
                        is_math_run = (
                            tf_lower in MATH_FONT_NAMES
                            or has_math_italic_cp
                            or (tf_lower == "cambria" and (is_i or baseline != 0 or len(txt) <= 3))
                        )
                        if not is_math_run and tf != "<theme>":
                            non_math_families[_normalize_font_family(tf)] += 1

                        hex_val = resolve_color(rpr)
                        if hex_val:
                            ink_colors[hex_val] += 1

    # --- Universal checks (always active) ---
    if autofit_shapes:
        errors.append(
            f"[universal] Forbidden text auto-shrinking (normAutofit/spAutoFit) on "
            f"{len(autofit_shapes)} shape(s): {autofit_shapes[:8]}"
        )

    if len(non_math_families) > max_non_math_fonts:
        warnings.append(
            f"[universal] Found {len(non_math_families)} non-math font families {dict(non_math_families.most_common())}; "
            f"use at most {max_non_math_fonts} non-math fonts (1 unified font, or 1 headline font + 1 body font)."
        )

    if cartoon_font_shapes:
        warnings.append(
            f"[universal] Found forbidden cartoon/handwriting font on {len(cartoon_font_shapes)} run(s): "
            f"{cartoon_font_shapes[:6]}; use the typeface defined by your selected style profile."
        )

    if len(base_sizes_pt) > max_base_tiers:
        warnings.append(
            f"[universal] Found {len(base_sizes_pt)} distinct non-script font sizes "
            f"{sorted(base_sizes_pt.keys(), reverse=True)} pt; verify locked hierarchy (typically 3-6 base tiers)."
        )

    if subtitle_boilerplate:
        warnings.append(
            f"[universal] Found slide-subtitle provenance text {subtitle_boilerplate[:4]}; "
            f"move seed/split/metric boilerplate to LaTeX caption."
        )

    if thin_strokes:
        warnings.append(
            f"[universal] Found {len(thin_strokes)} thin stroke(s) (< {min_stroke_pt} pt), "
            f"e.g. {thin_strokes[:5]}; ensure borders stay crisp at print scale."
        )

    if profile.get("shadow") == "none" and shadow_shapes:
        warnings.append(f"Expected no shadows; found {len(shadow_shapes)}")
    expected = {"rounded": "roundRect", "rect": "rect", "ellipse": "ellipse"}.get(profile.get("shape"))
    if expected and not geom_counts.get(expected):
        warnings.append(f"Expected {expected} geometry; check node shapes visually.")
    if profile.get("ink") and ink_colors and profile["ink"][1:].upper() not in ink_colors:
        warnings.append("The specified text color is absent from the explicit text runs.")

    return {
        "file": str(pptx_path),
        "style": label,
        "canvas_px_96dpi": [width_px, height_px],
        "slides": len(slides),
        "base_font_sizes_pt": dict(sorted(base_sizes_pt.items(), key=lambda kv: -kv[0])),
        "script_font_sizes_pt": dict(sorted(script_sizes_pt.items(), key=lambda kv: -kv[0])),
        "non_math_font_families": dict(non_math_families.most_common()),
        "typefaces": dict(typeface_usage.most_common()),
        "text_inks": dict(ink_colors.most_common()),
        "preset_geometries": dict(geom_counts.most_common()),
        "shadow_shape_count": len(shadow_shapes),
        "errors": errors,
        "warnings": warnings,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pptx", nargs="?", type=Path, help="Path to PPTX file to audit")
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--style", help="Local name, number or name@revision")
    source.add_argument("--draft", help="Temporary JSON file or - for stdin")
    parser.add_argument("--list-styles", action="store_true", help="List available style profiles and exit")
    parser.add_argument("--strict", action="store_true", help="Exit nonzero on errors")
    parser.add_argument("--json", type=Path, help="Optional path to save JSON report")
    args = parser.parse_args()

    if args.list_styles:
        for r in catalog("concept"):
            print(f"{r['number']}  {r['name']}@{r['revision']}")
        return 0

    if args.pptx is None:
        parser.error("Provide a PPTX file or --list-styles")
    try:
        report = audit_pptx(args.pptx, style=draft(args.draft) if args.draft else args.style)
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print(
        f"=== PPTX Style Audit [{report['style']}]: {args.pptx.name} "
        f"({report['canvas_px_96dpi'][0]}x{report['canvas_px_96dpi'][1]} px) ==="
    )
    print("  Non-math font families:", report["non_math_font_families"])
    print("  Base font sizes (pt):", report["base_font_sizes_pt"])
    print("  Typefaces:", report["typefaces"])
    print("  Text colors:", report["text_inks"])
    print("  Geometries:", report["preset_geometries"])
    if not args.style and not args.draft:
        print("  [INFO] Universal checks only. Use --style or --draft for additional checks.")
    for err in report["errors"]:
        print("  [ERROR]", err)
    for warn in report["warnings"]:
        print("  [WARN] ", warn)
    if not report["errors"] and not report["warnings"]:
        print("  [OK] Clean pass.")

    return 1 if (args.strict and report["errors"]) else 0


if __name__ == "__main__":
    sys.exit(main())
