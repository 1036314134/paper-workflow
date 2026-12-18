# 定制与扩展

## 唯一的个人库

默认使用技能根的 `library/`，由 [.gitignore](.gitignore) 排除。运行 `python -B library_paths.py` 可查看当前路径。只有明确指定 `PAPER_WORKFLOW_HOME` 时才改用该绝对目录，外部目录需位于技能和 Git 仓库之外。每次只读写一个库，不搜索其他安装。空库可直接使用，查询不创建目录。

升级旧版时，如需沿用原来的 `~/.paper-workflow/`，用环境变量指向它，或在备份后把其中的内容复制到空的 `library/`。若两边均有数据，逐项核对写作范围、术语编号、风格名称和修订史。通过下面的入口导入冲突项，避免用相同文件名覆盖另一份记录。

| 库内位置 | 如何读取与更新 |
| --- | --- |
| `preferences.md` | 按需读取个人的交付、工作区、排版、监督、绘图全局与图种要求。个人偏好只在对应任务中生效，不能扩大授权。 |
| `00-planning/paper-planning.md`、`04-typesetting/MODULE.md` | 规划和明确要求的正式定稿可单独补充详细规范。 |
| `01-writing/styles/<kind>/MODULE.md`、`01-writing/references/`、`writing-styles.json` | [从范文学习](01-writing/references/learn-from-papers.md)。文档与短规则在同一目录中查询。选全局与一个匹配风格。长期归属未指定时先询问，等答复再保存。 |
| `terminology.md` | [个人词表](01-writing/references/terminology-banlist.md)独立增删、查询和扫描。 |
| `styles/<编号>-<修订>.json` | [绘图记录](02-figures/personal-styles.md)含参数及可选的别名、详规和样图索引。同一编号可修订、预览和回查版本。 |
| `02-figures/` | 可选的本地说明、经同意保留的样图、预设和场景推荐。按[画前选风格](02-figures/style-selection.md)按需载入。 |

## 学习与分发

个人要求按适用范围写入库。范文和参考图仅提供写作或视觉依据，临时参考不落库。只保存经授权的内容，保存规范与收录原件分别判断。学习前核对同名旧项，改后查询目标与一个无关范围，检查有无误覆盖。扩展规范页之间使用相对路径，共用脚本从技能根调用。

Git 忽略不提供加密或备份。单独备份个人库，更新安装时保留它。请勿直接压缩已使用的技能目录。发布前运行 `python -B scripts/check_distribution.py` 检查索引路径、文件类型和忽略规则。另核对 `git diff --cached` 和 `git ls-files -- library`，后者应为空。使用干净克隆或 `git archive` 生成公开副本。已跟踪文件和强制添加的文件不受忽略规则保护。

## 扩展通用能力

- [写作入口](01-writing/MODULE.md)说明如何使用个人库。可选的[材料核对](01-writing/methods/index.md)和章节参考页只提供问题，不注册风格。新增写作风格直接在个人库中指定 `kind`，无须改动技能源码。
- 新的视觉属性先在[视觉参数校验](02-figures/figure_profiles.py)中声明允许值，再同步[预览](02-figures/style_preview.py)、[统计图](02-figures/data-plots/scripts/figure_style.py)或[技术插图](02-figures/concept_style.py)的读取与检查。使用独立合成内容验证临时和保存两条路径，避免引入预置图库。
- 项目布局变化要同步[工作区脚本](03-workspace/scripts/)与[必需的项目模板](03-workspace/assets/workspace/)。用临时项目验证预览、重复维护和冲突保护。涉及远端、提交或迁移原件时单独核对授权。
- 排版检查、实验监督及审稿分别维护在[排版](04-typesetting/MODULE.md)、[实验](05-experiments/MODULE.md)和[审稿](06-review/MODULE.md)。只有新增任务入口时才修改 [SKILL.md](SKILL.md)。

运行[使用说明](README.md)中的相关测试，并核对新增路径、示例和文档链接。
