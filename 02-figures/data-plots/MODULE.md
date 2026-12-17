# 定量统计图

依据[通用约束](../MODULE.md)核实数据，按[参考图与个人风格](../style-selection.md)处理当前任务。只提供画图建议时不改动数据或论文。

## 用图形回答问题

| 统计问题 | 图形与核查重点 |
| --- | --- |
| 随连续变量的变化 | 用折线或点线图，保留真实间距和缺口。说明误差棒的统计含义及样本单位。 |
| 离散类别或方法比较 | 用分类点图、分组柱图。柱长表达大小时保留有意义的零点。勿用连线暗示不存在的顺序。 |
| 配对变化、区间或不确定性 | 用哑铃图、区间图或森林图。明确比较方向、估计量、置信水平和独立抽样单位。 |
| 分布、局部异质性与权衡 | 依据问题采用分布图、经验分布函数、热力图、散点或前沿。说明颜色范围、聚合规则和优化方向。 |

先固定整组方法的顺序，再在子图内取子集。保持颜色、标记、线型与方法对应。相同量纲的小图尽量共用刻度或图例，比较不同范围时明确指出。密集标记可稀疏展示，保留真实曲线和极值。避免用截断、对数转换、平滑或删点掩盖变化。检查误差棒、图例、标签和轴间距在最终版面是否可读。

## 画图接口

将 [scripts](scripts/) 加入当前绘图进程的导入路径。`style` 可为 `None`、本轮视觉字典、已保存的名称、编号或固定版本。上下文退出后恢复 Matplotlib 设置。下面的函数接收当前工程核实的数据。`series` 将方法名映射到等长的横纵坐标数组。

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
        ax.legend()
        export_figure(fig, stem, formats=("pdf",))
        plt.close(fig)
```

宽高以英寸计。`dot_styles` 与 `bar_styles` 分别适合分类点图与柱图。出现相同编码时增补视觉差异或分图。具体见[绘图与导出脚本](scripts/figure_style.py)。中文可指定 `language="zh"` 和已安装的 `font`。

按模板选择 `pdf`、`eps`、`svg`、`png`。矢量输出后检查文字与图形实际保留情况，使用 EPS 时注意透明度和字体替换。传入 `preview_dir` 可用 Ghostscript 渲染 EPS 预览。避免覆盖已有正式图，确认尺寸与可读性后再替换目标版本。
