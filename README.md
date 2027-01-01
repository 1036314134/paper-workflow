# paper-workflow · 科研论文工作流

给支持 `SKILL.md` 的 AI 助手使用的科研技能。可以从研究材料中梳理论文主线，起草或修改指定稿件，绘制统计图和可编辑方法图，也可以管理实验、投稿和返修。

每个模块都能单独使用。**已有项目可以沿用原来的目录、稿件语言和投稿模板。** 只想改一段文字或画一张图时，无需建仓、配置远端或启用其他模块。

**通用规范随技能一起提供。** 从[规划](00-planning/paper-planning.md)、[写作](01-writing/MODULE.md)、[绘图](02-figures/MODULE.md)到[定稿](04-typesetting/MODULE.md)，每项通用做法只维护一份。Git 忽略的 `library/` 保存个人学习成果，例如自己建立的论文风格、绘图风格、词条和授权收录的参考资料。空库可直接使用。

## 快速开始

将仓库克隆到助手的技能目录下，保留 `paper-workflow` 文件夹及其内部结构。如果已有同名技能，请使用独立的测试目录，避免覆盖。以下命令从技能目录执行。

```sh
git clone https://github.com/1036314134/paper-workflow.git
cd paper-workflow
```

刷新宿主的技能列表，选中 `paper-workflow`。也可以直接让能读取本地文件的助手按 [SKILL.md](SKILL.md) 工作。第一次试用可以从一项只读任务开始。

> 请用 paper-workflow 阅读我提供的引言和实验表，指出哪些结论已有数据支持，哪些还缺证据。先给修改建议，保留原稿。

文字任务只需要助手能读取相关材料。调用绘图、检查和归档脚本时，宿主还需具备本地命令执行能力。完整工具集建议使用 Python 3.13。

## 建立自己的写作要求

初次使用就能查阅[通用写作要求](01-writing/references/general-writing.md)、[贡献与证据](01-writing/references/contribution-narrative.md)、[中文表达](01-writing/references/chinese-writing.md)、[英文表达](01-writing/references/english-writing.md)及[各章节写法](01-writing/MODULE.md)。按稿件和模板选择相关内容。专利交底另有[体裁与附图要求](01-writing/references/patent-disclosure.md)。

个人补充要求、具体论文风格和术语表初始为空。可用自然语言逐步建立规则，无需修改技能文件。个人全局要求可跨论文使用，具体风格只在选用它时生效。两者都能限定语种和章节。每次写作最多选一个论文风格，选定后合并适用的个人全局要求。

| 用途 | 请求示例 |
| --- | --- |
| 新增全局要求 | 把我刚才对术语首次出现时的要求加入全局，仅用于英文稿。 |
| 创建风格 | 新建“项目简报”风格，把我给出的段落组织要求加入这个风格。 |
| 从一篇论文学习 | 提炼这篇论文引言中的写作方法，说明依据，合并到“项目简报”的中文引言。 |
| 从多轮改稿学习 | 我明确认可某版后，结合中文批注和对话，把认可的写法合并到这篇稿已选的个人风格。 |
| 只借鉴本次 | 分析这两篇论文的异同，参考其中一篇改写讨论部分。这次不保存。 |
| 查看及更新 | 列出写“项目简报”中文引言时生效的要求，分别标明全局和本风格的内容。把其中有关例子的要求改为我给出的新版本。 |

长期要求没有指明范围时，助手会先询问加入全局还是某个具体风格，收到答复后再写入。单篇范文即可学习。助手依据实际可读的段落提炼适用条件与写法，合并重复项，核对冲突，默认仅保存抽象写法。

