# 原生对象与矢量导出

## 在 PowerPoint 中保留编辑能力

| 元素 | 可修改的组织方式 |
| --- | --- |
| 标题、标签、说明 | 原生文本框或形状文字，明确关闭自动适应。按[成品尺寸](layout-and-type.md)复核。 |
| 公式与上下标 | 可编辑公式或原生富文本，检查基线、上下标、数学斜体和算子。 |
| 波形、包络和几何区域 | 可整体编辑的矢量路径，避免拆成大量碎线段。 |
| 表格 | 原生表格或对齐的单元格组。 |
| 箭头与反馈线 | 原生箭头形状、连接符或单条完整路径，移动后核对端点。 |
| 密集热力图或散点簇 | 可用单个 SVG 对象并附同尺寸 PNG 回退，保留数据和生成脚本。核对导出稿采用的图层。 |
| 子步骤与独立面板 | 连同内部文字、曲线和连线按语义命名分组，跨面板的主连接符单独保留。 |

以用户手调后的 PPTX 为准，在工作副本上修改或只读导出，旧脚本不得覆盖原件。

合并多份源稿时，在最外层统一缩放、平移，保留组内坐标、媒体引用和字体关系。逐页检查组合后的位置和渲染。

## 应用视觉参数

将 `02-figures` 加到本轮 Python 导入路径。用 [concept_style.py](../../concept_style.py) 的 `node_style(style, index)` 得到颜色、字号、间距、连接、形状和方向等绘图参数。`style` 接受临时字典、名称、编号、版本或 `None`。先根据当前机制计算节点与连线。使用 python-pptx 时可直接创建单个可编辑节点。

```python
from concept_style import add_node, node_style

def add_step(slide, label, box, style=None, index=0):
    appearance = node_style(style, index)
    item = add_node(slide, label, box, style, index, heading=True)
    return item, appearance
```

`box` 是当前内容所需的左、上、宽、高，单位为点。绘制者负责根据 `background`、`flow`、`connector` 和 `gap_pt` 设置幻灯片背景、实际布局及连接符。`soft` 阴影依赖演示主题。使用其他制图工具时按同一套视觉参数构图。按前景和背景反差检查浅色底或深色底文字。

## 编辑与导出工具

以下命令在 `02-figures/concept-pptx/` 运行。连续对象使用 `分组名::成员名` 命名，再按需建立原生组合。SVG 替换、折线连接符与下标映射参数见 [native_objects.py](../scripts/native_objects.py) 的帮助。

```sh
python -B scripts/native_objects.py candidate.pptx grouped.pptx --strict
python -B scripts/native_objects.py grouped.pptx --audit-only --strict
python -B scripts/audit_pptx_style.py grouped.pptx --strict
```

[风格检查](../scripts/audit_pptx_style.py) 默认检查自动适应，提示可能多余的出处文字并统计字体、字号和字色。仅在当前要求明确时设置字号层级上限 `--max-base-tiers`、非数学字体数上限 `--max-non-math-fonts` 或可识别形状边框的最小线宽 `--min-stroke-pt`。用 `--style 名称` 或 `--draft draft.json` 可核对其中声明的节点形状、禁用阴影和显式字色。`--strict` 在检测到错误时返回非零值，警告须结合版面复核。结构检查无法判断所有遮挡、实际字体替换或连接语义，须渲染复核。

从工作副本通过可用的演示软件导出 PDF，以同一源稿为准。论文图默认用 Poppler 将单页 PDF 转为 EPS，必要时用 [Unicode 映射工具](../scripts/eps_unicode_glyphs.py) 恢复字形。后者依赖 pypdf 的内部接口，版本不兼容时须检查转换结果。

```sh
pdftops -f 1 -l 1 -eps -level3 -rasterize never figure.pdf raw.eps
python -B scripts/eps_unicode_glyphs.py figure.pdf raw.eps figure.eps
```

对照源稿和导出稿，逐页检查文字、公式、颜色及连线。将最终 EPS 转回 PDF，用 `pdfimages -list` 排查意外栅格化，用 `pdftotext` 提取文字并与 PPTX 原文核对。按实际刊印宽度查看回转后的呈现，特别检查公式和必要的位图区域。
