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
from matplotlib import style as mpl_style
from matplotlib.colors import to_rgba

_here = Path(__file__).resolve()
sys.path.insert(0, str(_here.parents[3]))
sys.path.insert(0, str(_here.parents[2]))
import figure_profiles as profiles

_active = ContextVar("active_figure_profile", default=None)


def _selection(style):
    if isinstance(style, dict):
        # Even an empty explicit dictionary means a neutral drawing.
        return (profiles.validate(style, "data") if style else {}), {}
    if style == "default":
        # Older libraries allow a saved data style literally named "default".
        for row in profiles.catalog("data"):
            if row["name"].casefold() == style:
                return row["visual"], row.get("details", {})
        style = None
    if style is None:
        style = profiles.default_style("data")
    if style is None:
        return {}, {}
    row = profiles.resolve(str(style), "data")
    return row["visual"], row.get("details", {})


def _load_preset(name):
    from library_paths import local
    path = local(name)
    if path.suffix != ".mplstyle" or not path.is_file():
        raise ValueError("Expected a preset inside the library")
    params = mpl.rc_params_from_file(path, fail_on_error=True, use_default_template=False)
    mpl_style.use(dict(params))


@contextmanager
def paper_context(language="en", font=None, style=None):
    """Use a draft or pinned local style. With no selection, use the configured default if any."""
    if language not in ("en", "zh"):
        raise ValueError("language must be 'en' or 'zh'")
    spec, details = _selection(style)
    with mpl.rc_context():
        # The current project owns the canvas and layout, even with a legacy preset.
        layout = {k: mpl.rcParams[k] for k in mpl.rcParams
                  if k in {"figure.figsize", "figure.autolayout", "legend.loc"}
                  or k.startswith(("figure.subplot.", "figure.constrained_layout."))}
        mpl_style.use("default")
        if "preset" in details:
            _load_preset(details["preset"])
            # A color override replaces the rc cycle, so keep the preset's other channels.
            cycle = mpl.rcParams["axes.prop_cycle"].by_key()
            spec = dict(spec)
            for prop, key in (("marker", "markers"), ("linestyle", "lines")):
                if prop in cycle:
                    spec.setdefault(key, cycle[prop])
        mpl.rcParams.update(layout)
        mpl.rcParams.update(_settings(spec, language, font))
        token = _active.set((spec, details))
        try:
            yield
        finally:
            _active.reset(token)


def _settings(spec, language, font):
    settings = {"pdf.fonttype": 42, "ps.fonttype": 42, "svg.fonttype": "none",
                "text.usetex": False, "savefig.bbox": None}
    if language == "zh":
        settings["font.sans-serif"] = ["Noto Sans CJK SC", "Microsoft YaHei", "SimHei", "DejaVu Sans"]
    if language == "zh" and not font and "typeface" not in spec and "family" not in spec:
        settings["font.family"] = ["sans-serif"]
    elif font or "typeface" in spec or "family" in spec:
        preferred = font or spec.get("typeface") or spec["family"]
        settings["font.family"] = [preferred]
        if language == "zh" and preferred != "sans-serif":
            settings["font.family"].append("sans-serif")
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
    return settings


class DuplicateEncoding(ValueError):
    """More series than the chosen visual encodings can distinguish."""


def _encodings():
    spec, details = _active.get()
    cycle = mpl.rcParams["axes.prop_cycle"].by_key()
    hatches = details.get("hatches", ["", "/", "x", ".", "+", "o", "-"])
    edge = details.get("bar_edge", mpl.rcParams["axes.edgecolor"])
    return {
        "COLORS": tuple(cycle.get("color") or ["black"]),
        "MARKERS": tuple(spec.get("markers") or cycle.get("marker") or "os^DvPX"),
        "LINESTYLES": tuple(spec.get("lines") or cycle.get("linestyle") or ["-", "--", ":", "-."]),
        "HATCHES": tuple(hatches),
        "BAR_EDGE": edge,
    }


def __getattr__(name):
    # Compatibility for callers importing the old constants. Never read the library at import time.
    if name not in ("COLORS", "MARKERS", "LINESTYLES", "HATCHES", "BAR_EDGE"):
        raise AttributeError(name)
    if _active.get() is None:
        with paper_context():
            return _encodings()[name]
    return _encodings()[name]


