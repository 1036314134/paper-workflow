# 方法、示例与可编辑技术插图

阅读[通用约束](../MODULE.md)。涉及视觉参考时遵循[临时借鉴与本地风格库](../style-selection.md)。

## 构图与标注

- 方法图先梳理当前输入、关键变换、条件分支、循环和输出。用空间和局部细节突出贡献，区分方法机制、实验步骤和部署环境。用带方向的线表示实际依赖，用邻近和对齐表示归属。
- 解释失败案例时尽可能共用输入、范围、单位与参照物。说明数据来源和观察条件，把差异定位到实际位置。机制示例可以简化，简化处不能改变算法结论。
- 先测量文本再定容器。按纸面字号分层，同级对象对齐，给标注留出间距。长句优先精炼、换行或调整容器。避免用自动缩字掩盖溢出。需要多种文字系统时选择覆盖相应字符的字体，确认上下标、斜体变量和正体算符。
- 反馈连线沿外围布置，明示箭头端点，避免穿过正文。用足够的对比区分相邻区域。视觉风格由当前参考或内容决定，模板、图意与可读性优先。

## 在 PowerPoint 中保留编辑能力

文字用原生文本框或形状，公式用可编辑公式或富文本。表格、路径、连接符与面板保留语义分组。密集区域可单独嵌入矢量对象，保留原数据与绘图脚本。用户手调后的 PPTX 是后续修改与导出的依据，旧脚本不得覆盖。

将 `02-figures` 加到本轮 Python 导入路径。用 [concept_style.py](../concept_style.py) 的 `node_style(style, index)` 得到颜色、字号、间距、连接、形状和方向等绘图参数。`style` 接受临时字典、名称、编号、版本或 `None`。先根据当前机制计算节点与连线。使用 python-pptx 时可直接创建单个可编辑节点：

```python
from concept_style import add_node, node_style

def add_step(slide, label, box, style=None, index=0):
    appearance = node_style(style, index)
    item = add_node(slide, label, box, style, index, heading=True)
    return item, appearance
```

`box` 是当前内容所需的左、上、宽、高，单位为点。绘制者负责根据 `background`、`flow`、`connector` 和 `gap_pt` 设置幻灯片背景、实际布局及连接符。`soft` 阴影依赖演示主题。使用其他制图工具时按同一套视觉参数构图。按前景和背景反差检查浅色底或深色底文字。

## 编辑与导出工具

以下在本目录运行。连续对象使用 `分组名::成员名` 命名，再按需建立原生组合。SVG 替换、折线连接符与下标映射参数见 [native_objects.py](scripts/native_objects.py) 的帮助。

```sh
python -B scripts/native_objects.py candidate.pptx grouped.pptx --strict
python -B scripts/native_objects.py grouped.pptx --audit-only --strict
python -B scripts/audit_pptx_style.py grouped.pptx --strict
```

[风格检查](scripts/audit_pptx_style.py) 默认检查自动缩字、字体、字号层次和过细线条。附加 `--style 名称` 或 `--draft draft.json` 可对照所选节点形状、阴影和显式字色。`--strict` 在检测到错误时返回非零值，警告须结合版面复核。结构检查无法判断所有遮挡、实际字体替换或连接语义，须渲染复核。

需要同步矢量稿时，从工作副本通过可用的演示软件导出 PDF，以同一源稿为准。要求 EPS 时可用 Poppler 将单页 PDF 转为 EPS，必要时用 [Unicode 映射工具](scripts/eps_unicode_glyphs.py) 恢复字形。后者依赖 pypdf 的内部接口，版本不兼容时须检查转换结果。

```sh
pdftops -f 1 -l 1 -eps -level3 -rasterize never figure.pdf raw.eps
python -B scripts/eps_unicode_glyphs.py figure.pdf raw.eps figure.eps
```

对照源稿和导出稿，逐页检查文字、公式、颜色及连线。可用 `pdfimages -list` 查找意外栅格化，`pdftotext` 检查文本层，另以实际绘图宽度查看最终呈现。
