# 工作区模板与验收核对表

空工作区优先按[初始化与日常维护](daily-maintenance.md)生成项目自带入口、测试和根目录白名单。下面的手工示例供已有项目迁移或定制。生成器已经在根目录限制稿件内容，无须叠加相互矛盾的忽略规则。

本模板适用于已选用私有主仓和独立复现代码子模块的项目。将 `<WorkspaceRoot>`、`<CodeRepo>`、`<PaperRel>`、`<venue>` 和 `<package>` 换成实际路径及名称。示例采用 `papers/<venue>/`。选用 `paper/` 或 `manuscript/` 时，统一替换根目录白名单及命令中的相对路径。已有独立论文仓仍适用论文目录白名单，未授权迁移时保留旧边界。

## 私有主仓 README.md

用本项目真实的远端、版本、解释器、依赖和已验证的命令填入模板。版本清单和恢复脚本按实际工程设计。下面的 `paper`、`research` 和 `full` 是分层恢复的示例，只有项目确实提供这些命令时才写入 README。固定提交号可保存在发布说明或引用该版本的外部记录中，避免要求文件包含其自身提交哈希。

````markdown
# <CodeRepo> 私有研究工作区

论文公开引用 [<CodeRepo>](<PublicURL>)。本仓及其版本附件保持私有。公开读者可直接按[代码说明](./<CodeRepo>/README.md)安装和运行实验。

| 位置 | 内容 |
|---|---|
| `<CodeRepo>/` | 本版固定的代码子模块，包含方法、基线、消融、配置、数据和评测入口 |
| `papers/<venue>/` | `main.tex`、文献、会刊模板与正式图件 |
| `scripts/papers/`、`scripts/recovery/` | 论文构建、绘图、恢复和核验工具 |
| `docs/`、`experiments/derived/` | 科学协议、选定的结果与绘图输入 |
| `archive/` | 版本和校验清单、必需的历史资料 |
| 私有 Release | 按版本保存的历史运行和约定的原件备份 |
| `experiments/runs/`、`working/`、稿件 `working/` | 本机运行和构建目录，默认不随 Git 克隆 |

## 恢复 <恢复版本>

需要两个远端的读取权限，完整恢复另需私有附件读取权限和 <所需磁盘空间>。编译环境为 <TeX 发行版、引擎、字体、转换器及版本>，实验环境为 <解释器、锁定依赖、硬件和模型来源>。凭据由本机凭据管理器提供。

```text
git clone --recurse-submodules --branch "<VersionTag>" "<PrivateURL>" "<FreshDir>"
cd "<FreshDir>"
git rev-parse HEAD
git ls-tree HEAD -- "<CodeRepo>"
git -C "<CodeRepo>" rev-parse HEAD
```

核对主仓与目标版本一致，代码子模块的提交等于主仓记录的提交。在独立的项目环境中按下列命令选择恢复范围，各模式使用不同的空输出目录。

```text
python -m pip install -r scripts/recovery/requirements.txt
python -I -B scripts/restore.py --mode paper --output working/paper-check
python -I -B scripts/restore.py --mode research --output working/research-check
python -I -B scripts/restore.py --mode full --output working/full-check
```

- `paper` 从主稿、文献、模板和正式图件构建 PDF，检查 <本版适用的引用、页数、文本和渲染依据>。
- `research` 另从冻结输入重绘 <实际图件>、复核 <实际统计表>。独立评测按 <真实命令与结果范围> 执行。
- `full` 再下载 <版本附件及清单>，校验分卷后恢复并核对 <实际归档范围>。目标文件相同时复用，不同时保留原件并报告冲突。恢复不会自动重启历史实验。

本版未包含 <真实的外部依赖、未归档资料及影响>。编译产物可由源稿重新生成。原始字节的恢复范围以附件清单为准。
````

## 私有主仓 AGENTS.md

将本节放在项目标题之后。保留项目资源只读、存储和并行限制、暂停运行、图件风格及其他仍适用的专属约定。项目要求与默认规范冲突时遵循有效授权及明确的任务范围。