可以在本机 `private/revision-learning.md` 记录用户明确选择的[多轮改稿学习方式](01-writing/references/learn-from-papers.md#从多轮改稿学习)。启用后，助手在改稿对话中收到明确认可时处理对应部分，结合用户的理由归纳如何写、为何这样写。可随时要求本次只改稿、暂停或调整约定。未启用时，普通改稿和认可稿件均不自动保存偏好。

[个人库指南](01-writing/references/learn-from-papers.md)说明如何预览、保存和查询。脚本用 `kind` 表示自定义论文风格，`*` 表示全局。可选的 `--style` 用于点名调用另一组偏好。以下只读查询仅列出个人库内容。若有 `guide`，在当前个人库中打开该路径。通用写作要求直接从上方指南读取。

```sh
python -B 01-writing/scripts/writing_styles.py catalog
python -B 01-writing/scripts/writing_styles.py list
python -B 01-writing/scripts/writing_styles.py resolve --language zh --section introduction --kind "项目简报"
```

## 建立自己的术语红黑榜

首次查询返回空列表。用户可添加需要检查的用词、推荐表达、适用理由和豁免短语，选择严格禁用、语境复核或风格建议。也可以指定单篇稿件的独立词表。词表和写作要求分别维护，不会把范文用词自动设为禁用词。

> 把我提供的中英文术语对加入个人词表。原译法需要语境复核，列出推荐译法并保留我指定的专名例外。用这份词表检查当前稿件。

```sh
python -B 01-writing/scripts/terminology_banlist.py list --json
```

[术语指南](01-writing/references/terminology-banlist.md)包含新增、修改、删除、豁免和扫描方法。扫描器仅报告候选位置，不改写原稿。没有活动规则时仅核对可提取的文字。

## 科研绘图

[绘图流程](02-figures/MODULE.md)分为三层。公开版提供前两层要求和第三层的学习、预览与选用工具。初始风格库为空，不附带预置风格或参考图库。

| 层级 | 用途 |
| --- | --- |
| 全局要求 | 忠实呈现研究内容，在成品尺寸下检查，保留可编辑或可复现的来源。 |
| 图种要求 | [13 类技术插图](02-figures/concept-pptx/references/figure-types.md)明确机制、依赖与证据。[10 类统计图](02-figures/data-plots/references/general-rules.md)明确比较对象、尺度、区间与读数。 |
| 风格要求 | 采用当前参考图、同系列原图或用户保存的个人风格。针对本次任务可以只调整一个细节。 |

### 直接绘图

> 根据这份 CSV 画三种方法的误差曲线。用线型和标记区分方法，按单栏宽度检查文字和图例。

空库可以直接绘制。[实验统计图](02-figures/data-plots/MODULE.md)默认交付 Python 脚本和矢量 EPS，[技术插图](02-figures/concept-pptx/MODULE.md)默认交付可编辑 PPTX 和同源 EPS。按实际委托和模板调整输出格式。

### 画前预览与临时参考

> 先展示我保存的方法图风格，等我选好再画。沿用所选风格，只借鉴这张参考图的箭头。

[画前选风格](02-figures/style-selection.md)可用 PNG 预览或离线页面对比候选。回复名称、编号或 `编号@版本` 即可选用。没有已保存的风格时，也可以提供参考图试画。临时借鉴只影响本次绘图，不会自动保存。

### 学习、新建与修订

> 从这两张参考图中归纳共同风格，用独立内容预览。我确认后，保存为“我的流程图”。

> 只修改“我的流程图”的节点间距，保留其他设置。先给我看新旧效果，确认后保存新版。

[学习流程](02-figures/learn-from-figures.md)区分所有图、某个图种和某一风格的要求。脚本可从 PNG、JPEG、WebP 估计颜色。参考图主要用来学习标签写法、字形、边框、线条、配色和图形表达。每张图根据当前内容和版面独立构图，选用风格不会固定分区比例、排列方向或面板数量。

选图器优先显示已登记样图，缺少样图时用独立示例。保存后可按名称或编号使用最新版，按固定版本复现旧图。查看[个人风格参数与命令](02-figures/personal-styles.md)了解取色、预览、保存及历史版本对比。

## 从研究证据到投稿

| 任务 | 核查内容 |
| --- | --- |
| [文献检索与创新性评估](07-literature/MODULE.md) | 去重、追踪预印本与正式版本、检索最接近的工作和反例，逐条核对引用键、出处与原文证据。 |
| [改稿与双语比对](01-writing/references/verification.md) | 比对数字、限定条件、术语、TeX 交叉引用、引文和章节，定位需要复核的位置。 |
| [统计解释与复算](05-experiments/references/result-checks.md) | 从 CSV 或 JSON 复算已登记的结果，核查正文、图表与结论是否使用同一口径。 |
| [图件检查与来源追溯](02-figures/verification.md) | 检查对比度、灰度可辨性、文件属性，追踪输入、脚本与导出物的变化。 |
| [多角度审稿](06-review/MODULE.md)与[逐项回复](06-review/rebuttal.md) | 分别找出支持与反对主张的证据，核对每个问题、回复片段、承诺和实际改动。 |
| [投稿规范](04-typesetting/references/venue-check.md) | 依据会刊、年份、阶段与正式要求核对图件、版面、匿名和材料范围。 |

检查工具按输入范围离线运行。检索和版本确认需要可访问的来源。数值相符、文本命中和文件检查通过都不能单独证明主张成立，须结合原文和研究条件判断。

## 其他常用任务

| 任务 | 可以这样问 |
| --- | --- |
| [规划论文](00-planning/MODULE.md) | 根据已有材料拟一份提纲，把每项贡献和对应证据配起来。 |
| [写作与翻译](01-writing/MODULE.md) | 润色英文方法章节，保留符号、适用条件和结论范围。 |
| [维护术语](01-writing/references/terminology-banlist.md) | 把这个译法加入个人词表，检查当前稿件并列出需要复核的句子。 |
| [管理投稿与返修](03-workspace/MODULE.md) | 核对送审版本和当前修订稿，按审稿人整理回复。 |
| [检查排版](04-typesetting/MODULE.md) | 只检查正文页数上限、表格溢出和图题遮挡。 |
| [设计与监督实验](05-experiments/MODULE.md) | 检查对照是否公平，指出可能导致评估偏差的地方。 |
| [GPU 资源调度](05-experiments/gpu-scheduler/SKILL.md) | 根据历史显存峰值安排两组实验，能并行就并行，资源不足时排队。 |
| [模拟审稿](06-review/MODULE.md) | 从审稿人的角度指出最影响论文结论的三个问题，并标注依据。 |

## 跨项目调度 GPU 实验

实验模块已接入独立技能 `gpu-scheduler`。需要单独调用时，将 `05-experiments/gpu-scheduler` 目录链接或复制到宿主技能目录下的 `gpu-scheduler`，刷新技能列表。两种入口使用同一用户的本机队列。支持 Windows 和 Linux 上由 `nvidia-smi` 识别的单卡任务。运行前按[使用说明](05-experiments/gpu-scheduler/references/usage.md)预估和申请资源。已启动或绕过入口的程序不会被接管。

## 自动提交与推送

可以直接委托助手“以后每次完成论文项目修改并检查通过后，自动 commit 和 push 到当前分支的上游”。助手按[任务收尾与 Git 授权](03-workspace/MODULE.md#任务收尾与-git-授权)记录和执行长期委托，无需每次提醒。单次可说“这次不推送”或“只改文件”，也可撤回长期委托。只提交本轮可隔离的改动，推送后核验远端提交号。

长期委托保存在本机技能目录的 `private/git-authorization.md`，不随公开仓库分发。全新安装不预授权 Git 操作。执行时机是助手完成受托任务并核验交付物后，手工编辑文件不会触发推送。

## 可选的投稿工作区

已有目录可以继续使用。需要跨投稿管理时，可采用[研究主仓与复现代码仓](03-workspace/MODULE.md)模板。每次投稿在 `papers/<venue>/` 维护一份 `main.tex`，使用该稿件的语言。补充稿、审稿意见、回复、海报和实际投稿原件按需管理。

**论文项目改名**默认按[仓库部署策略](03-workspace/references/project-rename.md)先询问，等你选定范围后再开始。可只改本地目录和工作区名称，也可同步 GitHub 仓库、当前稿件与图件，或继续改代码包。通常只备份将改动且无法从 Git 还原的内容，实验数据留在原处。

- 初始化时，投稿目录名 `<venue>` 和 PDF 前缀各用 1 至 100 个字符，以英文字母或数字开头，其余可用英文字母、数字、点、下划线或连字符。避免连续的点、末尾的点、`.lock` 后缀和系统保留名。例如，目录用 `papers/VenueA/`，前缀用 `Study_VenueA`。
- 编译后运行 [PDF 归档工具](03-workspace/references/paper-commit.md)。`--prefix` 与当前投稿配置保持一致，`--pdf` 只接收该投稿 `working/latex_build/` 下的一份 PDF。先核实主仓根目录或投稿目录中已由 Git 跟踪的 `.gitignore` 覆盖构建和归档文件。
- 先预览，再按需加 `--apply`。当前版本命名为 `<Prefix>_YYYYMMDD_vN.pdf`，历史版本保存在 `backups/`。

**已有项目升级时**，先在副本中核对文件名、构建命令、归档与恢复入口。工具不会自动转换旧项目。非标准稿件先确认归属，保留现有原件及生成它们的工具。不要直接在旧目录重新初始化。

## 本地配置与隐私

个人目录默认为本仓库的 `library/`。可用 `PAPER_WORKFLOW_HOME` 指定外部目录的绝对路径。升级前请备份原库，核对旧版同名规范中的个人增补，详见[从旧版升级](EXTENDING.md#从旧版升级)。保存绘图风格需要支持硬链接的本地文件系统。首次使用无需创建配置文件。

| 位置 | 内容 |
| --- | --- |
| `styles/` | 确认保存的风格、编号、版本、视觉参数与可选详规和样图索引 |
| `terminology.md` | 个人术语、建议译法和豁免规则，首次添加时创建 |
| `writing-styles.json` | 个人新增的全局和具体风格短规则 |
| `01-writing/styles/<kind>/MODULE.md` | 个人论文风格详规，和短规则共用同一风格名 |
| `02-figures/` | 个人图种补充、风格详规、预设、样图与场景推荐 |

请单独备份个人库。对外分享使用干净克隆或 `git archive`，勿直接打包整个本地目录。使用同一个人目录的安装会共享已有设置。需要隔离时分别指定不同目录。扫描显示 `active_rules=0` 时，只检查了文本提取情况。风格名、预览、绘图脚本、稿件和运行记录仍可能含有研究信息，请将草稿与图库预览保存在包外的私人目录。共享前检查实际文件和宿主的数据处理设置。更多用法见[定制与扩展](EXTENDING.md)。

## 按需准备依赖

| 使用场景 | 所需工具 |
| --- | --- |
| 写作规则与绘图风格的查询和保存、PPTX 原生对象处理和结构检查 | Python 标准库 |
| 取色、统计图、预览和候选图库 | Pillow 9.1+、Matplotlib 3.6+，部分 EPS 字形检查使用 fontTools |
| 创建可编辑的 PowerPoint 节点 | python-pptx |
| PDF 版面检查、矢量转换与预览 | 按需使用 Poppler、Ghostscript、pypdf。字形恢复脚本依赖 pypdf 内部接口 |
| 可选的投稿工作区模板 | Git、Python、requests。按项目准备 TeX 工具链，旧版归档可能需要 zstd |

## 本地验证

在仓库根目录执行需要的检查。绘图测试使用合成参考图，工作区测试使用临时项目。部分测试依赖外部工具，请同时查看跳过项。

```sh
python -B 02-figures/figure_profiles.py list
python -B 02-figures/test_figure_profiles.py
python -B 02-figures/style-picker/picker.py --check
python -B 02-figures/data-plots/scripts/test_figure_style.py
python -B 02-figures/scripts/test_check_figure.py
python -B 01-writing/scripts/test_check_revision.py
python -B 07-literature/scripts/test_check_citations.py
python -B 05-experiments/scripts/test_check_results.py
python -B -m unittest discover -s 05-experiments/gpu-scheduler/scripts
python -B 06-review/scripts/test_check_rebuttal.py
python -B tests/test_learning.py
python -B 02-figures/concept-pptx/scripts/tests_native_objects.py
python -B 01-writing/scripts/test_writing_styles.py
python -B 01-writing/scripts/test_terminology_banlist.py
python -B 03-workspace/scripts/test_workflow_suite.py
python -B 04-typesetting/scripts/test_check_pdf_layout.py
```

首次查询风格时返回 `[]` 属于正常结果。迁移、远端附件备份和对外发布不在日常 Git 委托范围内。

## 许可证

本版本代码与文档采用 [CC BY-NC 4.0 署名—非商业性使用 4.0 国际许可协议](LICENSE)。使用时请按[许可条款](https://creativecommons.org/licenses/by-nc/4.0/deed.zh-hans)署名、附协议链接并标明改动，限非商业使用。第三方依赖、论文、参考图和数据遵循各自的使用条件。
