# 定制与扩展

## 个人设置

默认个人目录为 `~/.paper-workflow/`，也可在使用技能的进程中设置 `PAPER_WORKFLOW_HOME` 为其他私人目录的绝对路径。选择技能包和公开项目以外的位置。初次使用无需建立任何配置。不同使用者可以独立指定自己的目录。

| 文件 | 维护方法 |
| --- | --- |
| `writing-styles.json` | 按[范本学习与选用](01-writing/references/learn-from-papers.md)预览和合并要求。默认要求按范围生效，指定名称可选用另一套写法。 |
| `writing.md` | 仅在用户希望长期应用时记下表述、体裁与语种偏好。省略原稿、批注、来源归属和项目细节。 |
| `terminology.md` | 按[术语指南](01-writing/references/terminology-banlist.md)使用增删、查询与扫描命令。 |
| `styles/` | 按[个人绘图风格指南](02-figures/personal-styles.md)提取、预览和保存视觉参数，按编号和版本复用。目录须在技能和 Git 仓库之外。 |
| `preferences.md` | 可选的输出格式、版面或监督间隔偏好。仅在相关任务读取，当前委托和正式模板优先。不要在此放凭据、脚本或预授权。 |

写作偏好、风格名和术语都可能透露研究方向。分享技能时只分发技能目录，勿把私人目录、参考图、临时预览、审稿材料或项目记录并入。偏好只影响适用范围内的写作、绘图和排版，不扩大文件、网络或执行授权。

## 维护绘图要求

[绘图入口](02-figures/MODULE.md)给出全局要求，[技术插图](02-figures/concept-pptx/references/figure-types.md)和[实验统计图](02-figures/data-plots/references/general-rules.md)分别维护各图种要求。共用规则只写在适用层级。与具体风格关联的字体、颜色、线宽和构图细节随所选风格生效。

按[学习与维护](02-figures/learn-from-figures.md)区分本轮借鉴和长期设置。个人风格参数存入 `styles/`。参数之外的个人要求可记在 `preferences.md`，注明适用的图种或风格版本。助手按范围读取这些文字约定，脚本只加载已声明的视觉参数。发布技能时不附带任何个人记录。

## 扩展通用能力

- [写作指南](01-writing/methods/index.md)按需选用。专业方向和个人风格保存在自己的规则库中。共用写法维护在[章节要求](01-writing/sections/03-problem-method-theory.md)。
- 新的视觉属性先在[视觉参数校验](02-figures/figure_profiles.py)中声明允许值，再同步[预览](02-figures/style_preview.py)、[统计图](02-figures/data-plots/scripts/figure_style.py)或[技术插图](02-figures/concept_style.py)的读取与检查。使用独立合成内容验证临时和保存两条路径，避免引入预置图库。
- 项目布局变化要同步[工作区脚本](03-workspace/scripts/)与[必需的项目模板](03-workspace/assets/workspace/)。用临时项目验证预览、重复维护和冲突保护。涉及远端、提交或迁移原件时单独核对授权。
- 排版检查、实验监督及审稿分别维护在[排版](04-typesetting/MODULE.md)、[实验](05-experiments/MODULE.md)和[审稿](06-review/MODULE.md)。只有新增任务入口时才修改 [SKILL.md](SKILL.md)。

运行[使用说明](README.md)中的相关测试，并核对新增路径、示例和文档链接。
