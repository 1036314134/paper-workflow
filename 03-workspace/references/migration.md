# 旧研究项目迁移

仅同步论文项目名称、路径、仓库或稿件前缀时，先按[仓库部署策略中的快速改名](project-rename.md)询问并等待答复。下述隔离复制适用于改变工作区布局的迁移。

迁移入口是 [migrate_workspace.py](../scripts/migrate_workspace.py)。只在用户指定了旧项目并要求迁移时使用。先盘点，再根据真实文件编制映射，在独立新目录生成并核验副本。源目录始终保留，工具不联网、不运行旧项目的程序、不修改 Git、不清理原件。日常维护已有项目时不自动触发迁移。

### 已有项目统一工作目录

项目根、各稿与海报的本地工作目录统一使用各自的 `working/`。遇到旧名 `work/`，先核对受版本控制、未跟踪、忽略和独有文件，检查链接及仍在运行的任务。两者并存时按相对路径和哈希合并，禁止覆盖同名异内容文件。保留原件，按授权处理已验证的冗余副本。同步更新项目入口、忽略规则、归档暂存和恢复路径。旧清单与预注册记录保留原路径及校验值，在读取或恢复时映射。复核新路径可用、旧路径不再生成后再验收。

## 1. 盘点源项目

在技能目录运行。以下路径和投稿信息均为示例。

~~~powershell
$tool = '03-workspace/scripts/migrate_workspace.py'
$old = (Join-Path $HOME 'studies/Demo')
python -B $tool --source $old --inspect
~~~

盘点包括隐藏、忽略、暂存和未提交的工作文件，记录相对路径和 SHA-256。逐个 Git 根另查当前指针、引用、索引摘要和工作树状态。`.git` 留在原处，盘点结果不含对象库或可还原的完整索引。单独核实旧仓历史、仅存在于暂存区的内容、重要忽略文件、标注原件、大文件存储和已有归档链的恢复来源。发现借用的外部 Git 元数据、链接、特殊文件或拆分索引时单独复核，不能靠跳过失败项宣布盘点完成。