```markdown
## Workspace & Git Boundary

内层代码仓的 Git 提交标题、正文和合并说明均使用英文，私有阶段同样适用。外层研究主仓和稿件版本沿用各自的提交约定。未经明确授权，不改写既有历史。

论文项目改名时，先询问新旧名称、改动范围、备份与远端操作，等用户答复后再开始。默认按 paper-workflow 的仓库部署策略（`03-workspace/references/project-rename.md`）原地快速改名，保留历史会话和实验原件。

`<WorkspaceRoot>/` 为私有研究主仓，`<CodeRepo>/` 是唯一的公开复现代码子模块。`papers/<venue>/` 是由主仓跟踪的普通稿件目录。代码仓只保存公开复现所需的实现、真实数据与来源、基线、模型适配和实验入口。不得把论文、研究文档、私有配置、测试、运行目录、助手会话和凭据纳入公开仓。

- 稿件维护 `main.tex`、文献、模板、正式矢量 EPS 和非实验图对应的可编辑 PPTX。更新主稿后在独立构建目录编译，核对引用、图文、数据和术语。本轮明确要求定稿排版时，对最新投稿版本执行严格检查。
- 编译检查通过后按本地日期取号。单语 PDF 文件名为 `<Prefix>_YYYYMMDD_v<N>.pdf`。双语稿增加 `main_zh.tex`，两种 PDF 分别在扩展名前加 `_en` 和 `_zh`，必须同版。旧稿及旧 Word 原名进入 `backups/`，不覆盖同名文件。编译稿和缓存不进入 Git。需要逐字节保存的原件按授权另存私有版本附件，并核实恢复。
- 获准提交后、改稿前，指定稿件目录运行 `paper_commit.py begin`，在主仓外保留本轮独立预期稿。完成后运行 `check`，获准且校验通过时可使用 `commit`，摘要采用与 PDF 对应的 `YYYYMMDDvN`。有既有修改、额外暂存、子模块变动或无法隔离的内容时保留工作，跳过提交。
- 原始实验输出归 `experiments/runs/<UTC-run-id>/`，选定轻量结果和制图输入归 `experiments/derived/`，科研协议归 `docs/`。可在本机只读复用已核实的共享资源。公开复现和私有恢复均不得依靠旧机器路径、共享卷或隐含缓存。
- 在修改前核对 paper-workflow 的 Git 委托。已有明确的长期委托时，验证通过后自动提交并按授权推送本轮改动，核实远端提交号。先代码仓后主仓。按本轮限制执行。额外分支、发布附件、传输敏感数据、改写历史和清理原件仍须各自授权。
- 变更代码、稿件或归档时，核对固定提交和版本附件的一致性。远端备份更新后在新位置实测恢复。相同文件校验后复用，不同文件保留并报告冲突。
```

## 论文目录的 `.gitignore`

以下白名单放在 `papers/<venue>/.gitignore`、`paper/.gitignore` 或旧独立论文仓根。私有主仓需允许访问该目录及其 `.gitignore`。如仅用主仓根的忽略文件，将所有规则加上完整的稿件目录前缀，并核实每一级父目录都可进入。项目沿用其他固定名称时逐项替换，另有补充稿时按文件名放行。

