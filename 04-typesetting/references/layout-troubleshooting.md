# 模板留白排查与双语稿同步

仅在本轮明确要求定稿排版，或指定某处需要处理时，使用相应排查步骤。单项检查和修改限于指定范围。执行入口见[本模块说明](../MODULE.md)。

## 1. 标题与作者区

先在官方模板副本中用相同作者块复现，排除会刊预留区域、匿名要求或版权声明。对 IEEEtran 一类使用作者分组的模板，检查 `\thanks`、`\IEEEauthorblockA` 与换行的位置，依据该版本示例调整并重编对比。不得默认修改模板命令、隐藏版权信息或用负间距强行削减空白。

## 2. 浮动体、公式与列表

优先检查强制换页、浮动体顺序、图件白边、跨栏位置、表格断行和公式编号。先试符合投稿规范的局部修改，再判断是否需要调整全局参数。对照模板默认值逐项排查 `\textfloatsep`、`\floatsep`、`\abovedisplayskip` 与列表间距。检查图件的实际边界框和浮动位置限制，尝试调整图表相对于首次引用的位置。只有模板明确允许时才改变间距。每次改动后检查当前页和后续跨页内容。

以下数值仅演示紧凑排版时各项间距的写法。先根据实际留白定位需要调整的项，逐项试排。不要直接将整段套用到投稿模板。

```latex
\setlength{\textfloatsep}{2.8pt plus 0.6pt minus 0.6pt}
\setlength{\floatsep}{2.4pt plus 0.6pt minus 0.6pt}
\setlength{\dbltextfloatsep}{3.0pt plus 0.6pt minus 0.6pt}
\setlength{\dblfloatsep}{2.4pt plus 0.6pt minus 0.6pt}
\setlength{\abovecaptionskip}{1.5pt}
\setlength{\belowcaptionskip}{0.6pt}
\AtBeginDocument{%
  \setlength{\abovedisplayskip}{2.2pt plus 0.4pt minus 0.4pt}%
  \setlength{\belowdisplayskip}{2.2pt plus 0.4pt minus 0.4pt}%
}
% 使用 enumitem 时可试排紧凑列表
% \begin{itemize}[leftmargin=*, topsep=0.6pt, itemsep=0.3pt]
```

## 3. 中文稿同步

双语项目按本轮委托和[稿件用途](../MODULE.md#稿件用途)区分中文审阅稿和正式中文稿。英文内容有变动时，按[写作要求](../../01-writing/MODULE.md)核对译文，按项目采用的[工作区规范](../../03-workspace/MODULE.md)编译并同步版本。英文仅调整排版时保留原译文。
