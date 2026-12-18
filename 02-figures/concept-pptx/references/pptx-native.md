# 原生对象与矢量导出

## 在 PowerPoint 中保留编辑能力

| 元素 | 可修改的组织方式 |
| --- | --- |
| 标题、标签、说明 | 使用原生文本框或形状文字（`p:sp`、`p:txBody`），以 `a:noAutofit` 关闭自动适应，避免缩字和栅格化。按[成品尺寸](layout-and-type.md)复核。 |
| 公式与上下标 | 使用可编辑公式，或按属性拆分原生富文本段。检查基线、上下标、数学斜体、正体算子和语义缩写，避免用截图代替公式。 |
| 波形、包络和几何区域 | 使用能整体编辑的矢量路径（`a:custGeom/a:pathLst`），避免把连续曲线拆成大量碎线段。 |
| 表格 | 使用原生表格（`p:graphicFrame` 中的 `a:tbl`）或对齐的单元格组。 |
| 跨阶段箭头 | 用完整的原生箭头形状（如 `rightArrow`、`downArrow`）或闭合矢量多边形，避免分开拼接线段和箭头。 |
| 长距离反馈线与汇总线 | 使用单个原生连接符（`p:cxnSp`）或完整正交路径，移动节点后核对端点和方向。 |
| 密集热力图或散点簇 | 可嵌入单个 SVG 对象（`asvg:svgBlip`）并附同尺寸 PNG 回退，保留数据和生成脚本。核对导出稿采用的图层。 |
| 子步骤与独立面板 | 将面板框、内部文字、曲线和连线按语义命名分组（`p:grpSp`），跨面板的主连接符单独保留。 |

以用户手调后的 PPTX 为准。将正式原图复制到独立工作目录，在副本上修改或只读导出，旧脚本不得覆盖原件。只重新导出时核对原图的 SHA-256 与修改时间保持不变。

合并多份源稿时，先统一画布尺寸，再对源页最外层对象作等比缩放和居中平移，保持组内局部坐标不变。核对原生组、媒体引用、关系文件与字体定义，逐页检查合并后的位置和渲染。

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

## 原生分组与对象映射

以下命令以 `02-figures/concept-pptx/` 为基准，输入输出替换为本轮工作目录的实际路径。同一组对象在图层顺序中应当连续，使用 `分组名::成员名` 命名。[原生对象工具](../scripts/native_objects.py)建立恒等坐标变换（`off == chOff`、`ext == chExt`）的组合，保留子对象坐标与文字。若成员被其他对象隔开，先核对遮挡关系，避免分组改变叠放顺序。

```sh
python -B scripts/native_objects.py candidate.pptx grouped.pptx --strict --audit-json grouped.audit.json
python -B scripts/native_objects.py grouped.pptx --audit-only --strict
```

封装时按需要选用以下映射，选择器应能匹配实际对象。详细格式见 `python -B scripts/native_objects.py --help`。封装遇到结构错误时拒绝写出，`--audit-only --strict` 检出错误时返回 2。

- **嵌入 SVG。** 先放同比例 PNG 占位，用 `--svg-map svg-map.json` 注入 SVG、建立媒体关系并更新内容类型。例 `{"heatmap":"heatmap.svg"}` 中的路径相对于映射文件，原图仍有 PNG 回退。
- **正交连线。** 用 `--route-map routes.json` 指定 3–6 个顶点，生成单个 `bentConnector2` 至 `bentConnector5`。例 `{"feedback":{"points":[[10,20],[40,20],[40,60]]}}` 的相邻点横向或纵向对齐，默认单位为 96 DPI 像素。
- **简单下标。** 用 `--subscript-map subscripts.json` 处理单一文本段中的完整标记。例 `{"Qbest":{"base":"Q","subscript":"best"}}` 保持原字符不变。已拆到多个文本段的标记在源稿中排版。

## 风格检查

运行 `python -B scripts/audit_pptx_style.py grouped.pptx --strict`。[风格检查工具](../scripts/audit_pptx_style.py)默认检查自动适应，提示可能多余的出处文字并统计字体、字号和字色。已登记的风格可追加 `--style "名称@版本"` 或指定编号。临时参数用 `--draft draft.json` 或 `--draft -` 从文件或标准输入读取。两者都按已声明的节点形状、禁用阴影和显式字色检查。未选风格及临时草稿不继承个人库的额外限制。

