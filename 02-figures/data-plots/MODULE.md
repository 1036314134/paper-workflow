# 独立实验统计图

用于比较实验或观测结果的定量图。若曲线或数值是为了解释算法步骤、运行例子或失效机理，整张图按[技术插图](../concept-pptx/MODULE.md)处理，其中的定量部分仍按真实数据画。

## 先定图种，再选风格

1. 沿用[全局要求](../MODULE.md)。按[图种要求](references/general-rules.md)确定要比较的对象、统计量、单位、尺度和图型。折线、柱状和点图可共用同一种视觉风格。
2. **正式构图或编写绘图脚本前**，按[看图选风格](../style-selection.md)确定本组图的风格。用户要求先看、比较或选择时，展示与图种相符的预览，等待明确选择。只浏览不作图。
3. 已指定风格或参考图时按指定执行。补图、更新数据、微调标签或重导时沿用原图。新图没有可用风格时按全局和图种要求绘制。临时借鉴、已保存的风格与版本选择见[个人风格指南](../personal-styles.md)。

## 画图接口

将 [scripts](scripts/) 加入当前绘图进程的导入路径。按本次选择调用 [paper_context](scripts/figure_style.py)。在同一上下文中建立映射、绘图和导出，退出后恢复 Matplotlib 设置。嵌套调用也分别应用所选风格。

- 已保存的风格用名称、编号或 `编号@版本`。仅加载该风格指定的个人库内 `.mplstyle` 及其视觉参数。缺失或跨类时先核实，不能悄悄改用另一套。
- 临时借鉴可传 `style={"kind":"data","axes":"open"}` 这类视觉字典。显式传 `style={}` 使用中性外观。两种方式均不读取个人默认风格。
- 画前已选用默认设置时，省略 `style` 或传入 `style=None`，采用配置中的统计图默认风格。未配置时使用中性外观。
- 显式传入 `style="default"` 时，优先使用名为 `default` 的统计图风格的最新版。没有同名统计图风格时才按 `style=None` 处理。若需复现旧版，可指定 `style="default@1"` 等版本。

下面的函数接收当前工程核实的数据。`series` 将方法名映射到等长的横纵坐标数组。

```python
import matplotlib.pyplot as plt
from figure_style import paper_context, series_styles, export_figure

def plot_series(series, order, xlabel, ylabel, width, height, stem, style=None):
    with paper_context(style=style):
        options = series_styles(order)
        fig, ax = plt.subplots(figsize=(width, height), layout="constrained")
        for method in order:
            if method in series:
                x, y = series[method]
                ax.plot(x, y, label=method, **options[method])
        ax.set(xlabel=xlabel, ylabel=ylabel)
        ax.legend(framealpha=1)
        export_figure(fig, stem, formats=("eps",))
        plt.close(fig)
```

宽高以英寸计。中文可指定 `language="zh"` 和已安装的 `font`。如需分类点图，`dot_styles(order, markersize=6, hollow_indices={1})` 将第二个系列画为空心，索引从 0 开始。柱图使用 `bar_styles(order)`。出现相同编码时增补视觉差异或分图。仅在所选风格要求四边框与向内刻度时调用 `enforce_full_box(fig)`，也可显式传入主次刻度长度 `major_len`、`minor_len`。

个人风格的 `details` 可指定库内相对路径 `preset`、纹理列表 `hatches`、柱边色 `bar_edge`、点大小 `dot_size`、空心轮廓宽度 `hollow_edge_width` 与系列层级基值 `zorder_base`。更新外观时保留旧版本所引用的文件。跨设备复现还需核实所用字体和渲染环境。

## 绘制和交付

- 按全篇方法顺序建立编码，按面板取子集。保留数据来源、列名和处理步骤，确保 Python / Matplotlib 脚本可复现。复用个人风格时固定版本，并说明运行所需的参数，不能把私人库打包进论文。
- `paper_context` 设置 `pdf.fonttype = 42` 和 `ps.fonttype = 42`。默认导出矢量 EPS，无需 PPTX。中英文双语稿默认共用英文实验图。按模板可增加同源 PDF，另支持 SVG、PNG。`save_eps` 按当前字体识别并修复可解析的 Type 42 字形索引，必要时依赖 fontTools 与原字体文件。传入 `preview_dir` 可用 Ghostscript 渲染 EPS 预览。
- 核对数据、点线、刻度、标记、区间与图例。检查字体替换、透明度、意外栅格化和裁边，按实际栏宽与黑白打印效果复核。[回填论文](../concept-pptx/references/paper-integration.md)后重编并查看插图所在页。修改规则或新增风格见[学习与维护](../learn-from-figures.md)。