```gitignore
/*
/working/
!/.gitignore
!/main.tex
!/main_zh.tex
!/*.bib
!/*.cls
!/*.bst
!/*.sty
!/figures/
/figures/*
!/figures/*.eps
!/figures/*.pptx
!/poster/
/poster/**
!/poster/**/
!/poster/**/*.ai
!/poster/**/*.bib
!/poster/**/*.bst
!/poster/**/*.cls
!/poster/**/*.drawio
!/poster/**/*.eps
!/poster/**/*.idml
!/poster/**/*.indd
!/poster/**/*.jpeg
!/poster/**/*.jpg
!/poster/**/*.md
!/poster/**/*.png
!/poster/**/*.pptx
!/poster/**/*.psd
!/poster/**/*.sty
!/poster/**/*.svg
!/poster/**/*.tex
!/poster/**/*.tif
!/poster/**/*.tiff
/poster/exports/
/poster/working/
/poster/**/.*
!/supplement/
/supplement/*
!/supplement/supplement.tex
!/supplement/supplement_zh.tex
!/supplement/references.bib
!/supplement/figures/
/supplement/figures/*
!/supplement/figures/*.eps
!/supplement/figures/*.pptx
!/review/
/review/*
!/review/round-0[1-9]/
/review/round-0[1-9]/*
!/review/round-0[1-9]/round.json
!/review/round-0[1-9]/reviews.md
!/review/round-0[1-9]/reviews_zh.md
!/review/round-0[1-9]/decision.md
!/review/round-0[1-9]/response.tex
!/review/round-0[1-9]/response_zh.tex
!/review/round-0[1-9]/response.md
!/review/round-0[1-9]/response_zh.md
!/review/round-0[1-9]/references.bib
!/review/round-0[1-9]/figures/
/review/round-0[1-9]/figures/*
!/review/round-0[1-9]/figures/*.eps
!/review/round-0[1-9]/figures/*.pptx
!/review/round-[1-9][0-9]/
/review/round-[1-9][0-9]/*
!/review/round-[1-9][0-9]/round.json
!/review/round-[1-9][0-9]/reviews.md
!/review/round-[1-9][0-9]/reviews_zh.md
!/review/round-[1-9][0-9]/decision.md
!/review/round-[1-9][0-9]/response.tex
!/review/round-[1-9][0-9]/response_zh.tex
!/review/round-[1-9][0-9]/response.md
!/review/round-[1-9][0-9]/response_zh.md
!/review/round-[1-9][0-9]/references.bib
!/review/round-[1-9][0-9]/figures/
/review/round-[1-9][0-9]/figures/*
!/review/round-[1-9][0-9]/figures/*.eps
!/review/round-[1-9][0-9]/figures/*.pptx
!/submissions/
/submissions/*
!/submissions/initial/
/submissions/initial/*
!/submissions/initial/submission.md
!/submissions/round-0[1-9]/
/submissions/round-0[1-9]/*
!/submissions/round-0[1-9]/submission.md
!/submissions/round-[1-9][0-9]/
/submissions/round-[1-9][0-9]/*
!/submissions/round-[1-9][0-9]/submission.md
!/submissions/camera-ready/
/submissions/camera-ready/*
!/submissions/camera-ready/submission.md
/**/*.local.*
/**/.env*
/**/~$*
# PDF-only templates: explicitly allow each referenced vector figure, e.g.
#!/figures/model.pdf
/figures/*-eps-converted-to.pdf
```

若模板要求 `\includegraphics{figures/model.pdf}`，将对应的 `!/figures/model.pdf` 单独取消注释。不得批量放行所有 PDF。提交流程见[本地提交步骤](paper-commit.md)。

## 私有主仓的 `.gitmodules` 与 `.gitignore`

`.gitmodules` 中的名称、子目录和 `--code-repo` 一致，示例如下。检查器接受一个直接子目录和无凭据的 GitHub HTTPS 地址。Git 索引还须包含该路径的 `160000` 记录。只添加配置文件无法固定代码版本。

```ini
[submodule "<CodeRepo>"]
    path = <CodeRepo>
    url = https://github.com/<Owner>/<CodeRepo>.git
```

根目录白名单按实际内容裁剪。保留投稿子目录自己的上述白名单。以下示例只放行明确的恢复入口与小型输入，嵌套数据和所需辅助文件逐项补入。`<CodeRepo>/` 由子模块管理，父仓严禁收录其普通文件副本。

```gitignore
/*
/working/
!/.gitignore
!/.gitattributes
!/.gitmodules
!/README.md
!/AGENTS.md
!/<CodeRepo>/
!/papers/
/papers/*
!/papers/README.md
!/papers/<venue>/
!/scripts/
/scripts/*
!/scripts/restore.py
!/scripts/archive.py
!/tests/
/tests/*
!/tests/test_*.py
!/scripts/papers/
/scripts/papers/*
!/scripts/papers/*.py
!/scripts/papers/*.mplstyle
!/scripts/recovery/
/scripts/recovery/*
!/scripts/recovery/*.py
!/scripts/recovery/requirements.txt
!/docs/
/docs/*
!/docs/protocol.md
!/experiments/
/experiments/*
!/experiments/derived/
/experiments/derived/*
!/experiments/derived/summary.csv
!/experiments/derived/checksums.json
!/archive/
/archive/*
!/archive/manifest.json
!/archive/pdf.json
!/archive/history.json.gz
!/archive/workspace.json
!/archive/README.zh-CN.md
!/archive/snapshots/
/archive/snapshots/*
!/archive/snapshots/*.json.gz
!/archive/paper/
/archive/paper/*
!/archive/paper/README.md
!/archive/paper/edition.json
!/archive/paper/research.json
!/archive/paper/literature-evidence.json
!/archive/paper/working/
/archive/paper/working/*
!/archive/paper/working/figure-inputs.json
.env*
*.local.*
~$*
__pycache__/
```

