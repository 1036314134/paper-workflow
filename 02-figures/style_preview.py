"""Render local previews with synthetic values. No reference image or user data is needed."""
from __future__ import annotations

import base64
from html import escape
from io import BytesIO
from pathlib import Path
import sys

import matplotlib as mpl
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure
from matplotlib.patches import Ellipse, FancyBboxPatch

from concept_style import node_style
sys.path.insert(0, str(Path(__file__).resolve().parent / "data-plots" / "scripts"))
from figure_style import DuplicateEncoding, paper_context, series_styles


def _data(spec):
    with paper_context(style=spec):
        unit = max(1, spec.get("text_pt", 10) / 10)
        fig = Figure(figsize=(5.4 * unit, 2.7 * unit), layout="constrained")
        FigureCanvasAgg(fig)
        ax = fig.subplots()
        series = {"A": [2, 4, 3, 6, 7], "B": [1, 2, 4, 3, 5]}
        try:
            mapping = series_styles(series)
        except DuplicateEncoding:
            # A single-series style is valid. Never invent a second encoding in previews.
            series = {"A": series["A"]}
            mapping = series_styles(series)
        for label, values in series.items():
            ax.plot(range(1, 6), values, label=label, **mapping[label])
        ax.set(xticks=range(1, 6), yticks=[0, 2, 4, 6, 8], xlabel="Step", ylabel="Value")
        ax.legend(frameon=False, ncol=2, loc="upper left")
        ax.set_title("Synthetic series")
        return _png(fig)


def _concept(spec):
    s = node_style(spec)
    vertical = spec.get("flow") == "vertical"  # Legacy sample orientation only.
    size, gap = s["text_pt"], s["gap_pt"]
    w, h = size*10, size*5
    width, height = (w, h*3+gap*2) if vertical else (w*3+gap*2, h)
    margin = max(14, size)
    width += 2*margin
    height += 2*margin
    fig = Figure(figsize=(width/72, height/72), facecolor=s["background"])
    FigureCanvasAgg(fig)
    ax = fig.add_axes([0, 0, 1, 1], xlim=(0, width), ylim=(0, height))
    ax.set_axis_off()
    for i, (title, label) in enumerate([("Input", "A"), ("Map", "B"), ("Output", "C")]):
        n = node_style(spec, i)
        x = margin if vertical else margin + i*(w+gap)
        y = margin + (2-i)*(h+gap) if vertical else margin
        def box(x, y, **kw):
            if n["shape"] == "ellipse":
                return Ellipse((x+w/2, y+h/2), w, h, **kw)
            shape = "round,pad=0,rounding_size=6" if n["shape"] == "rounded" else "square,pad=0"
            return FancyBboxPatch((x,y), w, h, boxstyle=shape, **kw)
        if n["shadow"] == "soft":
            ax.add_patch(box(x+2, y-2, facecolor=n["ink"], edgecolor="none", alpha=0.14))
        ax.add_patch(box(x, y, facecolor=n["surface"], edgecolor=n["border"] or "none",
                         linewidth=n["line_pt"]))
        for word, dy, scale, weight in [(title, 0.65, n["heading_scale"], n["weight"]),
                                        (label, -0.85, 1, "normal")]:
            ax.text(x+w/2, y+h/2+dy*size, word, ha="center", va="center",
                    family=n["typeface"] or n["family"], fontsize=size*scale, weight=weight, color=n["text"])
        if i == 2:
            continue
        start, end = (((x+w/2,y), (x+w/2,y-gap)) if vertical else
                      ((x+w,y+h/2), (x+w+gap,y+h/2)))
        ax.annotate("", xy=end, xytext=start, arrowprops={
            "arrowstyle": "simple" if n["connector"] == "block" else "-|>",
            "linestyle": "--" if n["connector"] == "dashed" else "-",
            "linewidth": n["line_pt"], "color": n["ink"]})
    return _png(fig)


def _png(fig):
    buf = BytesIO()
    fig.savefig(buf, format="png", facecolor=fig.get_facecolor(), dpi=150)
    return buf.getvalue()


def render(spec):
    with mpl.rc_context(rc={"text.usetex": False}):
        return _concept(spec) if spec["kind"] == "concept" else _data(spec)


def preview(spec, out):
    if out.suffix.lower() != ".png":
        raise ValueError("Use a new .png file for a preview")
    data = render(spec)
    with out.open("xb") as f:
        f.write(data)


def gallery(rows, out):
    if out.suffix.lower() != ".html":
        raise ValueError("Use a new .html file for a gallery")
    content = ['''<!doctype html><html lang="zh"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; style-src 'unsafe-inline'">
<title>本地绘图风格</title><style>
body{font:16px/1.6 system-ui;color:#182735;margin:5vw auto;padding:0 4vw;max-width:1080px}
h1{font-size:1.7rem;margin-bottom:0}p{color:#40566b;margin-top:.4rem}
main{display:grid;gap:2rem;grid-template-columns:repeat(auto-fit,minmax(min(390px,100%),1fr))}
article{border-top:2px solid #28716d}h2{font-size:1.1rem}
img{max-width:100%;max-height:380px;display:block;margin:auto}
a{color:#165a5b}summary{cursor:pointer}pre{overflow:auto;font-size:13px}
</style><h1>本地绘图风格</h1>''']
    if not rows:
        content.append("<p>暂无匹配的风格。可以直接绘图，或提供参考图。</p>")
    else:
        content.append("<p>示例只展示外观，实际布局随内容调整。回复编号或名称即可选用，指定版本时可用编号加 @ 和版本号。</p>")
    content.append("<main>")
    for row in rows:
        spec = row["visual"]
        encoded = base64.b64encode(render(spec)).decode("ascii")
        label = escape(row["name"])
        kind = "统计图" if spec["kind"] == "data" else "技术插图"
        entry = f'{row["number"]}@{row["revision"]}'
        content.append(f'<article><h2>{label} · {kind} · {entry}</h2>'
                       f'<img alt="{label}" src="data:image/png;base64,{encoded}">'
                       '<details><summary>视觉参数</summary><pre>' +
                       escape("\n".join(f"{k} = {v}" for k,v in spec.items())) +
                       '</pre></details></article>')
    content.append("</main></html>")
    with out.open("x", encoding="utf-8") as f:
        f.write("".join(content))
