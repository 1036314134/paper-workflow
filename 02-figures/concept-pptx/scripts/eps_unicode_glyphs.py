#!/usr/bin/env python3
"""Restore Unicode glyph mappings in Poppler Level-3 EPS exports (CID Type 0 & Type 42).

Supports both:
1. Microsoft PowerPoint native vector PDF -> ``pdftops -f 1 -l 1 -eps -level3 -rasterize never``
   (which emits Type 0 / CIDFontType2 ``pdfMakeFont16L3`` resources, including non-BMP
   UTF-16BE surrogate pairs for Mathematical Italic symbols U+1D434..U+1D7FF);
2. ReportLab / Matplotlib single-byte subsetted Type 42 fonts (rewriting temporary ``/cXX``
   glyph names to ``/uniXXXX`` or ``/uXXXXXX``).

Usage:
    python eps_unicode_glyphs.py source_vector.pdf source_or_inplace.eps [output.eps]
"""

from __future__ import annotations

import argparse
from pathlib import Path
import re

from pypdf import PdfReader
from pypdf._cmap import _parse_to_unicode

PS_STRING = rb"\((?:[^()\\]|\\(?:[0-7]{1,3}|[\s\S]))*\)"


def _decode_ps_string(token: bytes) -> bytes:
    token = re.sub(rb"\\(?:\r\n|\r|\n)", b"", token)
    return re.sub(
        rb"\\([0-7]{1,3}|.)",
        lambda m: bytes([int(m[1], 8)]) if m[1][:1] in b"01234567" else m[1],
        token,
    )