def _series(method_order, mode, markersize=None, hollow_indices=None):
    if _active.get() is None:
        with paper_context():
            return _series(method_order, mode, markersize, hollow_indices)
    spec, details = _active.get()
    names = list(method_order)
    if len(set(names)) != len(names):
        raise ValueError("Pass each method once in a stable order")
    choices = _encodings()
    colors, marks, lines = choices["COLORS"], choices["MARKERS"], choices["LINESTYLES"]
    hatches = choices["HATCHES"]
    fill = spec.get("marker_fill", "alternate" if mode == "dot" else "solid")
    seen = set()
    result = {}
    for i, name in enumerate(names):
        color = colors[i % len(colors)]
        if mode == "bar":
            hatch = hatches[i % len(hatches)]
            options = dict(color=color, edgecolor=choices["BAR_EDGE"], hatch=hatch,
                           linewidth=mpl.rcParams["patch.linewidth"])
            signature = (to_rgba(color), hatch)
        else:
            marker = marks[i % len(marks)]
            hollow = (i in hollow_indices if hollow_indices is not None else
                      fill == "hollow" or fill == "alternate" and i % 2)
            edge = mpl.rcParams["lines.markeredgecolor"]
            width = mpl.rcParams["lines.markeredgewidth"]
            if hollow or marker in ("x", "+") or edge == "auto":
                edge = color
            options = dict(color=color, marker=marker, linestyle="none" if mode == "dot" else lines[i % len(lines)],
                           markerfacecolor=mpl.rcParams["axes.facecolor"] if hollow else color,
                           markeredgecolor=edge, markeredgewidth=details.get("hollow_edge_width", width) if hollow else width)
            if mode == "dot":
                options["markersize"] = (markersize if markersize is not None else
                                         details.get("dot_size", mpl.rcParams["lines.markersize"]))
            signature = (to_rgba(color), marker, options["linestyle"],
                         None if marker in ("x", "+") else to_rgba(options["markerfacecolor"]))
            if "zorder_base" in details:
                options["zorder"] = details["zorder_base"] + len(names) - i
        if signature in seen:
            raise DuplicateEncoding("Series look identical. Add encodings or split the panel.")
        seen.add(signature)
        result[name] = options
    return result


def series_styles(method_order):
    return _series(method_order, "line")


def bar_styles(method_order):
    return _series(method_order, "bar")


def dot_styles(method_order, markersize=None, hollow_indices=None):
    """Build marker-only styles. Explicit zero-based hollow indices override the profile."""
    return _series(method_order, "dot", markersize, hollow_indices)


def enforce_full_box(fig, major_len=None, minor_len=None):
    """Explicitly enclose all axes. Tick lengths default to the active settings."""
    for ax in fig.axes:
        for spine in ax.spines.values():
            spine.set_visible(True)
        for kind, size in (("major", major_len), ("minor", minor_len)):
            options = {"length": size} if size is not None else {}
            ax.tick_params(axis="both", which=kind, direction="in", **options,
                           top=True, right=True, bottom=True, left=True)


def _glyph_order(family, postscript_name):
    """Use the exact face even when regular and bold share a family."""
    from fontTools.ttLib import TTFont
    from matplotlib.font_manager import fontManager
    for entry in fontManager.ttflist:
        if entry.name != family:
            continue
        with TTFont(entry.fname, fontNumber=0, lazy=True) as face:
            if face["name"].getDebugName(6) == postscript_name:
                return face.getGlyphOrder()
    raise ValueError(f"Cannot resolve PostScript font {postscript_name}")


def _repair_glyphs(ps):
    """Resolve Matplotlib's uniXXXXXXXX glyph indices within each active Type 42 font."""
    fonts = {}
    for block in ps.split("FontName currentdict end definefont pop"):
        match = re.search(r"/FontName /(\S+) def", block)
        family = re.search(r"/FamilyName \((.*?)\) def", block)
        chars = re.search(r"/CharStrings \d+ dict dup begin(.*?)end readonly def", block, re.S)
        if match and family and chars and "/FontType 42 def" in block:
            fonts[match[1]] = (family[1], set(re.findall(r"/(\S+) \d+ def", chars[1])))
    if not fonts:
        return ps
    orders = {}
    current = None

    def replace(match):
        nonlocal current
        if match[1] is not None:
            current = match[1]
        elif current in fonts:
            family, defined = fonts[current]
            name = match[2]
            if name not in defined:
                index = re.fullmatch(r"uni([0-9a-fA-F]{8})", name)
                if index:
                    if current not in orders:
                        orders[current] = _glyph_order(family, current)
                    offset = int(index[1], 16)
                    if offset < len(orders[current]) and orders[current][offset] in defined:
                        return f"/{orders[current][offset]} glyphshow"
                raise ValueError(f"Undefined PostScript glyph /{name} for {current}")
        return match[0]

    return re.sub(r"/(\S+) [\d.]+ selectfont|/(\S+) glyphshow", replace, ps)


def save_eps(fig, path: str | Path) -> Path:
    """Request native Type 42 glyphs even if called after leaving paper_context."""
    out_path = Path(path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    buf = io.BytesIO()
    with mpl.rc_context(rc={"ps.fonttype": 42, "ps.useafm": False, "savefig.bbox": None}):
        fig.savefig(buf, format="eps", bbox_inches=None)
    # Latin-1 is a reversible byte mapping, including comments with non-ASCII data.
    out_path.write_bytes(_repair_glyphs(buf.getvalue().decode("latin-1")).encode("latin-1"))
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
