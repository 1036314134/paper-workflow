"""Local figure profiles. Drafts and reference images never enter the catalog implicitly."""
from __future__ import annotations

import argparse
import colorsys
from collections import Counter
import json
import os
from pathlib import Path
import re
import sys
import unicodedata
from tempfile import NamedTemporaryFile

SKILL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL))
from library_paths import local, home

COMMON = {
    "typeface": ("Arial", "Calibri", "Helvetica", "Times New Roman", "Georgia",
                 "DejaVu Sans", "DejaVu Serif", "Liberation Sans", "Liberation Serif",
                 "Noto Sans", "Noto Serif", "Noto Sans CJK SC", "Noto Serif CJK SC",
                 "Microsoft YaHei", "SimSun", "SimHei", "Courier New"),
    "family": ("sans-serif", "serif", "monospace"),
    "weight": ("normal", "bold"),
    "spacing": ("compact", "regular", "airy"),
}
BY_KIND = {
    "data": {
        "axes": ("open", "box", "none"),
        "ticks": ("in", "out", "inout"),
        "grid": ("none", "x", "y", "both"),
        "marker_fill": ("solid", "hollow", "alternate"),
    },
    "concept": {
        "shape": ("rect", "rounded", "ellipse"),
        "fill": ("plain", "tint", "solid"),
        "outline": ("none", "ink", "accent"),
        "connector": ("solid", "dashed", "block"),
        "flow": ("horizontal", "vertical"),  # Accept historical previews on read.
        "shadow": ("none", "soft"),
    },
}
LISTS = {
    "markers": ("o", "s", "^", "v", "D", "P", "*", "X", "+", "x", "h"),
    "lines": ("-", "--", "-.", ":"),
}
BOUNDS = {"text_pt": (4, 64), "line_pt": (0.1, 10), "heading_scale": (1, 2.5)}
COLOR = re.compile(r"#[0-9a-fA-F]{6}")
NAME = re.compile(r"[\w][\w -]{0,39}", re.UNICODE)


def validate(spec: dict, kind: str | None = None) -> dict:
    """Accept visual parameters only. Never pass arbitrary rcParams, paths or source text."""
    if not isinstance(spec, dict) or spec.get("kind") not in ("data", "concept"):
        raise ValueError("kind must be data or concept")
    if kind and spec["kind"] != kind:
        raise ValueError(f"Expected a {kind} profile")
    choices = {**COMMON, **BY_KIND[spec["kind"]]}
    for key, value in spec.items():
        if key == "kind":
            continue
        if key in choices:
            ok = value in choices[key]
        elif key in BOUNDS:
            low, high = BOUNDS[key]
            ok = type(value) in (float, int) and low <= value <= high
        elif key in ("ink", "background"):
            ok = isinstance(value, str) and COLOR.fullmatch(value)
        elif key == "palette":
            ok = isinstance(value, list) and 1 <= len(value) <= 12 and all(
                isinstance(c, str) and COLOR.fullmatch(c) for c in value)
        elif key in LISTS and spec["kind"] == "data":
            ok = isinstance(value, list) and 1 <= len(value) <= 12 and all(v in LISTS[key] for v in value)
        else:
            raise ValueError(f"Unsupported visual field: {key}")
        if not ok:
            raise ValueError(f"Invalid value for {key}")
    if len(spec) < 2:
        raise ValueError("At least one visual parameter is required")
    return spec


def draft(path: str) -> dict:
    data = sys.stdin.buffer.read().decode("utf-8-sig") if path == "-" else Path(path).read_text(encoding="utf-8-sig")
    return validate(json.loads(data))


def library() -> Path:
    root = local("styles")
    if root.exists() and not root.is_dir():
        raise ValueError("Expected a local styles directory")
    return root


def settings():
    path = local("02-figures/style-picker/catalog.json")
    data = json.loads(path.read_text(encoding="utf-8-sig")) if path.exists() else {}
    if (not isinstance(data, dict) or set(data) - {"scenes", "defaults"}
            or any(not isinstance(v, dict) for v in data.values())):
        raise ValueError("Invalid local scene index")
    return data


def default_style(kind):
    selector = settings().get("defaults", {}).get(kind)
    if selector is not None and type(selector) not in (int, str):
        raise ValueError("Invalid default style")
    return selector