用仓库自己的规则保护编译稿、`working/`、临时材料、原始运行和机器配置。白名单不替代核查已跟踪文件及历史。若本机使用 `configs/storage.local.json`，用可重建的示例或环境接口提供说明。凭据不得写进配置、归档、项目命令或日志。

## 恢复清单与更新

- 在私有主仓保存可执行的恢复入口和版本清单。记录代码子模块提交、必要输入及校验值、依赖与工具版本、应生成的输出和判据。按相对路径登记文件。用项目的版本标签或其他固定标识关联主仓版本和附件，不把机器绝对路径或临时下载地址作为持久来源。
- 私有附件按实际需求保存难以重建的原件。记录版本、分卷顺序、名称、压缩方式、大小、SHA-256 和解包后逐文件校验清单。按需压缩清单并校验其内容。资料含受限数据、第三方权重或保密内容时，先核实许可及用户授权。未经许可不上传，列出依赖和恢复影响。
- 恢复时验证路径边界、重复项和链接。下载可续传，完整分卷须校验后再复用。解包到隔离路径，校验通过后再恢复。已有路径与清单不同则保留并报告，禁止静默覆盖、删除或把多版内容混成一次成功验收。
- 新版本分别检查两仓的实际目标提交、附件和清单。代码更新须先保证被固定的提交能从公共远端取回。附件使用新版本和文件名，继续保存旧版本引用的内容。重新克隆并核验本次版本，记录哪些环节已实测、哪些仍有外部条件。

## 内层代码仓 .gitignore

与内层已有规则合并，并核对后续反向匹配规则。忽略规则只影响未跟踪项，索引和磁盘内容需分别核验。

```gitignore
# Python and package builds
__pycache__/
*.py[cod]
*.egg-info/
build/
dist/
.venv/
venv/
.cache/
.pytest_cache/
.mypy_cache/
.ruff_cache/

# Machine-specific configuration
.env*
!.env.example
/configs/*.local.*

# Workspace assets and generated output
/outputs/
/experiments/
/papers/
/tests/
/docs/
```

### 已有仓库的发布清单

按实际消费者决定文件归属。稿件目录混放的必要结果表归入 `results/tables/`。调整文件名时，同步命令、图表索引及数据读取路径，保留列名、数值与行序。运行依赖测试或制图目录中的辅助函数时，先将该函数纳入公开包，再调整忽略规则。检查结果表及其说明未被父目录的忽略规则意外排除。

用 `git ls-files` 核对跟踪清单，`git check-ignore -v` 核对具体规则。仅对获准从索引移除的路径使用 `git rm --cached -- <path>`，保留工作树原件。仅适用于当前克隆的工具规则可放入 `git rev-parse --git-path info/exclude` 指向的文件。项目的本机覆盖文件 应由仓库自己的 `.gitignore` 保护。

## 从论文确定覆盖范围

逐表逐节对照当前正文、附录、协议配置（含候选池）、第三方库和实际工厂。核查每一个 ID。名称不同的别名要能追到同一个实现。首次搭建可从已有研究协议建表，投稿前与定稿重对。此映射可直接用于 README。仅供本地追溯的私有来源路径留在外层。

| 论文表/小节 | 数据集、归档成员、划分/掩码 | 主方法、全部对照及消融 ID | 模型、权重与推理目标 | 全量入口/参数、输出、聚合口径 |
|---|---|---|---|---|
| 每张正文及附录表逐项填写 | 列出精确输入，区分真实子集与论文全量 | 对照 `src/` 中工厂的可调用目标、配置和许可证 | 对照固定来源和包内适配器 | 对应表头、行列、单位和样本数 |

从共享库提取时，连同传递导入、预处理、权重接入、参数和必要第三方声明一起检查。逐一验证科学库封装或 vendored 模块在独立安装下的拟合与推理。公开项目只保存论文对应的固定快照，后续研究仍可只读复用共享库更新的版本。

