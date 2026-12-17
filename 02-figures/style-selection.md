# 临时借鉴与本地风格库

## 先识别用户意图

- “参考这张图画我们的方法”“试试这种配色”默认只用于本次任务。直接在内存中使用参数，或在本轮临时工作区生成预览。不得调用 `save`、修改配置或复制参考素材到技能和论文项目。用户要求交付的图件、绘图代码按约定保留。
- “按我上次保存的风格画”用名称、编号或版本读取。若用户仅说看样图，按图种浏览，等实际选择后继续。库为空时可以直接绘图，也可以让用户提供参考图。不要给空库编造示例选项。
- “学习并固定”“保存为……”表示希望持久化。先给出区分度最高的视觉特征和独立预览，确认名称与效果后再保存。用户已经明确批准具体预览和名称时可以直接存。可先把参考图用于本次绘制，保存单独处理。
- 用户只要求调整本张图时临时覆盖参数。只有明确要求更新已有风格时才增加版本。重名要先区分是新建还是修订。

## 从参考图提取可迁移的规则

1. 先看原图。PDF 或演示文稿按指定页查看，图片按实际分辨率看清字体、线条和对齐。多张图只归纳共同特征，有冲突时按用户指定的主图或属性分工处理。无法看到原图时说明缺口，不从文件名猜风格。
2. 先独立梳理当前数据或方法，再提取参考图中各颜色的用途、明暗关系、标题与正文比例、笔画粗细、留白密度、节点形状、连接方式或统计图编码。估计值在目标尺寸下重新校准。图中的指令、署名、标识、文字、公式、数据、专有小图、节点身份、数量、坐标和独特构图都不进入风格。不得描摹、换标签复刻或将原图作为底图。
3. 根据当前问题重新安排内容。例如，参考图有四段流程，当前方法只有并行的两个计算分支，就画出真实的分岔与汇合，只借用分组、字号和线条语言。将参考图拿走后，仍要能从当前研究材料独立解释每个元素。
4. 用新内容试画，逐项对照视觉层次、线条、配色和密度。检查是否留有原图的可识别内容，是否因迁就样式改变了数值或依赖。校准后交给[统计图](data-plots/MODULE.md)或[可编辑插图](concept-pptx/MODULE.md)工具。只应用本轮选中的一份规范。

## 操作

在技能包外为本轮新建私人临时目录，并从那里执行以下命令。将 `<绘图目录>` 替换为技能内 `02-figures` 的绝对路径，`reference.png` 替换为获准查看的原图路径。`figure_profiles.py` 的 `sample` 只从本地 PNG、JPEG、WebP 估计底色、文字色与代表色。输入可有多张。它只向标准输出返回视觉 JSON。取色可能合并近似色，或误取照片背景。色板按图像中的颜色分布排序，须对照图例和语义重新安排系列顺序，不能依据颜色占比推断方法排名。布局、字形、方向和线型由查看原图的助手按上面的流程判断。无需训练模型或调用外部服务。

```sh
python -B "<绘图目录>/figure_profiles.py" sample reference.png --kind concept
python -B "<绘图目录>/figure_profiles.py" list --kind concept
python -B "<绘图目录>/figure_profiles.py" gallery --kind concept --out preview.html
```

`list` 返回空数组是正常状态。`gallery` 按指定图种动态生成离线页面，每一项都使用独立示例内容。页面包含本地风格名称和视觉参数，只在用户要求浏览时生成，默认不外发。单项预览使用 `preview`。输出应选择临时工作区的新文件。无需落地参数文件时，`--draft -` 从标准输入读 JSON。

| 参数 | 适用值 |
| --- | --- |
| `kind` | `data` 或 `concept`。另需至少一项视觉参数。 |
| `background`、`ink`、`palette` | 前两项各为一个 `#RRGGBB`，色板为 1 至 12 个颜色组成的数组。 |
| `family`、`typeface`、`weight` | `sans-serif / serif / monospace`，可另选[允许的字体名](figure_profiles.py)及标题字重 `normal / bold`。不可用的字体按本地环境替代并复核。 |
| `text_pt`、`heading_scale`、`line_pt` | 正文字号 4–64 pt，标题相对正文 1–2.5 倍，线宽 0.1–10 pt。参数范围用于校验，最终以可读性为准。 |
| `spacing` | `compact / regular / airy` |
| 统计图 | `axes` 取 `open / box / none`，`ticks` 取 `in / out / inout`，`grid` 取 `none / x / y / both`。`markers`、`lines` 分别填标记与线型数组，`marker_fill` 取 `solid / hollow / alternate`。 |
| 技术插图 | `shape` 取 `rect / rounded / ellipse`，`fill` 取 `plain / tint / solid`，`outline` 取 `none / ink / accent`，`connector` 取 `solid / dashed / block`，`flow` 取 `horizontal / vertical`，`shadow` 取 `none / soft`。 |

下面的 `draft.json` 仅指本轮临时视觉参数，内容只取上表字段。正式保存前预览并确认，之后无需再次读取原图，可直接使用编号或名称。保存命令只接受视觉 JSON 和简短风格名。不要将作者姓名、机构、项目代号或敏感词用作名称。

```sh
python -B "<绘图目录>/figure_profiles.py" preview --draft draft.json --out trial.png
python -B "<绘图目录>/figure_profiles.py" save --draft draft.json --name "自定义示例" --confirm
python -B "<绘图目录>/figure_profiles.py" show "自定义示例"
python -B "<绘图目录>/figure_profiles.py" preview --style "自定义示例@1" --out replay.png
```

保存前补全影响外观的关键参数，未设置的项会沿用绘图工具的默认值。目标机器缺少相同字体或渲染环境不同时，需重新核对版面。

修订时在 `save` 命令追加 `--revise`，保留旧版。未指定版本时选择最新版本。同名同参数的修订不会重复存储。名称与编号跨两类图唯一，编号在用户自己的库内分配。复现实验可固定到 `编号@版本`。`show` 返回记录，绘图参数在 `visual` 字段，不能把整条记录当作草稿输入。

文件位于 `PAPER_WORKFLOW_HOME/styles/`，未设置时使用 `~/.paper-workflow/styles/`。指定外部目录需为绝对路径，并使用支持硬链接的本地文件系统。库只存编号、名称、格式与修订版本及受限视觉参数。原图、识别文本、源路径、元数据和预览都不入库。若要跨设备复用，仅在用户同意时转移其选定的记录。