def _text(value):
    return isinstance(value, str) and 0 < len(value) <= 480 and value.isprintable()


def _asset(value, extensions):
    if not _text(value) or Path(value).suffix.lower() not in extensions or not local(value).is_file():
        raise ValueError("Missing or invalid library asset")


def _audit(options):
    if not isinstance(options, dict):
        raise ValueError("Invalid audit settings")
    for key, value in options.items():
        if key == "forbid_all_round_rect":
            ok = type(value) is bool
        elif key in ("max_round_rect_ratio", "min_stroke_pt"):
            ok = type(value) in (float, int) and 0 <= value <= (1 if key == "max_round_rect_ratio" else 100)
        elif key in ("max_base_tiers", "max_non_math_fonts"):
            ok = type(value) is int and 1 <= value <= 100
        elif key in ("allowed_inks", "forbidden_fonts"):
            ok = isinstance(value, list) and all(_text(x) for x in value)
            if ok and key == "allowed_inks":
                ok = all(COLOR.fullmatch("#" + x.removeprefix("#")) for x in value)
        else:
            ok = False
        if not ok:
            raise ValueError(f"Invalid audit field: {key}")


def validate_details(details, kind):
    """Optional local metadata never changes which files may be executed."""
    if not isinstance(details, dict):
        raise ValueError("Expected a details object")
    for key, value in details.items():
        if key in ("id", "name", "use", "cue"):
            ok = _text(value)
        elif key == "aliases":
            ok = isinstance(value, list) and all(_text(x) for x in value)
        elif key == "guide":
            _asset(value, {".md"})
            continue
        elif key == "samples" and isinstance(value, dict):
            for file in value:
                _asset(file, {".png", ".jpeg", ".jpg", ".webp"})
            ok = all(_text(x) for x in value.values())
        elif key == "audit" and kind == "concept":
            _audit(value)
            continue
        elif key == "preset" and kind == "data":
            _asset(value, {".mplstyle"})
            continue
        elif key == "hatches" and kind == "data":
            ok = isinstance(value, list) and bool(value) and all(
                isinstance(x, str) and re.fullmatch(r"[/\\|+xoO.*-]{0,12}", x) for x in value)
        elif key == "bar_edge" and kind == "data":
            ok = _text(value) and COLOR.fullmatch(value)
        elif key in ("dot_size", "hollow_edge_width", "zorder_base") and kind == "data":
            ok = type(value) in (float, int) and 0 < value < 1000
        else:
            ok = False
        if not ok:
            raise ValueError(f"Invalid detail field: {key}")


def _name(name):
    if not isinstance(name, str) or not NAME.fullmatch(name) or name.isdecimal() or name != name.strip():
        raise ValueError("Use a short descriptive name, without paths, punctuation or a numeric-only ID")
    return name


def _key(text):
    return re.sub(r"[\s·]", "", unicodedata.normalize("NFKC", text)).casefold()


def _number(text):
    match = re.fullmatch(r"(?:(?:请|我)?(?:选用|选择|采用|就用|用|选))?第?(\d+)号?[。!]*", _key(text))
    return int(match[1]) if match else None


def aliases(row):
    d = row.get("details", {})
    yield row["name"]
    yield from (d[k] for k in ("id", "name") if k in d)
    yield from d.get("aliases", [])
    for file, label in d.get("samples", {}).items():
        yield Path(file).stem
        yield label


def _by_name(rows, name):
    # Older catalogs may distinguish names by spaces or character width.
    for row in rows:
        if row["name"].casefold() == name.casefold():
            return row
    key = _key(name)
    matches = [r for r in rows if any(_key(a) == key for a in aliases(r))]
    if len(matches) > 1:
        raise ValueError("Ambiguous style name; specify the exact name or number")
    return matches[0] if matches else None


def _read(path: Path) -> dict:
    if path.is_symlink() or path.resolve().parent != library():
        raise ValueError("Invalid local style path")
    entry = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(entry, dict) or set(entry) - {"details"} != {"schema", "number", "revision", "name", "visual"}:
        raise ValueError("Invalid local style record")
    n, v = entry["number"], entry["revision"]
    if (entry["schema"] != 1 or type(n) is not int or type(v) is not int or min(n, v) < 1
            or path.name != f"{n}-{v}.json"):
        raise ValueError("Invalid profile number, version or schema")
    _name(entry["name"])
    validate(entry["visual"])
    validate_details(entry.get("details", {}), entry["visual"]["kind"])
    return entry