## 内层 README 模板

`README.md` 面向仅取得代码仓的读者。核实说明中的命令、参数、依赖、版本、表头和数值，所有相对链接都应落在公开清单内。

仅精简投稿附件时，用包内 README 说明实际提供的文件和命令，仓库文档继续描述完整公开版本。

以下是章节的可填写正文骨架。用真实标识、已支持的参数和实际输出逐项替换尖括号。没有预训练模型的实验说明其训练方式。参考结果如已公开，注明表的对应关系和数值核对口径。

````markdown
# <Method>

## Method and comparison methods
<Task, public API, and package structure.>

| Paper name | Registry ID | Implementation / pinned upstream | Dependency group | Used in |
|---|---|---|---|---|
| <Each baseline, ablation and control> | <id> | <package.module:symbol, version, license> | <group> | <tables/sections> |

## Installation
<Supported Python, OS, accelerator/runtime versions, RAM and GPU requirements.>

```bash
python -m pip install .
python -m pip install ".[baselines]"
python -m pip install ".[neural]"
python -m pip install ".[models]"
```

<Give exact commands for each tested environment. Where a pinned upstream needs --no-deps, list its prerequisites, source URL and immutable commit. If environments are separate, give per-model commands and the tested summary merge command or resume procedure.>

## Datasets
| Dataset and scope | Source / license | Archive and member | Channels / frequency | Protocol |
|---|---|---|---|---|
| <Full data or named subset> | <Official URL, license> | <data/file, member> | <targets, units, sampling> | <split, window, mask and seed entries in data/datasets_metadata.json> |

```bash
<command to verify hashes, decompress or open the archives, and load the bundled series>
<if full data is downloaded: exact data preparation and verification command>
```

## Pretrained models
| Model ID | Official weights and fixed revision | Official source and commit | Code / weight licenses | RAM / VRAM, batch | Adapter / offline option |
|---|---|---|---|---|---|
| <id> | <Hub link, repo ID, revision or equivalent> | <source URL, SHA> | <licenses> | <tested or documented requirements> | <package symbol, CLI option or environment variable> |

```bash
<first-run download and inference command using the fixed revision>
<offline inference command with a reader-supplied model directory>
```

## Quickstart
```bash
python examples/quickstart.py
```
<Expected observable result and what this example exercises.>

## Reproducing the paper
| Paper table / section | Full command and protocol | Inputs and options | Generated table / metrics |
|---|---|---|---|
| <Each main and appendix experiment> | <actual end-to-end command> | <dataset, models, masks, seeds, etc.> | <output path, rows, units, aggregation> |

<Give a small real-data command using the same evaluation code. If applicable, document optional replay of bundled reference inputs and the statistics that it checks.>
````

说明文档和公开配置不引用机器覆盖、共享存储、工作区外的未公开文件或硬编码盘符。模型的下载和离线命令须分别对应真实 CLI。`--no-deps` 仅用于已验证的特定冲突，不能当作通用安装建议。

### 数据元数据与实现映射

`data/datasets_metadata.json` 可按下列结构记录，每个条目关联真实成员。划分用明确区间语义（示例为零基半开区间），掩码参数和随机种子须可重放。多档实验补齐每项设置。示意字段的值均须替换为真实值。

```json
{
  "datasets": [{
    "id": "<dataset_id>", "archive": "<archive.npz>", "member": "<array_key>",
    "sha256": "<SHA-256 of archive bytes>", "source": "<versioned official URL>",
    "license": "<redistribution terms>", "frequency": "<sampling interval>",
    "channels": ["<target channel>"],
    "splits": {"train": [0, 6000], "validation": [6000, 8000], "test": [8000, 10000]},
    "window_length": 96, "mask_rule": "<generator and parameters>", "seed": 42
  }]
}
```

50 MiB 级单文件提前检查，100 MiB 级单文件按发布阻断处理。总预算另按目标托管和投稿限额核对。适合分发的全量评测数据优先压缩跟踪。若全量超限，记录真实标准子集的来源、选择算法、许可与 `subset: true`。同一批入口均须能跑。全量构建脚本给出固定官方直链、下载校验、解压、通道/时间轴/划分对齐与产物校验。限制条件影响全量获取时标清涉及的实验。LFS 指针、空归档、单页说明、随机演示和冻结分数均不能充当真实基准输入。

