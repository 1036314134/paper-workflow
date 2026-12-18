"""Read local figure properties. Never execute SVG, EPS, or PDF content."""
from __future__ import annotations

from pathlib import Path
import math
import re
from xml.etree import ElementTree

RASTERS = {"PNG", "JPEG", "TIFF"}
FORMATS = RASTERS | {"EPS", "PDF", "SVG"}
ALIASES = {"JPG": "JPEG", "TIF": "TIFF"}


def format_name(name):
    label = name.upper().lstrip(".")
    return ALIASES.get(label, label)


def _raster(path, hints):
    from PIL import Image, ImageOps

    with Image.open(path) as image:
        if image.format not in RASTERS:
            raise ValueError("Unsupported image contents")
        dpi = image.info.get("dpi")
        if image.format == "TIFF":
            # Pillow may synthesize a value for TIFFs lacking physical units.
            if image.tag_v2.get(296, 2) not in (2, 3) or not all(i in image.tag_v2 for i in (282, 283)):
                dpi = None
        frames = getattr(image, "n_frames", 1)
        if frames > 1:
            hints.append("Only the first raster frame was measured.")
        if image.getexif().get(274, 1) in (5, 6, 7, 8) and dpi:
            dpi = dpi[::-1]
        if image.width * image.height > 80_000_000:
            raise ValueError("Image exceeds the inspection pixel budget")
        src = ImageOps.exif_transpose(image)
        alpha = "A" in src.getbands() or "transparency" in image.info
        translucent = alpha and src.convert("RGBA").getchannel("A").getextrema()[0] < 255
        width, height = src.size
        result = dict(format=image.format, pixels=[width, height], frames=frames,
                      mode=src.mode, alpha=alpha, translucent_pixels=translucent,
                      icc=bool(image.info.get("icc_profile")), ratio=width / height)
        if dpi and len(dpi) == 2 and all(math.isfinite(v) and v > 0 for v in dpi):
            result.update(stored_dpi=list(map(float, dpi)), width_mm=width * 25.4 / dpi[0],
                          height_mm=height * 25.4 / dpi[1])
        return result


def _length(value):
    match = re.fullmatch(r"(\d+(?:\.\d*)?|\.\d+)(mm|cm|in|px|pt|pc|)", value.strip())
    if not match:
        return None
    units = {"mm": 1, "cm": 10, "in": 25.4, "pt": 25.4 / 72, "pc": 25.4 / 6,
             "px": 25.4 / 96, "": 25.4 / 96}
    return float(match[1]) * units[match[2]]


def _svg(path, hints):
    raw = path.read_bytes()
    if b"<!ENTITY" in raw.replace(b"\x00", b"").upper():
        raise ValueError("SVG with entity declarations is unsupported")
    root = ElementTree.fromstring(raw)
    if root.tag.split("}")[-1] != "svg":
        raise ValueError("Expected SVG root")
    tags = {e.tag.split("}")[-1] for e in root.iter()}
    width, height = (_length(root.get(key, "")) for key in ("width", "height"))
    box = root.get("viewBox", "").replace(",", " ").split()
    ratio = None
    if len(box) == 4 and float(box[2]) > 0 and float(box[3]) > 0:
        ratio = float(box[2]) / float(box[3])
    if width and height:
        ratio = width / height
    hints.append("SVG physical lengths use 96 CSS px/in. CSS, font substitution and opacity need review.")
    return dict(format="SVG", width_mm=width, height_mm=height, ratio=ratio,
                text_elements="text" in tags, image_elements="image" in tags)


def _eps(path, hints):
    with path.open("rb") as stream:
        head = stream.read(131072)
        if not head.startswith(b"%!PS-Adobe") or b"EPSF" not in head.splitlines()[0]:
            raise ValueError("Expected an EPS header")
        if path.stat().st_size > len(head):
            stream.seek(max(len(head), path.stat().st_size - 131072))
            head += b"\n" + stream.read()
    hints.append("Only DSC bounds were read. Check text and raster layers in the round-trip PDF.")
    lines = head.splitlines()
    for prefix in (b"%%HiResBoundingBox:", b"%%BoundingBox:"):
        for line in lines:
            if line.startswith(prefix) and len(line.split()) == 5:
                x1, y1, x2, y2 = map(float, line.split()[1:])
                return dict(format="EPS", width_mm=(x2 - x1) * 25.4 / 72,
                            height_mm=(y2 - y1) * 25.4 / 72)
    return dict(format="EPS")


