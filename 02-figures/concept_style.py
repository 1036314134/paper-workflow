"""Compute editable diagram styles, without deriving nodes or coordinates from a reference."""
from __future__ import annotations

from figure_profiles import visual


def _rgb(color):
    return tuple(int(color[i:i+2], 16) for i in (1, 3, 5))


def _luminance(color):
    def linear(v):
        x = v / 255
        return x / 12.92 if x <= 0.04045 else ((x+0.055)/1.055)**2.4
    r, g, b = map(linear, _rgb(color))
    return 0.2126*r + 0.7152*g + 0.0722*b


def contrast(ink, surface):
    a, b = sorted((_luminance(ink), _luminance(surface)))
    if (b+0.05)/(a+0.05) >= 4.5:
        return ink
    return "#000000" if _luminance(surface) > 0.179 else "#FFFFFF"


def node_style(style=None, index=0):
    """Shared rendering values in physical points. Select geometry using current content."""
    spec = visual(style, "concept")
    bg = spec.get("background", "#FFFFFF")
    ink = contrast(spec.get("ink", "#000000"), bg)
    palette = spec.get("palette", [ink])
    accent = palette[index % len(palette)]
    fill = spec.get("fill", "tint" if "palette" in spec else "plain")
    surface = bg
    if fill == "solid":
        surface = accent
    elif fill == "tint":
        surface = "#%02X%02X%02X" % tuple(round(0.78*b + 0.22*a) for b, a in zip(_rgb(bg), _rgb(accent)))
    edge = {"accent": accent, "none": None, "ink": ink}[spec.get("outline", "ink")]
    return dict(background=bg, ink=ink, surface=surface, border=edge,
                text=contrast(ink, surface), family=spec.get("family", "sans-serif"),
                typeface=spec.get("typeface"),
                shape=spec.get("shape", "rect"), connector=spec.get("connector", "solid"),
                weight=spec.get("weight", "bold"), text_pt=spec.get("text_pt", 10),
                heading_scale=spec.get("heading_scale", 1.18), line_pt=spec.get("line_pt", 1),
                shadow=spec.get("shadow", "none"), flow=spec.get("flow", "horizontal"),
                gap_pt={"compact": 18, "regular": 28, "airy": 44}[spec.get("spacing", "regular")])


def add_node(slide, label, box_pt, style=None, index=0, *, heading=False, font=None):
    """Optional python-pptx helper. Pass a new slide, current label and (x,y,w,h) in points."""
    from pptx.dml.color import RGBColor
    from pptx.enum.shapes import MSO_SHAPE
    from pptx.enum.text import MSO_ANCHOR, MSO_AUTO_SIZE, PP_ALIGN
    from pptx.util import Pt
    s = node_style(style, index)
    geometry = {"rect": MSO_SHAPE.RECTANGLE, "rounded": MSO_SHAPE.ROUNDED_RECTANGLE,
                "ellipse": MSO_SHAPE.OVAL}[s["shape"]]
    node = slide.shapes.add_shape(geometry, *(Pt(x) for x in box_pt))
    node.fill.solid()
    node.fill.fore_color.rgb = RGBColor.from_string(s["surface"][1:])
    if s["border"]:
        node.line.color.rgb = RGBColor.from_string(s["border"][1:])
        node.line.width = Pt(s["line_pt"])
    else:
        node.line.fill.background()
    node.shadow.inherit = s["shadow"] == "soft"
    frame = node.text_frame
    frame.auto_size = MSO_AUTO_SIZE.NONE
    frame.vertical_anchor = MSO_ANCHOR.MIDDLE
    frame.margin_left = frame.margin_right = Pt(2)
    frame.margin_top = frame.margin_bottom = Pt(1)
    para = frame.paragraphs[0]
    para.alignment = PP_ALIGN.CENTER
    run = para.add_run()
    run.text = label
    run.font.name = font or s["typeface"] or {"sans-serif": "Arial", "serif": "Times New Roman",
                             "monospace": "Courier New"}[s["family"]]
    run.font.size = Pt(s["text_pt"] * (s["heading_scale"] if heading else 1))
    run.font.bold = heading and s["weight"] == "bold"
    run.font.color.rgb = RGBColor.from_string(s["text"][1:])
    return node