已有协议和真实工厂优先。复杂注册可补充 `configs/release_inventory.json` 来消除别名歧义，继续与实际工厂、模型配置和论文对照。示意如下。

```json
{
  "baselines": {"linear": "demo.baselines:linear"},
  "ablations": {"without_gate": "demo.variants:without_gate"},
  "models": {"example_model": {
    "target": "demo.models:ExampleModel", "repo_id": "<org/model>",
    "revision": "<weight commit>", "source_url": "<official repository URL>",
    "source_commit": "<source commit>", "license": "<weight/code license>",
    "memory": "<RAM, VRAM and batch size>", "offline_arg": "--model-root"
  }}
}
```

## 存量重构前


1. 按[工作区规范](../MODULE.md)选定布局。核对仓库根、`.git` 为目录还是指针、子模块与对象库、分支、HEAD、远端、暂存、未暂存、未跟踪以及重要忽略文件。普通索引可检查 `git branch -avv`、`git ls-files --stage`，检查远端地址时隐藏凭据。特殊索引、过滤器或审计受限时说明未查范围。
2. 从论文逐表映射和协议出发，再追踪当前实验入口、包导入、数据、权重及公开来源。若本地只读冻结档案，追溯该档案对应的计算实现，按许可固化到内层。反向核查外层制图、论文构建与派生分析脚本的 `import`、`sys.path`、路径拼接、配置参数和子进程工作目录。
3. 若已有独立论文仓，先保留完整历史及未提交内容并核实恢复位置。若缺少历史的远端副本，应在明确授权下另行归档并核验。切换主仓前比对用户修改和历史稿、图件及批注。已有混放历史须检查作者资料、旧稿和原型的泄露风险。未经明确授权不得改写或删除旧历史。

| 来源 | 用途与依赖证据 | 目标与处置 | 验证 |
|---|---|---|---|
| 旧 `src/`、配置、实验入口 | 由哪些实验或外层工具调用，哪些修改只在本地 | 按文件比对并整合进内层，保留科学参数 | 从内层运行最小示例，核对导入位置及输入 |
| `scripts/papers/` 和保留的分析脚本 | 旧包导入、以当前目录拼接的旧配置或数据路径 | 保留在外层，改用内层公开接口或可配置输入 | 切断旧路径后复核构建、制图和分析入口 |
| 原始运行、稿件、说明与监督记录 | 按实际路径标明原件及消费者 | `experiments/`、`papers/`、`docs/`、`working/` 原位保留 | 引用仍可解析，原件保持完整 |
| 重复原型、脚本、测试或缓存 | 列出唯一内容、剩余消费者及恢复来源 | 仅已确认冗余的具体路径进入拟删除清单 | 核对差异、依赖和恢复方式 |

**破坏性清理前**，在聊天中提交以下两张清单，填入规范化的实际路径。Git 历史、暂存区、未跟踪修改需分别交代恢复来源。若只有外层仓库含某段历史或某项本地工作，应先按用户选定的方式保存并核验。待用户明确确认所列范围，再执行清理。目标路径或状态变化时重新核对。

| 外层固定保留清单 | 目录内的原件或仍在使用的入口 |
|---|---|
| 填写实际路径 | 至少逐项列出四类研究资产、保留的脚本、外层 README 与 AGENTS，以及内层代码仓和现有历史。补充项目自有条目 |

| 外层拟删除清单 | 删除依据与影响 | 已核验的保留位置或恢复方式 |
|---|---|---|
| 逐项填写，只列已核实的冗余项，保留在用的 `.git` 与 `.gitignore` | 对旧 `.git` 写明原远端、历史选择、分支与未提交状态。对旧源码、脚本、配置写明依赖已解耦 | 写明本地改动、仅本地存在的历史和唯一文件的实际去向 |

只读模式在给出映射、依赖与清单后结束。实施模式先完成内层整合和外层工具解耦，再执行已确认的逐项清理。不要按目录名一次删除整个 `scripts/`，也不要对研究原件做未经单独授权的移动、覆盖或删除。

