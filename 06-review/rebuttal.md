# 逐项答复与复审

## 从原意见到回复

1. 锁定审稿轮次、被审稿版本、编辑决定和本轮要求。以原意见建立问题清单，保留审稿人和问题编号，复合问题拆成可核实的子项。先通读原件建立清单，再比对回复，避免从回复倒推问题。匿名材料按当前保密范围处理。
2. 每项先回答问题，再给可核查的依据。已修改的指出实际版本、章节、图表或行号和修改后的含义。原文已有的定位原句并解释。未采纳的说明原因和适用条件。计划补做的与已经完成的分开，区分会议答辩阶段允许的澄清和正式返修。没有新增证据时收窄结论，不能代替作者承诺实验或日期。
3. 多位审稿人追问同一问题可复用证据，仍逐人回应不同侧重点。遇到冲突意见，明确各自诉求及选择理由。检查正文、补充材料、摘要、图表和其他回复是否相互矛盾。涉及新增数值时[回查实验依据](../05-experiments/references/result-checks.md)。

## 核查覆盖与修改

短回复可逐项人工对照。长回复、跨轮核对或需要复查时，用 [check_rebuttal.py](scripts/check_rebuttal.py) 检查原意见、回复和稿件中的唯一原文片段。输入为本地 UTF-8 文本，可直接用 TeX 或 Markdown。PDF、Word 先准备已核对的文本，再回查实页、公式和图件。示例为合成清单。

```json
{
  "round": "1", "comments": "review.txt", "response": "reply.md",
  "questions": [
    {"id":"R1Q1","quote":"如何划分训练集？"},
    {"id":"R1Q2","quote":"是否按样本加权？"}
  ],
  "replies": [
    {"id":"R1Q1","answer":"已在第3节补充划分方法。","status":"revised",
     "changes":[{"original":"sent.tex","revision":"revised.tex","after":"按对象划分训练集与测试集。"}]},
    {"id":"R1Q2","answer":"表2采用等权平均，见表注。","status":"clarified"}
  ]
}
```

```sh
python -I -B 06-review/scripts/check_rebuttal.py replies.json
python -I -B 06-review/scripts/check_rebuttal.py replies.json --record reviewed.json
python -I -B 06-review/scripts/check_rebuttal.py replies.json --verify reviewed.json
```

- `questions` 与 `replies` 按唯一编号对应。逐字定位 `quote` 和 `answer`，检查漏答、多答、重复编号和片段歧义。不同编号指向同一问题或回答片段时标为待核。合并答复时应核实每一项是否有对应解释。报告行号指源文件，排版后重查实际页码。找不到片段时先查换行、文本转换和版本。
- `revised` 为已修改，逐项登记 `changes`。新增给 `after`，删除给 `before`，替换同时给两者。旧片段须只在旧稿出现，新片段须只在新版出现。可选足够长的相邻上下文，避免短词重复。跨文件移动、图件变化和宏展开按原件复核。
- `clarified` 为已解释，`declined` 为有依据未采纳，均需人工查明理由。`planned` 为未兑现的承诺，列为待核，不能登记为已修改。回执与路径、退出码按[交接规则](../05-experiments/references/result-checks.md)处理。

## 复审

先读原问题，再独立查看实际修订，最后对照回复。判断证据是否消除了原质疑，逐项写明已解决、部分解决、未解决或证据不足，以及仍影响判断的最小缺口。新增问题单列并说明由哪项调整引入。保留先前判断成立的部分，明确撤回已被新证据排除的意见。没有原稿时只能核对当前版本，不能确认修改前后的差异。

脚本只能核对已登记问题、片段存在性与版本变化。清单完整性、承诺是否被准确分类、正文是否真正兑现、引用和数值是否支持解释均须人工复核。需要时并查[改稿与双语一致性](../01-writing/references/verification.md)。只核查时不改稿、不发送回复。
