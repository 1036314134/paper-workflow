"""Display the active figure library using registered samples or independent previews."""
import argparse
import base64
from io import BytesIO
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from figure_profiles import SKILL, catalog, home, local, resolve, settings

TITLES = {"method": "方法总览图", "system": "系统架构图", "layers": "分层架构图",
          "motivation": "动机图", "comparison": "对比图", "math": "机理示例",
          "pruning": "剪枝示意图", "project": "项目路线图", "award": "报奖配图",
          "concept": "技术插图", "data": "实验统计图", "all": "绘图风格"}


def select(rows, key, scenes):
    if key not in TITLES and key not in scenes:
        raise ValueError("Unknown scene")
    kind = "data" if key == "data" else "concept"
    compatible = [r["number"] for r in rows if key == "all" or r["visual"]["kind"] == kind]
    item = scenes.get(key, {})
    if not isinstance(item, dict):
        raise ValueError("Invalid scene")
    choices = item.get("choices", compatible)
    if (not isinstance(choices, list) or any(type(n) is not int or n not in compatible for n in choices)
            or len(set(choices)) != len(choices)):
        raise ValueError(f"Invalid recommendations for {key}")
    first = item.get("first")
    if first and not any(Path(p).name == first for r in rows if r["number"] in choices
                         for p in r.get("details", {}).get("samples", {})):
        raise ValueError(f"Missing preview for {key}")
    return dict(title=item.get("title", TITLES.get(key, key)), choices=choices, first=first)


def samples(row, scene):
    pairs = row.get("details", {}).get("samples", {}).items()
    return sorted(pairs, key=lambda pair: Path(pair[0]).name != scene["first"])


def markdown(rows, scene):
    for n in scene["choices"]:
        row = next(r for r in rows if r["number"] == n)
        print(f'**{n}@{row["revision"]} {row["name"]}**', row.get("details", {}).get("cue", ""))
        pairs = samples(row, scene)
        if pairs:
            file, label = pairs[0]
            print(f'\n![{label}]({local(file).as_posix().replace(" ", "%20")})\n')
        else:
            print(f'用 figure_profiles.py preview --style {n}@{row["revision"]} --out example-{n}.png 查看参数示例。')


def thumbnail(source, width, quality):
    from PIL import Image, ImageOps
    buf = BytesIO()
    with Image.open(source, formats=["PNG", "JPEG", "WEBP"]) as image:
        image.thumbnail((width, int(width * .65)))
        ImageOps.exif_transpose(image).save(buf, "WEBP", quality=quality)
    return "data:image/webp;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def page(rows, scene, browse):
    if not scene["choices"]:
        return '<meta charset="utf-8"><p>暂无匹配的风格。可以直接绘图，或提供参考图。</p>'
    template = (HERE / "picker.html").read_text(encoding="utf-8")
    generated = {}
    for width, quality in [(930, 84), (780, 80), (640, 76), (480, 72)]:
        styles = []
        for row in rows:
            d = row.get("details", {})
            number, kind = row["number"], row["visual"]["kind"]
            featured = number in scene["choices"]
            pairs = samples(row, scene)[:3 if featured and width > 480 else 1]
            images = [dict(label=label, src=thumbnail(local(file), width if featured else min(660, width), quality))
                      for file, label in pairs]
            if not images:
                from style_preview import render
                if number not in generated:
                    generated[number] = render(row["visual"])
                images.append(dict(label="独立参数示例", src=thumbnail(BytesIO(generated[number]), width, quality)))
            styles.append(dict(number=number, revision=row["revision"], branch=kind, short=row["name"],
                               id=d.get("id", str(number)), name=d.get("name", row["name"]),
                               use=d.get("use", TITLES[kind]), cue=d.get("cue", ""), samples=images))
        data = json.dumps(dict(scene=scene, browse=browse, styles=styles), ensure_ascii=False).replace("<", "\\u003c")
        html = template.replace("<!--PICKER_DATA-->", data)
        if len(html.encode("utf-8")) < 1_000_000:
            return html
    raise ValueError("预览超过 1 MB，请使用分组画廊或 Markdown 样图。")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scene", default="all")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--browse", action="store_true")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--resolve")
    args = parser.parse_args()
    if args.resolve:
        r = resolve(args.resolve)
        d = r.get("details", {})
        print(f'{r["number"]}@{r["revision"]}', r["name"], d.get("id", ""),
              local(d["guide"]) if d.get("guide") else "")
        return
    rows = catalog()
    config = settings()
    scenes = config.get("scenes", {})
    if args.check:
        for key in scenes:
            select(rows, key, scenes)
        for kind, selector in config.get("defaults", {}).items():
            resolve(str(selector), kind)
        for row in rows:
            for file in row.get("details", {}).get("samples", {}):
                thumbnail(local(file), 32, 70)
        print(f"{len(rows)} 种风格，{len(scenes)} 类推荐。")
        return
    scene = select(rows, args.scene, scenes)
    if not args.out:
        if not scene["choices"]:
            print("暂无匹配的风格。可以直接绘图，或提供参考图。")
        return markdown(rows, scene)
    dest = args.out.resolve()
    if dest.suffix.lower() != ".html" or dest.is_relative_to(SKILL) or dest.is_relative_to(home()):
        raise ValueError("请在技能和个人库之外指定新的 .html 文件。")
    html = page(rows, scene, args.browse or args.scene == "all")
    with dest.open("x", encoding="utf-8", newline="\n") as stream:
        stream.write(html)
    print(dest.as_posix(), len(html.encode("utf-8")))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        main()
    except (ValueError, OSError, ImportError) as exc:
        sys.exit(str(exc))
