"""Apply an optional temporary or saved profile to Matplotlib figures."""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
import io
from pathlib import Path
import re
import shutil
import subprocess
import sys

import matplotlib as mpl
from matplotlib.font_manager import findfont

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from figure_profiles import visual

_active = ContextVar("active_figure_profile", default={})


@contextmanager
def paper_context(language="en", font=None, style=None):
    """Accept a visual dictionary, local name, number, pinned revision or no style."""
    spec = visual(style, "data")
    settings = {"pdf.fonttype": 42, "ps.fonttype": 42}
    if language == "zh":
        settings["font.sans-serif"] = ["Noto Sans CJK SC", "Microsoft YaHei", "SimHei", "DejaVu Sans"]
    if font or "typeface" in spec or "family" in spec:
        settings["font.family"] = [font or spec.get("typeface") or spec["family"]]
    if "text_pt" in spec:
        settings["font.size"] = spec["text_pt"]
    if "heading_scale" in spec:
        settings["axes.titlesize"] = spec.get("text_pt", mpl.rcParams["font.size"]) * spec["heading_scale"]
    if "weight" in spec:
        settings["axes.titleweight"] = spec["weight"]
    if "spacing" in spec:
        pad = {"compact": 2, "regular": 4, "airy": 7}[spec["spacing"]]
        settings.update({"axes.labelpad": pad, "axes.titlepad": pad * 1.4, "legend.labelspacing": pad / 8})
    if "line_pt" in spec:
        settings["lines.linewidth"] = spec["line_pt"]
    if "ink" in spec:
        for key in ("axes.edgecolor", "text.color", "axes.labelcolor", "xtick.color", "ytick.color", "grid.color"):
            settings[key] = spec["ink"]
    if "background" in spec:
        for key in ("axes.facecolor", "figure.facecolor", "savefig.facecolor"):
            settings[key] = spec["background"]
    if "palette" in spec:
        settings["axes.prop_cycle"] = mpl.cycler(color=spec["palette"])
    if "axes" in spec:
        for side in ("left", "right", "top", "bottom"):
            settings["axes.spines." + side] = (spec["axes"] == "box" or
                (spec["axes"] == "open" and side in ("left", "bottom")))
        settings.update({"xtick.top": spec["axes"] == "box", "ytick.right": spec["axes"] == "box"})
    if "ticks" in spec:
        settings["xtick.direction"] = settings["ytick.direction"] = spec["ticks"]
    if "grid" in spec:
        settings["axes.grid"] = spec["grid"] != "none"
        if settings["axes.grid"]:
            from matplotlib.colors import to_rgb, to_hex
            settings["axes.grid.axis"] = spec["grid"]
            fg, bg = to_rgb(spec.get("ink", "#000000")), to_rgb(spec.get("background", "#FFFFFF"))
            settings["grid.color"] = to_hex([0.18*a + 0.82*b for a,b in zip(fg, bg)])
    with mpl.rc_context(rc=settings):
        token = _active.set(spec)
        try:
            yield
        finally:
            _active.reset(token)


class DuplicateEncoding(ValueError):
    """More series than the chosen visual encodings can distinguish."""


def _series(method_order, mode):
    spec = _active.get()
    names = list(method_order)
    if len(set(names)) != len(names):
        raise ValueError("Pass each method once in a stable order")
    colors = mpl.rcParams["axes.prop_cycle"].by_key().get("color") or ["black"]
    marks = spec.get("markers", list("os^DvPX"))
    lines = spec.get("lines", ["-", "--", ":", "-."])
    fill = spec.get("marker_fill", "solid")
    result = {}
    for i, name in enumerate(names):
        color = colors[i % len(colors)]
        if mode == "bar":
            hatch = ["", "/", "x", ".", "+", "o", "-"][i % 7]
            options = dict(color=color, edgecolor=mpl.rcParams["axes.edgecolor"], hatch=hatch, linewidth=0.6)
        else:
            hollow = fill == "hollow" or (fill == "alternate" and i % 2)
            options = dict(color=color, marker=marks[i % len(marks)],
                           linestyle="none" if mode == "dot" else lines[i % len(lines)],
                           markerfacecolor=mpl.rcParams["axes.facecolor"] if hollow else color,
                           markeredgecolor=color)
        if options in result.values():
            raise DuplicateEncoding("Series look identical. Add encodings or split the panel.")
        result[name] = options
    return result