已保存的风格可在 `details.audit` 中按需声明下列要求。只对选中版本生效，命令行显式数值优先，不改动风格记录。

| 字段 | 核对方式 |
| --- | --- |
| `max_base_tiers`、`max_non_math_fonts`、`min_stroke_pt` | 限制非上下标文字的字号层数、非数学字体族数量和可解析形状边框的最小磅值。可分别用 `--max-base-tiers`、`--max-non-math-fonts`、`--min-stroke-pt` 指定。 |
| `max_round_rect_ratio`、`forbid_all_round_rect` | 用 `roundRect` 数量除以直角 `rect` 数量，分母至少为 1。比例上限取 0 至 1，值为 1 时不限制。明确禁用全部圆角矩形时优先执行禁令。 |
| `allowed_inks`、`forbidden_fonts` | 允许的文字颜色列表使用六位十六进制 RGB，可带 `#`。禁用字体列表按字体名匹配。空列表不增加限制。 |

`--strict` 遇到自动适应错误时返回非零值，风格偏差仅作警告。字号、线宽和颜色统计基于可解析的源对象，须按实际裁切和缩印比例判断。历史样图出现警告时按当前目标校准新图，保留参考原件。实际字体替换、字号继承、图层遮挡和连接语义仍须渲染复核。

## 同源导出与往返验证

先导出单页矢量 PDF。Windows 上有 PowerPoint 时优先用其原生导出，可通过 COM 以只读、无窗口方式打开工作副本，调用 `SaveAs(..., 32)`（`ppSaveAsPDF`）。没有 PowerPoint 时使用可用的演示软件，或项目已有且能处理当前对象的 DrawingML 转 ReportLab 渲染器。核实字体是否一致，重点检查主题色亮度变换（`schemeClr`、`lumMod`、`lumOff`）、局部圆角（如 `round2SameRect`）、公式与原生表格。不同渲染器可能产生差异，须逐项对照。

论文图默认用 Poppler 将单页 PDF 转为 Level 3 EPS。对需要恢复字形映射的图，使用[Unicode 映射工具](../scripts/eps_unicode_glyphs.py)。它依据原 PDF 第一页的字体资源处理可识别的 `pdfMakeFont16L3` 复合字体和单字节 Type 42 字体，包括部分数学斜体代理对和 `/cXX` 字形名称。脚本依赖 pypdf 的内部接口和原 PDF 的字符映射，无法保证恢复全部字形。多页稿件逐图导出单页 PDF 后分别处理。

```sh
pdftops -f 1 -l 1 -eps -level3 -rasterize never figure.pdf raw.eps
python -B scripts/eps_unicode_glyphs.py figure.pdf raw.eps figure.eps
```

将最终 EPS 转回 PDF，并与第一次导出的 PDF 和 PPTX 源稿对照。下例使用 Windows 的 Ghostscript，其他环境按实际安装替换可执行文件名。在工作目录下使用新的输出文件名。

```sh
gswin64c -dBATCH -dNOPAUSE -sDEVICE=pdfwrite -dEPSCrop -sOutputFile=roundtrip.pdf figure.eps
pdfimages -list figure.pdf
pdfimages -list roundtrip.pdf
pdftotext -enc UTF-8 roundtrip.pdf -
pdftoppm -r 220 -png roundtrip.pdf preview
```

1. 检查两次 PDF 中的图像清单。对照源稿定位保留的照片或界面截图，排查非预期的栅格区域，特别是 SVG 的 PNG 回退层。
2. 将提取的文字与 PPTX 的 `<a:t>` 文本及原公式对照，核实标题、希腊字母、数学斜体、运算符、上下标与帽号。NFKC 归一化可辅助排查编码差异，但可能消除字形区别，仍须检查原字符和渲染结果。
3. 按实际刊印宽度查看预览，核对颜色、线条、端点、裁切和文字位置。按[成品核对](../../verification.md)复查尺寸、对比度与来源。需要[回填论文](paper-integration.md)时继续检查编译后的实际页面。
