# 自建术语红黑榜

本表适用于作者撰写的论文、专著、学位论文、基金、技术报告和专利，以及图题、图内说明和表头。采用表中建议前先核对研究对象和数学含义。扫描器只定位候选词，不会自动改写稿件。

## 如何处理命中

| 级别 | 处理方式 |
| --- | --- |
| `strict` 严格禁用 | 排除明确豁免后再改写。交付前确认未豁免的严格禁用项为零。 |
| `review` 语境复核 | 阅读命中句、首次定义和所指对象。专业用法保留，确属表内误用才改。 |
| `style` 风格建议 | 仅在含义等价且更自然时采用。专业术语的准确性和稿件一致性优先。 |

直接引文、论文和产品原名、公开基准名、代码及 API 标识、文件路径和确需本义的专业术语可以豁免。明确规定必须保留的原文照录。按具体位置判断豁免，避免整篇放行同一个词。用户更严格的措辞要求优先。切勿为通过检查而更改引文、任务定义或数据字段。

例如，需要复核“窗口”的译法时，可把产品的完整菜单名作为豁免短语。讨论统计窗口的句子仍逐处核对。引用原文和正式专名保留原样，正文用词按当前专业语境判断。

## 本地词表

初始不带任何词条。用户指定要检查的表达、推荐写法、等级、适用理由和例外。红榜建议写在对应条目的推荐字段中，扫描时以待检查的用词为匹配对象。范文、文档示例与测试数据不会自动导入。默认文件为 `library/terminology.md`。可将环境变量 `PAPER_WORKFLOW_HOME` 设为技能和 Git 仓库外的私人目录的绝对路径，改用该目录中的 `terminology.md`。若希望仅为某篇稿件配置词表，在子命令前使用 `--file <外部词表路径>`，建议把它留在私人目录。

`list` 和 `scan` 不创建文件。默认表不存在或当前语种没有可用规则时，`scan` 仅检查文本提取情况，报告 `active_rules` 为 0。此时不能宣称已按词表核准。显式指定的文件不存在时会报错，防止路径错误导致漏查。首次 `add` 才创建词表和所需目录。只在用户明确要求时修改词表。通过脚本维护个人数据，使用说明统一查阅本页。

## 稿件交付前核对

写作前查询当前词表。交付前指定本轮稿件和可编辑图源，按实际路径替换下列示例。命令在技能根目录执行，从其他目录调用时使用脚本和材料的实际路径。仅核对本次涉及的版本，不扫描历史备份和缓存。

```sh
python -B 01-writing/scripts/terminology_banlist.py list --json
python -B 01-writing/scripts/terminology_banlist.py list --level review --query "<检索词>"
python -B 01-writing/scripts/terminology_banlist.py scan main.tex main_zh.tex figures/model.pptx --json
```

核对标题、正文、图题、表头和源图中的同一术语。局部修改时只处理本次涉及的内容。聊天中的短句直接对照。论文改写为交底书时另按[专利交底](patent-disclosure.md)检查附图、术语和编号。

## 从空表开始

直接运行 `python -B 01-writing/scripts/terminology_banlist.py list --json` 查询默认词表，新用户会得到 `[]`。以下命令只是演示，按用户提供的内容替换参数，勿自动执行写入操作。

从技能根目录运行。以下例子演示如何给一份位于用户自行指定位置的词表增加规则、检查和调整。将 `<rules>` 替换为同一份表的路径，修改和移除时使用列表中查到的实际 ID。使用默认表时省略 `--file` 及其参数。

```sh
python 01-writing/scripts/terminology_banlist.py --file "<rules>" add --zh "<待复核的译法>" --prefer-zh "<推荐译法>" --reason "<适用条件>" --level review --exceptions "<含待复核词的专名>"
python 01-writing/scripts/terminology_banlist.py --file "<rules>" list --level review --query "<待复核的译法>"
python 01-writing/scripts/terminology_banlist.py --file "<rules>" scan main.tex figures/model.pptx --json
python 01-writing/scripts/terminology_banlist.py --file "<rules>" update --id "<ID>" --level style
python 01-writing/scripts/terminology_banlist.py --file "<rules>" remove --id "<ID>"
```

每行可记录一组同义表达。创建时提供 `--reason` 和至少一种语言，默认级别为 `review`。可选 `--category`、`--prefer-en`、`--prefer-zh` 和 `--exceptions`。用 `add --upsert` 时要求至少一种语言的完整词格相同，未指定字段保留。旧表中缺少级别的行默认按 `review` 处理。

多个词或豁免短语用逗号或顿号分隔，括号内的说明不参与匹配。`{n}` 可以匹配整数、分级编号和简单中文数字。例如 `表{n}列` 能匹配“表3列”，单个“列”不会触发此规则。普通字母按字面匹配。豁免只作用于同一条规则中被该短语完整覆盖的命中。调整匹配程序后可运行 `python -B 01-writing/scripts/test_terminology_banlist.py` 验证。

## 如何判断检查结果

`scan` 支持 `--lang en|zh|both`。退出码 0 表示提取到文本且没有严格命中，语境和风格提示仍应阅读。1 表示存在严格命中，须逐项核实豁免。2 表示输入、规则表或覆盖范围有问题，优先于 1。JSON 报告含 `active_rules`、`coverage`、`findings`、`counts` 和 `exit_code`，词表异常时会返回 `error`。报告含路径和部分文稿原文，留在本地。

覆盖不全时仍须查看已检出的词。修复读取错误后重新扫描，另查图件的原生对象或渲染结果。说明未核范围及原因，不能据部分提取结果推断全部通过。

- `.tex`、`.md`、`.txt`、`.rst` 按 UTF-8 读取，识别常见 LaTeX 注释、引文键和 Markdown 代码片段。复杂宏、嵌套语法与专名仍需结合上下文核查。
- `.docx` 读取正文段落，`.pptx` 读取幻灯片原生文本。图片、嵌入对象及转曲文字须看原图。EPS 仅静态提取简单明文绘制指令，始终标记覆盖不完整。PNG、PDF 等须另行目视检查。
- 优先指定本轮文件。目录扫描仅递归发现上述格式，跳过当前词表、`.git`、`.paper-workflow`、`working`、`__pycache__` 和临时锁文件。单独指定不支持的文件、空目录、无可读正文或不存在的路径均会报告未核项目。
