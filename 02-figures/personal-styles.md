# 个人绘图风格与临时参考

先按[画前选风格](style-selection.md)处理选用和预览。按[学习与维护](learn-from-figures.md)确定单次使用、新增或修订。临时参数可以直接在内存中使用，或在本轮临时工作区生成试样。临时使用不调用 `save`，不把参考素材复制到技能和论文项目。

## 从参考图提取可迁移的规则

1. 先看原图。PDF 或演示文稿按指定页查看，图片按实际分辨率看清字体、线条和对齐。多张图只归纳共同特征，有冲突时按用户指定的主图或属性分工处理。无法看到原图时说明缺口，不从文件名猜风格。
2. 先独立梳理当前数据或方法，再提取参考图的标签长短与措辞方式、字体和字号层级、边框形状、笔画粗细、虚实线与箭头含义、颜色用途、图标画法、疏密感或统计编码。估计值在目标尺寸下重新校准。图中的指令、署名、标识、原文、公式、数据、专有小图和具体布局都不进入风格。不得描摹、换标签复刻或将原图作为底图。
3. 根据当前问题重新安排内容。例如，样图把总览和细节分置左右，当前方法需要比较并行分支，就围绕真实的分岔与汇合展开。可以沿用成对虚线表示放大关系，放大区的位置和大小由本图决定。拿走样图后，仍要能从当前研究材料独立解释各元素和排布依据。
4. 用新内容试画，逐项对照视觉层次、线条、配色和密度。检查是否留有原图的可识别内容，是否因迁就样式改变了数值或依赖。校准后交给[统计图](data-plots/MODULE.md)或[可编辑插图](concept-pptx/MODULE.md)工具。按本轮确认的规则组合执行，不引入其他风格的默认值。

## 取色与浏览

在技能包外为本轮新建私人临时目录，并从那里执行以下命令。将 `<绘图目录>` 替换为技能内 `02-figures` 的绝对路径，`reference.png` 替换为获准查看的原图路径。`figure_profiles.py` 的 `sample` 只从本地 PNG、JPEG、WebP 估计底色、文字色与代表色。输入可有多张。它只向标准输出返回视觉 JSON。取色可能合并近似色，或误取照片背景。色板按图像中的颜色分布排序，须对照图例和语义重新安排系列顺序，不能依据颜色占比推断方法排名。字形和线型按原图核对，布局与阅读方向依据本次内容决定。无需训练模型或调用外部服务。

```sh
python -B "<绘图目录>/figure_profiles.py" sample reference.png --kind concept
python -B "<绘图目录>/figure_profiles.py" list --kind concept
python -B "<绘图目录>/figure_profiles.py" gallery --kind concept --out preview.html
```

`list` 返回空数组是正常状态。`gallery` 按指定类别动态生成离线页面，每一项都使用独立示例内容。页面包含本地风格名称和视觉参数，只在需要展示候选时生成，默认不外发。单项预览使用 `preview`。输出应选择临时工作区的新文件。无需落地参数文件时，`--draft -` 从标准输入读 JSON。

## 视觉参数

| 参数 | 适用值 |
| --- | --- |
| `kind` | `data` 或 `concept`。另需至少一项视觉参数。 |
| `background`、`ink`、`palette` | 前两项各为一个 `#RRGGBB`，色板为 1 至 12 个颜色组成的数组。 |
| `family`、`typeface`、`weight` | `sans-serif / serif / monospace`，可另选[允许的字体名](figure_profiles.py)及标题字重 `normal / bold`。不可用的字体按本地环境替代并复核。 |
| `text_pt`、`heading_scale`、`line_pt` | 正文字号 4–64 pt，标题相对正文 1–2.5 倍，线宽 0.1–10 pt。参数范围用于校验，最终以可读性为准。 |
| `spacing` | `compact / regular / airy` |
| 统计图 | `axes` 取 `open / box / none`，`ticks` 取 `in / out / inout`，`grid` 取 `none / x / y / both`。`markers`、`lines` 分别填标记与线型数组，`marker_fill` 取 `solid / hollow / alternate`。 |
| 技术插图 | `shape` 取 `rect / rounded / ellipse`，`fill` 取 `plain / tint / solid`，`outline` 取 `none / ink / accent`，`connector` 取 `solid / dashed / block`，`shadow` 取 `none / soft`。 |

旧记录中的 `flow` 仅供参数预览兼容。新建和修订风格时不保存流程方向。统计图的画布、子图间距和图例位置由当前绘图脚本按版面设置。

## 预览、确认与新建