按[存量重构前核对表](templates-and-checklist.md#存量重构前)查清论文、实验和代码依赖。区分当前稿、不同投稿、审稿回复与修订正文。禁止按目录名把整个 `working/`、`.build/`、临时目录或旧运行视为垃圾。运行仍在写入时等待稳定状态。没有可核实的代码远端、私仓身份、主稿来源或投稿归属时，先完成独立盘点，不虚构配置。

## 2. 建立迁移映射

根据盘点在两个工作区以外的私有位置编写 UTF-8 JSON。`paper` 指向当前维护的稿件。`papers` 的键是目标相对路径，每个 `from` 指向旧稿目录，稿件直接位于旧研究根时用 `.`。`source` 是上一次投稿的目标相对路径。`status` 选择 `draft`、`submitted`、`revision`、`rejected`、`accepted` 或 `closed`。各投稿的 `pdf_prefix` 唯一。

~~~json
{
  "repository": "owner/DemoStudy",
  "code": "Demo",
  "code_url": "https://github.com/owner/Demo.git",
  "paper": "papers/VenueB",
  "papers": {
    "papers/VenueA": {
      "from": "oldpaper",
      "pdf_prefix": "Demo_VenueA",
      "status": "rejected",
      "rounds": {"round-01": {"sent": "20241201v3", "revised": "20241210v2"}},
      "submissions": {
        "initial": {"version": "20241201v3", "date": "2024-12-01"},
        "round-01": {"version": "20241210v2", "date": "2024-12-11"}
      }
    },
    "papers/VenueB": {
      "from": "paper/manuscript",
      "pdf_prefix": "Demo_VenueB",
      "status": "draft",
      "source": "papers/VenueA"
    }
  },
  "map": {
    "src/": "Demo/src/",
    "plot.py": "scripts/papers/plot.py",
    "results/table.csv": "experiments/derived/main/table.csv",
    "oldpaper/response.md": "papers/VenueA/review/round-01/response.md",
    "sent/first.pdf": "papers/VenueA/submissions/initial/manuscript.pdf",
    "sent/reply.txt": "papers/VenueA/submissions/round-01/response.txt",
    "notes/annotated.docx": "archive/inbox/annotations/annotated.docx"
  },
  "rewrite": {"plot.py": {"results/table.csv": "experiments/derived/main/table.csv"}},
  "duplicates": {"results/table-copy.csv": "results/table.csv"}
}
~~~

- 工具自动归位命名规范的主稿、模板、图件、补充材料、审稿及投稿文件。按投稿独立选取最新版 PDF 和可选 Word。双语稿保留 `main_zh.tex`、配套补充稿与审稿译件。旧文档及 `working/manuscript_backups/` 中的文档归入各自 `backups/`。多份 Word 名称不明确时，在相应投稿中用 `keep_word` 指定已核实的文件名。异名旧稿、补充稿和无法自动识别的历史原件用 `map` 逐份指定目标，保留所有独有内容。
- 迁移后，每个投稿目录根层最多保留一个版号的 PDF，采用 `<Prefix>_YYYYMMDD_vN.pdf` 或[同版双语文件](paper-commit.md)，前缀须匹配该投稿的 `pdf_prefix`。缺少 `_vN` 的旧稿不能直接作为当前版本。可用 `map` 将其按原名放入对应投稿的 `backups/`，不猜测版号。
- 已有有效 `round.json` 或 `submission.md` 时沿用原件，省略对应的 `rounds` 或 `submissions` 条目。缺少记录时仅按已确认的送审版号、返修版号和实际提交日期建立记录。仅有回复的轮次省略 `revised`。旧稿中的审稿材料和实际提交附件分别归位。无法确认历史版次时保留材料，报告待核项，不生成假记录。
- 规范的 `experiments/runs/`、`experiments/derived/`、论文工具、小型输入和文档按原相对路径保留。`map` 两侧目录以 `/` 结尾，较具体的文件映射优先。代码区仅放准予复现的文件，逐项审查许可、凭据与个人信息。旧项目独有的说明、配置、批注按用途并入可维护文件或 `archive/inbox/<类别>/`，不得建杂物堆。原有归档清单需在同一私仓配置下验证父版本和文件归属，不改写旧清单。仓库身份或旧版格式不兼容时，另行保全并验证旧恢复链。
- `rewrite` 键是旧文件路径，值为按列出顺序执行的 UTF-8 字面替换。只允许修改目标中的源码和说明。检查替换范围、Python 语法、旧路径字面量和常见 TeX 依赖。动态拼接路径、复杂宏、图形搜索路径、外部包和依赖版本需结合实际构建验证。必要的程序改造在独立副本验收后继续完成。
- `duplicates` 只对哈希相同且已核实无独立用途的副本合并。机器凭据、可重新生成的缓存等无需进入新项目的内容，用可选 `retain_local` 逐份列出旧相对路径，每项包含 `sha256` 和非空 `reason`。这些内容仍在旧项目，涉及唯一资料时先核实其独立恢复来源。旧 Git 管理文件和脚手架的差异也需处理。不要用整目录排除、批量保留本机或强制覆盖来消除未归类项。

## 3. 预览、复制与核验

~~~powershell
$paths = @('--source', $old, '--target', (Join-Path $HOME 'studies/Demo-new'),
           '--spec', (Join-Path $HOME 'private-migration/Demo.json'))
$review = python -B $tool @paths | ConvertFrom-Json
$review
~~~

默认只预览。先审查 `mapping`、`unknown`、`duplicates`、`retain_local`、目录边界与 Git 状态。`unknown` 非空、文档归属不明、路径冲突、未解决的引用等均阻断。目标应为所有仓库外、父目录已存在的新路径。预览通过且已获迁移授权时执行下列命令。

~~~powershell
if ($review.status -eq 'preview') {
    python -B $tool @paths --expect $review.fingerprint --apply
    if ($LASTEXITCODE -eq 0) {
        python -B $tool @paths --expect $review.fingerprint --verify
    }
}
~~~

`--expect` 检测自预览以来的变化。`--apply` 使用独占写入，每个文件核对哈希。目标已存在时只核验，完整一致的重复执行不产生改动。中断或冲突时保留双方，先查明差异，再采用新的隔离目标或独立核准的修复。

`--verify` 在接入 Git 和后续人工改动**之前**运行，对照源、映射、模板、全部目标文件和目录，复查投稿归属、文档、提交原件、归档链和实验状态。`copied` 或 `verified` 仅确认副本和本地布局。`git_history_copied` 和 `functional_validation` 均为假。脚本只输出 JSON，不在论文目录留迁移日志。

## 4. 最终验收与清理

1. 核实新旧 Git 历史和原始资料的独立恢复路径。获准后按[工作区规范](../MODULE.md)接入真实私仓及唯一代码子模块。新副本中的代码目录仅有工作文件，不代表已经建立子模块。不要覆盖已有代码历史或把私仓旧历史直接公开。
2. 断开旧路径依赖，在隔离环境逐稿编译，验证图件重绘、正文内容、补充材料与返修引用。实跑必要的最小基准和汇总入口。核对关键指标、每批运行、冻结输入和源版本。按指定范围从新克隆及私有附件重做恢复。单独报告尚缺的权限、外部资源或证据。
3. 用 [workspace.py](../scripts/workspace.py) 复跑 `audit` 和 `maintain` 预览，再执行 [Git 布局与发布检查](../scripts/audit_workspace_layout.py)。未归类文件、无用途的重复材料、遗留工具输出、失效引用和待维护改动均应为零。已知失败的实验要保留真实状态。
4. 在聊天中列明原件保留路径和待清理的实际路径、原因、风险与恢复依据。按已获明确授权的范围处理，未经授权不删除旧文件、旧仓或历史。在确认恢复前保留原件。清理后再核对最终目录和功能，不把仍有未决项的项目标记为完整迁移。
