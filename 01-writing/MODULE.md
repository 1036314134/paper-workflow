# 学术写作与个人风格

起草和改稿直接使用本模块的[通用写作规范](references/general-writing.md)、[贡献与证据](references/contribution-narrative.md)及目标语种的[中文](references/chinese-writing.md)或[英文](references/english-writing.md)指南。没有[个人库](../EXTENDING.md)也能完整使用。已有个人要求时，按语种和章节补充适用的全局要求和至多一个论文风格。研究事实、用户指定的范围、原稿语义和正式模板优先。

## 学习和维护

按批注修订时，沿用已选风格，在对话中保留可回查的版本、语种、章节和风格名。用户随后明确认可某版或其中一部分时，按[多轮改稿学习](references/learn-from-papers.md#从多轮改稿学习)核对本机约定，提炼该范围内的写法。单独认可稿件时无需再改稿。

用户提出长期要求、指定一篇或多篇范文、希望查看或修改偏好时，按[学习与保存](references/learn-from-papers.md)处理。**要长期保存但未指明范围时，先询问全局还是具体哪种风格，等答复再保存。** 仅本次参考或只做分析时不保存，也不追问长期归属。写作要求和[个人术语红黑榜](references/terminology-banlist.md)相互独立。

## 写作时如何使用

1. 确认目标语言、读者、体裁、写作范围和可用材料。需要构思时按[规划模块](../00-planning/MODULE.md)组织材料。已有结构可沿用，局部改稿不扩大范围。写作前查看当前[术语表](references/terminology-banlist.md)，核对标题、正文、图表中的用词。
2. 按[查询方法](references/learn-from-papers.md)用 `catalog` 查看个人风格。优先采用用户点名或项目已选的风格。需要组织章节时，可结合主贡献和个人库中已有的 `01-writing/styles/index.md` 选一个风格。没有匹配项时仅用适用的全局要求。按实际语种和章节分别运行 `resolve`，以生效的个人库为基准打开返回的 `guide` 及其相关章节。例如写引言用 `--section introduction`，`--section "*"` 只返回跨章节要求。起草时把匹配的写法落实到本稿要解释的对象和段落衔接上，改稿时保留已获认可且证据仍支持的论述。空结果仍使用通用指南。
3. 按下表选读所写章节，核实事实、适用条件和引用。用户指定借鉴范文时，只读获准的范文、索引和相关段落。忠实翻译保留原意、符号、数据及结论强度。单独审稿按[审稿模块](../06-review/MODULE.md)处理。翻译、审稿或仅检查术语不自动重组章节。
4. 交付文件前按[术语扫描](references/terminology-banlist.md)核对本轮稿件和源图。局部修改只核对受影响的内容，聊天片段直接对照。按语境复查命中与豁免，另看未提取的图像和嵌入对象。没有活动规则时扫描只能确认文本提取情况。报告实际覆盖范围。
5. 实际修改论文项目时，按[任务收尾与 Git 授权](../03-workspace/MODULE.md#任务收尾与-git-授权)在动笔前记录起点，核验后执行已获委托的提交和推送。仅在采用工作区模板的项目中按配置维护[投稿目录](../03-workspace/references/submissions.md)。[定稿排版](../04-typesetting/MODULE.md)按本轮委托执行。聊天改句、咨询和单独学习不改论文工程。

## 学术汇报与讲稿

起草或修改学术幻灯片和演讲者备注时，也要查询个人全局写作要求。按实际语种运行 `python -B 01-writing/scripts/writing_styles.py resolve --language zh --section "*"`，英文用 `en`。页面与讲稿语种不同时分别查询。按规则注明的体裁选用，区分论文正文与现场讲解。

背景页和讲稿共同遵循[研究背景的全局写法](sections/02-introduction-related-work.md#研究背景的全局写法)。按放映顺序核对，在展示第一个动机实例之前，听众应已了解总体任务、具体场景和要解决的研究问题。

幻灯片标题、正文和逐页讲稿以陈述句为主，少用面向听众的设问。确需提问时，把对应的实例或图示放在同一页，结合该页内容讲解。逐页核对讲稿与画面的对应关系。只改备注时保留原有页面，检查前后页的衔接和讲解时长。

## 按任务核查

- 引用、创新点和相关工作按[文献模块](../07-literature/MODULE.md)核对版本、出处和论述范围。结果数字和比较范围按[复算指南](../05-experiments/references/result-checks.md)对照原记录。
- 润色、压缩、双语翻译和返修按[改稿核对](references/verification.md)对照受影响的文字、公式、引文、图表和术语。面向审稿人的修订另按[回复与复审](../06-review/rebuttal.md)核查承诺。
- [专利交底](references/patent-disclosure.md)沿用指定体裁、模板与附图。正式投稿按[目标要求](../04-typesetting/references/venue-check.md)核对具体年份和阶段。

## 按章节选读

各页包含通用核对项和分析范文时可观察的问题。数据库算法论文另有对应的写法与算例，可直接按需采用。章节顺序和篇幅由当前内容及模板决定，其他体裁不自动套用算法稿结构。

| 关注点 | 参考页 |
| --- | --- |
| 不同研究材料如何核实 | [材料核对](methods/index.md) |
| 标题与关键词 | [论文前置信息](sections/01-title-abstract-keywords.md) |
| 各类论文的摘要 | [摘要的全局写法](sections/01-title-abstract-keywords.md#摘要的全局写法) |
| 问题背景与来源 | [引言、相关工作](sections/02-introduction-related-work.md) |
| 研究内容与证据 | [定义、方法、理论或文献综合](sections/03-problem-method-theory.md) |
| 结果与出处 | [实验、演示、结论、参考文献](sections/04-experiments-demo-conclusion.md) |