def series_styles(method_order):
    return _series(method_order, "line")


def bar_styles(method_order):
    return _series(method_order, "bar")


def dot_styles(method_order):
    return _series(method_order, "dot")


def save_eps(fig, path: str | Path) -> Path:
    """Export native Type 42 vector EPS, resolving /uniXXXX glyph names when fontTools is available."""
    out_path = Path(path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    buf = io.BytesIO()
    fig.savefig(buf, format="eps", bbox_inches=None)
    raw = buf.getvalue()
    try:
        ps = raw.decode("ascii")
    except UnicodeDecodeError:
        out_path.write_bytes(raw)
        return out_path

    dictionaries = re.findall(r"/CharStrings \d+ dict dup begin(.*?)end readonly def", ps, re.S)
    if dictionaries and "/FontType 42 def" in ps and "/FamilyName (Arial)" in ps:
        defined = set(re.findall(r"/(\S+) \d+ def", dictionaries[0]))
        requested = set(re.findall(r"/(\S+) glyphshow", ps))
        missing = requested - defined
        if missing:
            from fontTools.ttLib import TTFont

            with TTFont(findfont("Arial", fallback_to_default=False)) as font:
                for name in missing:
                    idx = re.fullmatch(r"uni([0-9a-fA-F]{8})", name)
                    actual = font.getGlyphName(int(idx[1], 16)) if idx else None
                    if actual not in defined:
                        raise ValueError(f"Undefined PostScript glyph /{name} in {out_path.name}")
                    ps = ps.replace(f"/{name} glyphshow", f"/{actual} glyphshow")
        out_path.write_bytes(ps.encode("ascii"))
    else:
        out_path.write_bytes(raw)
    return out_path


def render_eps_preview(eps_path: str | Path, preview_dir: str | Path, dpi: int = 300) -> Path:
    """Rasterize an EPS file via Ghostscript into preview_dir (kept separate from paper figures/)."""
    gs = shutil.which("gswin64c") or shutil.which("gs")
    if not gs:
        raise RuntimeError("EPS preview rendering requires Ghostscript (gs / gswin64c)")
    eps = Path(eps_path)
    out_dir = Path(preview_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    png_path = out_dir / f"{eps.stem}.png"
    subprocess.run(
        [
            gs,
            "-q",
            "-dSAFER",
            "-dNOPAUSE",
            "-dBATCH",
            "-dEPSCrop",
            "-sDEVICE=png16m",
            f"-r{dpi}",
            "-dTextAlphaBits=4",
            "-dGraphicsAlphaBits=4",
            f"-sOutputFile={png_path}",
            str(eps),
        ],
        check=True,
    )
    return png_path


def export_figure(
    fig,
    output_stem: str | Path,
    formats: tuple[str, ...] = ("eps",),
    preview_dir: str | Path | None = None,
    preview_dpi: int = 300,
) -> list[Path]:
    """Export figure at its exact configured physical dimensions (defaults to pure vector .eps)."""
    formats = tuple(formats)
    valid = {"eps", "pdf", "svg", "png"}
    if not formats or any(fmt not in valid for fmt in formats):
        raise ValueError("formats must be a nonempty sequence of eps, pdf, svg, or png")
    stem = Path(output_stem)
    stem.parent.mkdir(parents=True, exist_ok=True)
    paths: list[Path] = []
    for fmt in formats:
        path = stem.parent / f"{stem.name}.{fmt}"
        if fmt == "eps":
            save_eps(fig, path)
            if preview_dir is not None:
                render_eps_preview(path, preview_dir, dpi=preview_dpi)
        else:
            fig.savefig(path, format=fmt, dpi=600, bbox_inches=None)
        paths.append(path)
    return paths
