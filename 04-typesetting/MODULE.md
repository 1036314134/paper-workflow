# 论文排版与检查

## 使用范围

只在用户明确要求定稿时进行全稿检查。局部改表、调整算法、翻译、检查页数和单独排查空白只涉及相应部分。保留投稿模板、研究结论、数值与用户已有修改。只要求检查时不改稿。定稿不附带提交、打包或上传。

核对目标会刊、年份、投稿阶段和文件要求时，按[投稿要求核对](references/venue-check.md)检查本轮目标。只核对要求或图件时，不启动全文定稿。

## 稿件用途

- 投稿、出版版本以实际模板和编辑要求为准。查清页数限制是否包含标题页、参考文献、致谢或附录，正文与补充稿分别计量。上限允许少于指定页数。
- 内部草稿以内容完整、图文可读为准。复查[写作要求](../01-writing/MODULE.md)涉及的符号、数据、引用和图注。仅在用户指定时套用投稿版式。

## 个人定稿偏好

仅在本轮明确要求对投稿或出版稿正式定稿时，按需读取个人库的 `04-typesetting/MODULE.md` 及其相关参考页。默认个人库为技能根的 `library/`。若设置了 `PAPER_WORKFLOW_HOME`，只查该绝对目录。个人文件不存在时沿用通用要求。个人约定只补充适用的版式和检查参数，不改变研究内容、文件范围或执行授权。用户本轮指示和正式模板优先。

配套的内部审阅译稿默认只核对准确性、完整性与可读性。仅要求检查页数上限时不追加写满、落底或短尾行检查。再次定稿时重新确定本轮适用范围并查看最新渲染。命令行脚本只使用显式参数，不自行读取个人库。

## 版面检查

1. 以当前源稿、模板、图件和文献为准，在项目指定的构建目录完整编译，核对引用、缺字、缺图和超出版心等警告。重新定稿时以最新构建结果为准。
2. 在实际栏宽检查[图件](../02-figures/MODULE.md)、[表格和算法](references/tables-and-algorithms.md)的可读性、分组、引文位置和断行。留白较大时按[模板排障](references/layout-troubleshooting.md)判断是否由官方预留区域、脚注或浮动体位置导致。不得擅改模板边距或基准字号。文字改动限于允许的范围，不为填满页面引入未经证实的细节。
3. 目标版式有明确约束时再设置段尾占比、末页落底位置或双栏对齐容差。未指定时只提示实际影响阅读的问题。逐页查看最终渲染，尤其是栏底、公式、脚注和页面交界处。排版调整影响分页时重新核对后续页面。
4. 核对交付版本与编辑范围。只有项目已选用[双仓模板](../03-workspace/MODULE.md)时，才按相应配置处理归档。说明尚未验证的页面和原因。

## PDF 自动检查

[check_pdf_layout.py](scripts/check_pdf_layout.py) 使用 Python 3.11+ 和支持 `-bbox-layout` 的 `pdftotext`，在 PATH 中查找可执行文件。以下示例从技能根目录运行，文件名和数值按实际稿件替换。

~~~sh
python -B 04-typesetting/scripts/check_pdf_layout.py paper.pdf --max-pages 8 --strict --json

python -B 04-typesetting/scripts/check_pdf_layout.py article.pdf --scope body --body-end-page 6 --body-end-column right --body-end-y 689.2 --max-pages 8 --columns 2 --column-width 240 --min-last-line-ratio 0.4 --strict --json
~~~

- `--max-pages` 检查上限，`--expected-pages` 检查精确页数，二者互斥。`--scope total` 覆盖整份 PDF。`--scope body` 从物理第 1 页计到实测 `--body-end-page`，正文和文献同页时用 `--body-end-column single|left|right` 与 `--body-end-y` 指明正文末行。坐标取 `pdftotext -bbox-layout` 中对应行的 `yMax`，单位为 PDF 点，自页顶向下。脚本不会推断结论结束位置。封面不计页、非连续计页等情况需人工核对。
- `--columns 1|2`、`--column-width` 和 `--text-width` 指定栏数、单栏和通栏宽度，省略时按文本块估计。`--min-last-line-ratio` 可选，范围为 0 到 1，分母为有效栏宽。仅检查可识别的多行正文段，单行、跨栏、图表、公式和无法测量的区域应查看渲染。
- `--min-last-line-words N` 可单独筛查不足 N 个英文词的段尾。按含拉丁字母的文本标记估算词数，含汉字的行跳过词数判据。词数与占比同时启用时，命中任一判据均提示短尾行。两项默认关闭。`--fail-em-dash` 可将提取到的破折号候选列入失败项，默认仅报告。逐项核对数学符号、引文及模板自动生成的文字。
- `--target-bottom-y` 开启末页落底检查，按同模板、同字号的标准页面校准，`--bottom-tolerance` 默认 2.5 点。双栏落底时还检查两栏高度差，容差默认 2.5 点。也可单独设置 `--max-column-delta` 检查最后一页双栏对齐。文字框边界只能近似反映基线。
- 正常报告模式下返回 0 仅表示执行完成。`--strict` 仅按启用的条件判定，存在失败或无法判断的项目返回 1。输入或依赖错误返回 2。JSON 中 `failures` 和 `unknown_checks` 分别记录两类问题。报告可能包含文稿摘录和本地文件名，只在用户指定的范围内保存或分享。

在本模块目录运行 `python -B -m unittest discover -s scripts -p test_check_pdf_layout.py -v`。测试只使用临时合成 PDF。缺少支持所需参数的 `pdftotext` 时，涉及实际 PDF 的用例会跳过。
