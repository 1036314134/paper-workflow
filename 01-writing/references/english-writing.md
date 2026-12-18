# English manuscript style

## Voice and sentence structure

Name the object, the action, and its consequence. Use the selected manuscript style for section structure. Follow the target manuscript and venue for editorial conventions. All numbers below illustrate wording only.

Use **we** when the authors propose a method, define an object, establish a property, or evaluate an implementation. Use the method name or the technical object as the subject when explaining its behavior. Definitions and algorithm behavior usually take the present tense. Describe a completed experimental procedure consistently in the past tense where appropriate. Report the contents of a figure or table in the present tense. Passive voice remains useful when the affected object is the topic. Do not force every sentence into the same voice.

Write a moderate-length sentence for a mechanism and a shorter sentence for its consequence or boundary. A compound sentence is useful when it connects a condition to an operation. Split it when several independent operations or claims compete for attention. Do not impose a fixed word count or reproduce unusually long source sentences.

Keep each paragraph centered on one technical point. A claim can lead to a mechanism, an example, and a consequence. An observation can lead to an explanation of the conditions under which it holds. Choose the progression that fits the argument.

Follow the [shared prose rules](general-writing.md) for punctuation, headings and numbering. Integrate values and conditions into the sentence, as in “With a fixed query budget, the method achieves a mean response time of 20 ms.” Use a heading such as “Candidate Selection” to identify one operation. Write ranges as “2× to 3×” and keep single hyphens in compounds such as “zero-shot”.

## Vocabulary and precision

Choose verbs by the contribution actually established. Use **introduce** to name a concept, **define** to specify its semantics, and **formulate** to state a problem or objective. Use **design**, **develop**, or **propose** for methods and concrete verbs such as **compute** and **prune** for operations. Reserve **prove**, **establish**, and **derive** for claims backed by a derivation or proof. Use **evaluate**, **compare**, **report**, and **observe** for empirical evidence. Prefer **show** for a supported observation and **may** or **can** for a conditional explanation. Prefer a direct claim with precise conditions to repeated hedging.

Use **however**, **specifically**, **therefore**, **to address this**, **for example**, and **as shown in** only when they express a real logical relation. Do not prepend a connective to every sentence. Avoid mechanically repeating “To address this” at each section opening.

Use precise objects with comparative verbs. For example, reduce predicate evaluation time, decrease the number of explored candidates, improve repair precision, preserve boundary samples. Words such as **novel**, **efficient**, **robust**, **optimal**, **significant**, and **superior** require the corresponding novelty, measurement, condition, or proof. They are not generic replacements for explanation. Preserve the distinction between statistical significance and a numerically large difference.

Keep the technical name stable. For example, evidence set and evidence matrix denote different representations. Accuracy, precision, recall, and F1 denote different metrics. Pick one consistent spelling for a target manuscript's coreset/core-set and F1/F1-score usage. Do not repeatedly rename an object for stylistic variety.

Check the [terminology list](terminology-banlist.md) for required changes, context-dependent terms and optional wording preferences. Keep technical meanings intact. Follow the [writing module](../MODULE.md) for delivery checks.

## Evidence and quantitative language

Attach results to their conditions. Distinguish an average gain from a maximum gain and an absolute percentage-point change from a relative percentage change. Prefer “reduces runtime from 100 s to 40 s” or “achieves a 2.5× speedup” over an ambiguous “improves efficiency by 150%.” Use only the measurements supplied for the current study.

When a claim depends on several metrics, report their directions accurately. For example, if precision is 0.92 versus 0.95 and recall is 0.94 versus 0.81, describe the tradeoff when it affects the intended use. Follow the [contribution principles](contribution-narrative.md) when deciding which differences affect interpretation.

Use author-led citations when the specific historical contribution matters. Keep the reference attached to the claim, use the venue’s citation style, and check the actual source. Never copy reference numbers from a sample.

## Short reusable constructions

Adapt constructions such as “Given …, we define …”, “The difficulty arises because …”, “This reduces … from … to …”, “Under …, Theorem … establishes …”, and “This behavior may result from …” to verified content. Avoid copying entire source sentences or repeating the same opening across adjacent paragraphs.

When translating or proofreading, check quantities, modifier scope, temporal relations, and pronoun references against the source. When translating Chinese, preserve the claim, assumptions, numerical scope, and terminology while rebuilding the English sentence. Consolidate repeated subjects and duplicated background. Keep an unresolved factual discrepancy outside the polished manuscript until it is resolved.

For final typesetting explicitly requested in this round, apply the [layout rules](../../04-typesetting/MODULE.md) to the latest full manuscript.

## 从范文提炼英文表达习惯

英文稿件可依用户要求、现有文本和投稿规定选用相应的语言习惯。分析范文时可以关注下列问题。

- 人称、语态和时态的变化与叙述对象、事件时间或作者立场有什么关系？
- 专业词汇、拼写、缩写与标点有哪些选择来自目标读者或编辑规范？
- 哪些表达影响结论的确定程度、比较范围或因果含义？改写后原意是否保留？

保存仅适用于英文的要求时，按[范本学习与选用](learn-from-papers.md)限定语种为 `en`。明确要求维护词条时，另见[术语管理](terminology-banlist.md)。