def _restore_cid_type0(page_fonts: dict, raw: bytes) -> tuple[bytes, int]:
    aliases: dict[bytes, dict[int, bytes]] = {}
    updated_fonts = 0
    for ref in page_fonts.values():
        fo = ref.get_object()
        if fo.get("/Subtype") != "/Type0":
            continue
        mp = _parse_to_unicode(fo)[0]
        records = {ord(cid): t for cid, t in mp.items() if cid != -1 and isinstance(cid, str)}
        if not records:
            continue
        psname = str(fo["/BaseFont"])[1:].replace(" ", "#20").encode("ascii")
        original = b"/F%d_0" % ref.idnum
        entry = b"/CIDFontName /" + psname + b" def"
        if entry not in raw:
            continue
        glyph_map = b" ".join(
            str(cid).encode("ascii") + b" <" + t.encode("utf-16-be").hex().encode("ascii") + b">"
            for cid, t in records.items()
        )
        raw = raw.replace(
            entry,
            entry + b"\n/FontInfo << /GlyphNames2Unicode << " + glyph_map + b" >> >> def",
        )
        line = original + b" /" + psname + b" 0 pdfMakeFont16L3"
        if line in raw:
            extra_lines: list[bytes] = []
            for cid, t in records.items():
                if len(t.encode("utf-16-be")) < 4:
                    continue
                key = b"/%s_id%d" % (original[1:], cid)
                alias = (
                    b"/TZ"
                    + bytes(
                        [
                            65 + ref.idnum % 26,
                            65 + (cid // 26 // 26) % 26,
                            65 + (cid // 26) % 26,
                            65 + cid % 26,
                        ]
                    )
                    + b"+"
                    + psname.split(b"+")[-1]
                )
                extra_lines.extend(
                    [
                        b"/" + psname + b" /CIDFont findresource dup length 3 add dict begin",
                        b"{1 index /FID ne {def}{pop pop} ifelse} forall",
                        b"/CIDFontName " + alias + b" def",
                        b"/FontInfo << /GlyphNames2Unicode << "
                        + str(cid).encode("ascii")
                        + b" <"
                        + t.encode("utf-16-be").hex().encode("ascii")
                        + b"> >> >> def",
                        b"CIDFontName currentdict end /CIDFont defineresource pop",
                        key + b" " + alias + b" 0 pdfMakeFont16L3",
                    ]
                )
                aliases.setdefault(original, {})[cid] = key
            if extra_lines:
                raw = raw.replace(line, b"\n".join([line, *extra_lines]))
        updated_fonts += 1

    if aliases and b"%%EndPageSetup" in raw:
        start = raw.index(b"%%EndPageSetup")
        current: bytes | None = None
        size: bytes | None = None

        def _sub(m: re.Match[bytes]) -> bytes:
            nonlocal current, size
            if m["ft"]:
                current = m["ft"]
                size = m["size"]
                return m[0]
            if current not in aliases or size is None:
                return m[0]
            buf = _decode_ps_string(m["text"][1:-1])
            codes = [int.from_bytes(buf[i : i + 2], "big") for i in range(0, len(buf), 2)]
            items = m["widths"].split()
            if len(items) != 2 * len(codes):
                return m[0]
            out = []
            for i, cid in enumerate(codes):
                alias = aliases[current].get(cid, current)
                out.append(
                    alias
                    + b" "
                    + size
                    + b" Tf\n<%04x> " % cid
                    + b"["
                    + b" ".join(items[2 * i : 2 * i + 2])
                    + b"] Tj"
                )
            return b"\n".join(out)

        pat = (
            rb"^(?P<ft>/F\d+_0)\s+(?P<size>[0-9.]+) Tf|^(?P<text>"
            + PS_STRING
            + rb")\r?\n\[(?P<widths>[\s+\d.eE-]*)\] Tj"
        )
        raw = raw[:start] + re.sub(pat, _sub, raw[start:], flags=re.M)

    return raw, updated_fonts


def _restore_singlebyte_type42(page_fonts: dict, content: bytes) -> tuple[bytes, int]:
    replaced_fonts = 0
    for ref in page_fonts.values():
        face = ref.get_object()
        if face.get("/Subtype") == "/Type0" or "/BaseFont" not in face or "/ToUnicode" not in face:
            continue
        font_name = str(face["/BaseFont"])[1:].encode("ascii")
        cmap = face["/ToUnicode"].get_data()
        names: dict[bytes, bytes] = {}
        for section in re.findall(rb"beginbfchar(.*?)endbfchar", cmap, re.S):
            for encoded, unicode_hex in re.findall(rb"<([a-fA-F0-9]{2})>\s*<([a-fA-F0-9]{4,6})>", section):
                codepoint = int(unicode_hex, 16)
                if codepoint >= 128:
                    prefix = b"/u" if codepoint > 0xFFFF else b"/uni"
                    names[b"/c" + encoded.lower()] = prefix + unicode_hex.upper()
        if not names:
            continue
        pattern = (
            rb"(%%BeginResource: font " + re.escape(font_name) + rb"\r?\n.*?)"
            rb"(%%EndResource\s+/\S+\s+/" + re.escape(font_name) + rb"\s+1\s+1\s+\[.*?\]\s+pdfMakeFont)"
        )
        match = re.search(pattern, content, re.S)
        if not match:
            continue
        changed = re.sub(rb"/c[0-9a-f]{2}(?![0-9a-zA-Z])", lambda m: names.get(m[0], m[0]), match[0])
        if changed != match[0]:
            content = content[: match.start()] + changed + content[match.end() :]
            replaced_fonts += 1
    return content, replaced_fonts


def restore_names(pdf_path: Path, eps_path: Path, out_path: Path | None = None) -> int:
    target = out_path or eps_path
    content = eps_path.read_bytes()
    page_fonts = PdfReader(str(pdf_path)).pages[0].get("/Resources", {}).get("/Font", {})
    content, cid_n = _restore_cid_type0(page_fonts, content)
    content, t42_n = _restore_singlebyte_type42(page_fonts, content)
    target.write_bytes(content)
    return cid_n + t42_n


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pdf", type=Path, help="Intermediate vector PDF containing /ToUnicode CMaps")
    parser.add_argument("eps", type=Path, help="Input EPS file generated by pdftops -eps -level3")
    parser.add_argument("out_eps", type=Path, nargs="?", default=None, help="Optional output EPS path (defaults to in-place update)")
    args = parser.parse_args()
    updated = restore_names(args.pdf, args.eps, args.out_eps)
    dst_name = (args.out_eps or args.eps).name
    print(f"Restored Unicode glyph mappings across {updated} font resource(s) -> {dst_name}")


if __name__ == "__main__":
    main()