## 改造后验收

| 范围 | 执行与判据 |
|---|---|
| 私有主仓 | `--layout private` 下检查根目录、明确的稿件子目录、`.gitmodules` 和唯一代码 gitlink。主仓跟踪必要研究输入与恢复入口，不含编译稿、机器配置或原始运行目录。另行核实主仓和附件实际可见性。 |
| 代码子模块 | 在代码仓检查实际 Git 根、分支或分离 HEAD、`origin`、工作树和跟踪清单。当前提交须与 gitlink 一致。核对本地配置覆盖被忽略，公开材料中无稿件、内部资料及历史泄露。 |
| 旧独立模式 | 仅在旧布局使用。外层非 Git，代码仓和论文仓各自独立。核对两仓边界，单独说明外层资料的恢复来源。 |
| 数据与模型 | 验证每份归档的 SHA-256 和真实解码结果，核对成员、通道、划分、窗口和掩码。核实模型来源、锁定版本、许可证、适配与离线挂载，逐项注明实际已推理的模型。 |
| 基线与实验 | 注册 ID 覆盖每项基线、消融、控制与模型。逐节核对输入、实际计算、统计汇总和参考表，确认每个主入口可从空输出开始。 |
| 冷启动 | 只复制跟踪文件，在无私有挂载的干净环境安装、导入、实跑 quickstart、读取真实数据、用主入口实算主方法和代表性基线，验新表的行列与样本数。 |
| 主稿 | 核对 `main.tex`、文献、模板、图件及可编辑源。编译后检查文本和页面。新克隆可以没有本地 PDF。归档后确认当前版与历史备份。若要求还原旧稿原件，实际下载并核验外部备份。 |
| 论文工具链 | 逐项检查LaTeX、制图以及受迁移影响的分析入口。先读脚本确认参数和顶层副作用，再运行真实支持的 `--check`、`--help`、导入检查或隔离输出验证。记录具体入口和验证深度。仅检查帮助页时，不据此声称已生成稿件或图件。 |
| 真实远端恢复 | 在新目录克隆指定私仓版本、初始化固定代码提交、核对所有必要输入。隔离旧盘、共享库和缓存，实测构建、图表、基准和目标范围内的全部附件。检查重试时同哈希复用、异哈希保留。仅在对应项目已经实测时才写为通过。 |

### 冷启动配方

按[工作区规范](../MODULE.md)的 `check_cold_start.py export` 和 `run` 两步操作。以下是验收工具读取的 JSON 示例，配方可放仓外。用实际脚本和公开协议替换示例。参数数组每项是一个 argv 元素。

```json
{
  "package": "demo",
  "extras": ["baselines"],
  "quickstart": ["examples/quickstart.py"],
  "data_check": ["scripts/verify_data.py"],
  "registry_check": ["scripts/check_registry.py", "--group", "baselines"],
  "smoke": ["scripts/run_main.py", "--small"],
  "outputs": ["outputs/main.csv"],
  "table_checks": [{
    "path": "outputs/main.csv",
    "method_column": "method",
    "methods": ["proposed", "linear"],
    "metric_columns": ["mae"]
  }]
}
```

`data_check` 校验并解码随仓真实归档。可选的 `registry_check` 在数据检查后、`smoke` 之前执行，调用当前 `extras` 下的实际工厂，逐 ID 导入、构造并做小批量拟合或前向推理。脚本和参数取自对应仓库。对需要另一组依赖或 Python 版本的模型，使用相应解释器、公开权重和新导出的干净副本执行另一份配方，逐项累计覆盖。

`smoke` 使用论文计算主入口，实算主方法与至少一个代表性对照。可选的 `table_checks` 用于长表 CSV/TSV。每项 `path` 必须列在 `outputs`，且是本次评测新生成的文件。示例检查 `outputs/main.csv` 的 `method` 列包含 `proposed` 和 `linear`，并逐行检查这两种方法的 `mae` 可解析为有限数。对于宽表或其他格式，使用项目的对应校验。另行核查数据集、样本数、单位、科学协议、论文表格覆盖和结果来源。仅在本机临时目录执行属于冒烟验证，最终验收还需隔断宿主外层工作区、产物盘和私有缓存。列出未实测的模型及全规模实验。