def catalog(kind=None) -> list[dict]:
    """Return the newest revision per stable number. An empty library needs no setup."""
    latest = {}
    for path in library().glob("*-*.json"):
        if not re.fullmatch(r"[1-9]\d*-[1-9]\d*\.json", path.name):
            continue
        n, v = map(int, path.stem.split("-"))
        if v > latest.get(n, 0):
            latest[n] = v
    result = [_read(library() / f"{n}-{latest[n]}.json") for n in sorted(latest)]
    if len({r["name"].casefold() for r in result}) != len(result):
        raise ValueError("Duplicate style names in library")
    return [r for r in result if not kind or r["visual"]["kind"] == kind]


def _revision(current, version):
    record = _read(library() / f"{current['number']}-{version}.json")
    if record["name"] != current["name"] or record["visual"]["kind"] != current["visual"]["kind"]:
        raise ValueError("Inconsistent local revision")
    return record


def resolve(selector: str, kind=None) -> dict:
    name, sep, version = str(selector).replace("＠", "@").partition("@")
    name = name.strip()
    rows = catalog(kind)
    # A decimal ID must remain addressable even if a legacy name normalizes to it.
    found = None if name.isdecimal() else _by_name(rows, name)
    if not found:
        number = _number(name)
        found = next((r for r in rows if r["number"] == number), None)
    if not found:
        raise ValueError("Unknown style or wrong figure kind")
    if sep:
        version = unicodedata.normalize("NFKC", version).strip()
        if not re.fullmatch(r"[1-9]\d*", version):
            raise ValueError("Specify a positive revision after @")
        found = _revision(found, int(version))
    return found


def history(selector: str, kind=None) -> list[dict]:
    """Read all saved revisions of one style in ascending numeric order."""
    record = resolve(selector, kind)
    versions = sorted(int(path.stem.split("-")[1]) for path in library().glob(f"{record['number']}-*.json")
                      if re.fullmatch(r"[1-9]\d*-[1-9]\d*\.json", path.name))
    return [_revision(record, v) for v in versions]


def visual(style, kind: str) -> dict:
    if style is None:
        return {}
    if isinstance(style, dict):
        return validate(style, kind)
    return resolve(str(style), kind)["visual"]


def save(spec: dict, name: str, *, confirmed=False, revise=False, details=None) -> dict:
    if not confirmed:
        raise ValueError("Saving requires explicit confirmation of this style")
    validate(spec)
    if "flow" in spec:
        spec = {k: v for k, v in spec.items() if k != "flow"}
        validate(spec)
    _name(name)
    current = catalog()
    old = _by_name(current, name)
    if not old and _number(name) is not None:
        raise ValueError("Choose a name distinct from a style number or numbered selection")
    if bool(old) != revise:
        raise ValueError("Name already exists; use --revise" if old else "No style to revise")
    if old and old["visual"]["kind"] != spec["kind"]:
        raise ValueError("Cannot change the figure kind of a saved style")
    if details is None:
        details = old.get("details", {}) if old else {}
    validate_details(details, spec["kind"])
    if old and old["visual"] == spec and old.get("details", {}) == details:
        return old
    n = old["number"] if old else max((r["number"] for r in current), default=0) + 1
    version = old["revision"] + 1 if old else 1
    result = dict(schema=1, number=n, revision=version, name=old["name"] if old else name, visual=spec)
    if details:
        result["details"] = details
        used = {_key(a) for r in current if r != old for a in aliases(r)}
        if any(_key(a) in used for a in aliases(result)):
            raise ValueError("Conflicting local alias")
    root = library()
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    # Publish a complete record without overwriting a concurrent save or an earlier revision.
    with NamedTemporaryFile("w", encoding="utf-8", dir=root, delete=False) as fp:
        temp = Path(fp.name)
        json.dump(result, fp, indent=2, ensure_ascii=False, allow_nan=False)
    try:
        os.link(temp, root / f"{n}-{version}.json")
    finally:
        temp.unlink()
    return result