def _pdf(path, hints):
    from pypdf import PdfReader

    with path.open("rb") as stream:
        reader = PdfReader(stream, strict=False)
        if reader.is_encrypted or not len(reader.pages):
            raise ValueError("Need an unencrypted PDF with pages")
        page = reader.pages[0]
        size = [float(page.cropbox.width), float(page.cropbox.height)]
        if page.rotation % 180:
            size.reverse()
        mm = float(page.user_unit) * 25.4 / 72
        fonts, seen = [], set()
        images = False

        def visit(resources):
            nonlocal images
            table = resources.get_object()
            if id(table) in seen:
                return
            seen.add(id(table))
            if "/Font" in table:
                for ref in table["/Font"].values():
                    font = ref.get_object()
                    embedded = []
                    faces = font["/DescendantFonts"] if "/DescendantFonts" in font else [font]
                    for child in faces:
                        face = child.get_object()
                        desc = face["/FontDescriptor"] if "/FontDescriptor" in face else {}
                        embedded.append(any(k in desc for k in ("/FontFile", "/FontFile2", "/FontFile3")))
                    kind = str(font.get("/Subtype", "")).lstrip("/")
                    fonts.append(dict(name=str(font.get("/BaseFont", "?")), kind=kind,
                                      embedded=None if kind == "Type3" else bool(embedded) and all(embedded)))
            if "/XObject" in table:
                for ref in table["/XObject"].values():
                    obj = ref.get_object()
                    images |= obj.get("/Subtype") == "/Image"
                    if obj.get("/Subtype") == "/Form" and "/Resources" in obj:
                        visit(obj["/Resources"])

        if "/Resources" in page:
            visit(page["/Resources"])
        hints.append("PDF size and resource hints use page 1 CropBox only. Embedded images, text and transparency need inspection.")
        if not fonts:
            hints.append("No font resources found on page 1. Verify text searchability.")
        elif any(f["embedded"] is not True for f in fonts):
            hints.append("Review Type 3 or potentially unembedded font resources.")
        return dict(format="PDF", pages=len(reader.pages), width_mm=size[0] * mm,
                    height_mm=size[1] * mm, fonts=fonts, image_resources=images)


def inspect(path: Path, width_mm=None):
    """Keep file dimensions distinct from dimensions at final placement."""
    if not path.is_file() or path.stat().st_size > 256 * 1024**2:
        raise ValueError("Choose a regular file of at most 256 MiB")
    hints = []
    kind = format_name(path.suffix)
    if kind not in FORMATS:
        raise ValueError("Unsupported figure type")
    read = {"SVG": _svg, "EPS": _eps, "PDF": _pdf}.get(kind, _raster)
    info = read(path, hints)
    if info["format"] != kind:
        raise ValueError("File extension does not match contents")
    info.update(file=path.name, bytes=path.stat().st_size, hints=hints)
    ratio = info.pop("ratio", None)
    width, height = info.get("width_mm"), info.get("height_mm")
    for n in (width, height, ratio, width_mm):
        if n is not None and (not math.isfinite(n) or n <= 0):
            raise ValueError("Dimensions must be positive and finite")
    info["placed_width_mm"] = width_mm or width
    info["placed_height_mm"] = height
    if width_mm is not None:
        ratio = ratio or (width / height if width and height else None)
        info["placed_height_mm"] = width_mm / ratio if ratio else None
        if "pixels" in info:
            info["effective_dpi"] = info["pixels"][0] * 25.4 / width_mm
    elif "pixels" in info:
        hints.append("Supply the actual placement width for effective DPI. Stored DPI alone is inconclusive.")
    return info
