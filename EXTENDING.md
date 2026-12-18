# 定制与扩展

## 通用规范与个人库

技能目录维护一份完整的通用规范。从 [SKILL.md](SKILL.md) 进入相应模块即可查阅。改进通用方法时，在该模块的原文中修订。学习个人要求时，只在个人库中记录新增的规则、某种风格的独立写法、术语或相关素材。无需复制模块、通用指南或操作说明。项目专用的归档、排版目标和运行参数遵循该项目的约定。

默认使用技能根的 `library/`，由 [.gitignore](.gitignore) 排除。运行 `python -B library_paths.py` 可查看当前路径。只有明确指定 `PAPER_WORKFLOW_HOME` 时才改用该绝对目录，外部目录需位于技能和 Git 仓库之外。每次只读写一个库，不搜索其他安装。空库可直接使用，查询不创建目录。

| 库内位置 | 如何读取与更新 |
| --- | --- |
| `writing-styles.json` | 用[写作工具](01-writing/references/learn-from-papers.md)保存全局或特定风格的新增规则，可按语言和章节限定。长期归属不明确时先问，等答复再保存。 |
| `01-writing/styles/<kind>/MODULE.md` | 某种论文风格的独立写法与例外，可链接该风格专用的材料。可选的 `01-writing/styles/index.md` 说明已有风格的适用条件。每次最多选一种。 |
| `terminology.md` | [个人词表](01-writing/references/terminology-banlist.md)独立增删、查询和扫描。 |
| `styles/<编号>-<修订>.json` | [绘图记录](02-figures/personal-styles.md)含参数及可选的别名、详规和样图索引。同一编号可修订、预览和回查版本。 |
| `02-figures/` | [绘图学习](02-figures/learn-from-figures.md)可在 `notes.md` 记录个人新增的全局或图种要求。保留经同意收录的样图、风格详规、预设和可选的 `style-picker/catalog.json` 场景推荐。 |

## 从旧版升级

1. 先单独备份原库。如需沿用 `~/.paper-workflow/`，可用 `PAPER_WORKFLOW_HOME` 指向它。若两个库均有数据，先比对规则范围、术语编号、风格名和修订史，再按上表导入差异。不要以同名文件覆盖另一份记录。
2. 旧版的 `preferences.md`、规划、排版以及 `01-writing/references/` 下的同名规范不再自动叠加。对照公开模块，只迁移自己新增的要求。先确认归属，保留原始资料、个人例外和既有的独立风格。词表保留表格起止标记、表头、词条及豁免字段。旧文件不会由查询脚本自动改写。
3. `guide`、`samples` 和 `preset` 相对于当前个人库解析，模块内的 Markdown 链接相对于所在文档解析。库内相互引用的资料一起迁移。若移至外部目录，检查旧文档中指回技能目录的相对链接。跨目录的通用要求可直接注明技能根下的模块路径。
4. 用 `catalog` 和 `resolve` 检查个人写作范围，用 `list --json` 核对词条，用[选图器](02-figures/style-selection.md)核对登记的版本和样图。空库查询返回空列表时，通用写作与绘图规范仍然生效。

## 学习与分发

个人要求按适用范围写入库。范文和参考图仅提供写作或视觉依据，临时参考不落库。只保存经授权的内容，保存规范与收录原件分别判断。学习前核对同名旧项，改后查询目标与一个无关范围，检查有无误覆盖。扩展规范页之间使用相对路径，共用脚本从技能根调用。

Git 忽略不提供加密或备份。单独备份个人库，更新安装时保留它。请勿直接压缩已使用的技能目录。发布前运行 `python -B scripts/check_distribution.py` 检查索引路径、文件类型和忽略规则。另核对 `git diff --cached` 和 `git ls-files -- library`，后者应为空。使用干净克隆或 `git archive` 生成公开副本。已跟踪文件和强制添加的文件不受忽略规则保护。

## 扩展通用能力

- [写作入口](01-writing/MODULE.md)提供通用行文、中英文表达、论证与章节写法。[材料核对](01-writing/methods/index.md)提供相应的核对问题。新增论文风格直接在个人库中指定 `kind`，无须改动技能源码。
- 新的视觉属性先在[视觉参数校验](02-figures/figure_profiles.py)中声明允许值，再同步[预览](02-figures/style_preview.py)、[统计图](02-figures/data-plots/scripts/figure_style.py)或[技术插图](02-figures/concept_style.py)的读取与检查。使用独立合成内容验证临时和保存两条路径，避免引入预置图库。
- 项目布局变化要同步[工作区脚本](03-workspace/scripts/)与[必需的项目模板](03-workspace/assets/workspace/)。用临时项目验证预览、重复维护和冲突保护。涉及远端、提交或迁移原件时单独核对授权。
- 排版检查、实验监督及审稿分别维护在[排版](04-typesetting/MODULE.md)、[实验](05-experiments/MODULE.md)和[审稿](06-review/MODULE.md)。只有新增任务入口时才修改 [SKILL.md](SKILL.md)。

运行[使用说明](README.md)中的相关测试，并核对新增路径、示例和文档链接。