def sample(paths, kind: str) -> dict:
    """Estimate color roles from small local raster samples, ignoring text and metadata."""
    from PIL import Image
    accents, backgrounds = Counter(), Counter()
    for path in paths:
        with Image.open(path, formats=["PNG", "JPEG", "WEBP"]) as image:
            image.thumbnail((960, 960), resample=Image.Resampling.NEAREST)
            rgba = image.convert("RGBA")
            canvas = Image.new("RGB", image.size, "white")
            canvas.paste(rgba, mask=rgba.getchannel("A"))
            w, h = image.size
            corners = [(0, 0), (w-1, 0), (0, h-1), (w-1, h-1)]
            bg = Counter(canvas.getpixel(xy) for xy in corners).most_common(1)[0][0]
            backgrounds[bg] += 1
            pixels = canvas.getcolors(4096)
            if not pixels:
                pixels = canvas.quantize(colors=48).convert("RGB").getcolors(48)
            for count, rgb in pixels:
                if max(abs(a-b) for a, b in zip(rgb, bg)) >= 28:
                    accents[rgb] += count / (w*h)
    background = backgrounds.most_common(1)[0][0]
    palette = []
    # Favor solid colors over partially transparent edges around letters and curves.
    def rank(c):
        return accents[c] * (max(c) - min(c))
    def hue(c):
        return colorsys.rgb_to_hsv(*(x/255 for x in c))[0]
    for rgb in sorted(accents, key=rank, reverse=True):
        if max(rgb)-min(rgb) >= 24 and all(
                min(abs(hue(rgb)-hue(color)), 1-abs(hue(rgb)-hue(color))) > 0.055 for color in palette):
            palette.append(rgb)
        if len(palette) == 6:
            break
    def hexcolor(rgb):
        return "#%02X%02X%02X" % rgb
    spec = {"kind": kind, "background": hexcolor(background)}
    if accents:
        neutrals = [c for c in accents if max(c)-min(c) < 24]
        contrast = max(neutrals or accents, key=lambda c: abs(sum(c)-sum(background)))
        if abs(sum(contrast)-sum(background)) > 260:
            spec["ink"] = hexcolor(contrast)
    if palette:
        spec["palette"] = [hexcolor(c) for c in palette]
    return validate(spec)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    extract = commands.add_parser("sample", help="Print local color estimates, without saving")
    extract.add_argument("images", nargs="+")
    extract.add_argument("--kind", choices=BY_KIND, required=True)
    for action in ("list", "gallery"):
        cmd = commands.add_parser(action)
        cmd.add_argument("--kind", choices=BY_KIND)
        if action == "gallery":
            cmd.add_argument("--out", required=True, type=Path)
            cmd.add_argument("--history", metavar="SELECTOR", help="Compare all revisions of one style")
    commands.add_parser("show").add_argument("selector", help="Name or number, optionally followed by @revision")
    commands.add_parser("history").add_argument("selector", help="Style name or number")
    store = commands.add_parser("save", allow_abbrev=False)
    store.add_argument("--draft", required=True, help="Visual JSON file or - for stdin")
    store.add_argument("--name", required=True)
    store.add_argument("--confirm", action="store_true", required=True)
    store.add_argument("--details", type=Path, help="Complete optional local details JSON")
    store.add_argument("--revise", action="store_true")
    view = commands.add_parser("preview")
    source = view.add_mutually_exclusive_group(required=True)
    source.add_argument("--draft", help="Visual JSON file or - for stdin")
    source.add_argument("--style")
    view.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    if args.action == "sample":
        result = sample(args.images, args.kind)
    elif args.action == "list":
        result = catalog(args.kind)
    elif args.action == "show":
        result = resolve(args.selector)
    elif args.action == "history":
        result = history(args.selector)
    elif args.action == "save":
        extra = json.loads(args.details.read_text(encoding="utf-8-sig")) if args.details else None
        result = save(draft(args.draft), args.name, confirmed=args.confirm, revise=args.revise, details=extra)
    else:
        from style_preview import gallery, preview
        if args.out.resolve().is_relative_to(SKILL) or args.out.resolve().is_relative_to(home()):
            raise ValueError("Write previews outside the skill and the catalog")
        if args.action == "gallery":
            rows = history(args.history, args.kind) if args.history is not None else catalog(args.kind)
            gallery(rows, args.out)
        else:
            spec = draft(args.draft) if args.draft else resolve(args.style)["visual"]
            preview(spec, args.out)
        return
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        main()
    except (ValueError, OSError, ImportError) as exc:
        sys.exit(str(exc))