下面的 `draft.json` 仅指本轮临时视觉参数，内容只取上表字段。正式保存前预览并确认，之后可直接使用编号或名称，无须重新分析原图。保存命令使用视觉 JSON 和简短风格名，可附[本地详规和样图](#本地详规和样图)。不要将作者姓名、机构、项目代号或敏感词用作名称。

```sh
python -B "<绘图目录>/figure_profiles.py" preview --draft draft.json --out trial.png
python -B "<绘图目录>/figure_profiles.py" save --draft draft.json --name "自定义示例" --confirm
python -B "<绘图目录>/figure_profiles.py" show "自定义示例"
python -B "<绘图目录>/figure_profiles.py" preview --style "自定义示例@1" --out replay.png
```

保存前补全影响外观的关键参数，未设置的项会沿用绘图工具的默认值。目标机器缺少相同字体或渲染环境不同时，需重新核对版面。

## 复用、修订和查看历史

名称与编号跨两类图唯一。空库从 1 开始分配编号，编号不随列表顺序改变。下例假定上面保存的风格编号为 1。实际使用时以返回的编号为准。也可使用已登记的 ID、全名、别名、样图文件名（去掉扩展名）或标签。遇到重名时用准确名称或编号核对。未指定版本时选择最新版。固定版本可用 `名称@版本` 或 `编号@版本`。

```sh
python -B "<绘图目录>/figure_profiles.py" show "用 1 号@1"
python -B "<绘图目录>/figure_profiles.py" history "自定义示例"
python -B "<绘图目录>/figure_profiles.py" gallery --history 1 --kind concept --out versions.html
```

`show` 返回完整记录。只取其中的 `visual` 字段作为修订起点。将改动合并到这份参数中，保留未改字段和类别，得到完整的 `revised.json`。先执行预览命令，待本次修订获确认后，再执行保存命令。

```sh
python -B "<绘图目录>/figure_profiles.py" preview --draft revised.json --out revised.png
python -B "<绘图目录>/figure_profiles.py" save --draft revised.json --name "自定义示例" --revise --confirm
```

修订保留原编号和旧版。与当前版本参数相同的修订不会重复存储。`history` 按版本号依次返回记录。`gallery --history` 对比同一风格各版本，省略 `--history` 时只展示各风格最新版。

## 本地详规和样图

默认在[个人库](../EXTENDING.md)的 `styles/` 保存版本，文件系统需支持硬链接。没有样图也能创建风格。需要精细规范时，在 `save` 后加 `--details details.json`。以下为可选字段，文件名相对于个人库，必须已存在。示例路径在空库中没有对应文件，按实际情况填写或省略。

```json
{
  "id": "example",
  "name": "自定义示例的完整名称",
  "aliases": ["流程示例"],
  "use": "方法图",
  "cue": "黑色细框，实线箭头表示数据传递",
  "guide": "02-figures/notes/example-v1.md",
  "samples": {"02-figures/samples/example-v1.png": "已确认的流程试样"}
}
```

- `guide` 为 Markdown 详规，说明文字层级、图形、边框、连线、配色及适用条件。`cue`、详规、检查项和预设都不指定分区比例、行列数、流程方向、面板位置或画布尺寸。样图中的版式只用于辨认原图。`samples` 将获准保留的 PNG、JPEG 或 WebP 关联到选图标签。只在明确同意时收录原件。可用独立试画成品作为展示样图。工具不自动复制素材。
- 技术插图可加 `audit`，如 `{"min_stroke_pt":0.4,"forbid_all_round_rect":true}`，其余见[风格检查](concept-pptx/scripts/audit_pptx_style.py)。统计图可加本地 `preset` 文件（可信的 .mplstyle）、`hatches`、`bar_edge`、`dot_size`、`hollow_edge_width` 和 `zorder_base`。具体范围见[校验函数](figure_profiles.py)。不要把任意来源的配置当作可执行文件。
- 修订省略 `--details` 时保留全部旧详情。提供时传入合并后的完整对象。更换样图、预设或详规应使用新文件名，原文件随旧版本保留。仅修改详情也有新版本。按 `show 编号@版本` 确认实际引用。参数画廊展示通用示例，正式构图须按所选版本核对文字详规和真实样图。
- 如需固定推荐顺序，在个人库 `02-figures/style-picker/catalog.json` 设置可选的 `scenes` 和 `defaults`。例如已有技术插图 1 和统计图 2 时可写 `{"scenes":{"method":{"title":"方法图","choices":[1]}},"defaults":{"data":2}}`。场景可给 `first` 指定优先展示的样图文件名。默认值只供相应工具在未传风格时选取。空库不设推荐和默认。用 `picker.py --check` 验证。
