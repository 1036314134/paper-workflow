# 新课题初始化、日常维护与远端恢复

在选用双仓模板时按实际任务选择章节。日常改稿和实验按[任务收尾与 Git 授权](../MODULE.md#任务收尾与-git-授权)执行已获委托的提交和推送。发布附件、建立远端等操作另行核对授权。

## 在第一次实验前确定归属

| 材料 | 持久位置 | 完成的判据 |
| --- | --- | --- |
| 论文复现代码、数据或固定来源、方法与基线、真实小基准、完整命令、模型地址和校验值 | 独立的代码仓 | 在没有私仓、共享目录和作者配置的环境里按公开说明跑通。公开前复核历史、许可和匿名要求 |
| 主稿、文献、模板、正式图源、研究工具、来源、核实过的小表和必要测试 | 私有主仓的普通目录 | 与论文使用的代码提交和数据一一对应，递归克隆即具备构建所需的项目文件 |
| 原始运行、难以再生的重型材料、批注原件和需原样保留的PDF | 本机保留到同一私有仓的版本附件通过下载恢复 | 私仓清单记载相对路径、父版本、顺序、大小和 SHA-256。每次只增加有变化的文件 |
| 编译中间物、预览、配置覆盖、环境、缓存和流程临时状态 | Git 忽略的本地目录 | 删除之前查实没有唯一输入、重要批注、运行状态或手工编辑成果 |

研究主仓、代码仓和大文件归档有各自的权限。建立私有仓、许可变更、公开发布、提交、推送、建立分支和删除均须遵守用户授权。仅处理架构的任务不触发运行实验或修改稿件。

## 初始化

先核对用户指定的研究根、上级 Git 边界、两仓身份、投稿目录、已有文件和授权。下例按 PowerShell 给出，替换为项目的实际路径、无凭据的 HTTPS 地址和 PDF 前缀。在技能目录运行。

```powershell
$paths = @('--workspace',(Join-Path $HOME 'research/Example'),'--repository','owner/PrivateStudy',
           '--code-repo','Example','--code-url','https://github.com/owner/Example.git',
           '--paper-repo','papers/venue','--prefix','Example_Venue')
python -I -B 03-workspace/scripts/init_workspace.py @paths
python -I -B 03-workspace/scripts/init_workspace.py @paths --apply
```

[初始化工具](../scripts/init_workspace.py) 默认预览。`--apply` 只写入本地说明、根目录白名单、工作区配置、归档与恢复工具、测试和目录。接受空目录、只有独立代码仓的目录或只含本仓 Git 元数据的目录。没有代码仓时不创建空子模块或虚构 gitlink。工具不访问网络，不改 Git 设置，不生成无数据的论文和实验。已存在的研究工程走[隔离迁移](migration.md)，保留原稿、未提交内容和已有归档。若项目还未决定实际远端，不虚构地址，先安排已知的本地文件和目录。

1. 按授权建立外层私有主仓。为代码仓准备独立的 README、自己的忽略规则和真实复现入口。核对实际可取回的代码提交。获准接入已有远端时以 `git submodule add <CodeURL> <CodeRepo>` 接入，已有代码仓先检查历史与工作树，不覆盖、重克隆或强制改写。检查 `.gitmodules`、两仓 `origin`、子模块 HEAD 和主仓 `git ls-files -s -- <CodeRepo>` 的 `160000` 记录。提交前先确认 gitlink 目标存在于代码远端。
2. 核实 `archive/workspace.json`。已知 GitHub 数字 ID 时用 `--repository-id` 固定私仓身份。`keep_runs` 列出仍在使用、必须保留的运行目录名。`originals` 可指向已验证的旧原件 Git 提交、相对路径和 SHA-256。新工程默认 `legacy: false`。除非确实有同格式的历史 zstd 基包，勿开启旧包兼容。
3. 初始验证运行 `python -I -B -m unittest discover -s tests` 和 `python -I -B scripts/archive.py status --quick`。按[项目核对表](templates-and-checklist.md)检查真实源文件、隐私和 Git 白名单。代码和论文就绪后运行本模块的私有布局审计和真实冷启动检查。
4. 项目专用依赖、构建和数值判据随首个真实实验或稿件补齐，不能留到清盘时才找材料。在私仓说明中列出可直接复用的安装、编译、重绘和复算命令及工具版本。通用部分使用 Python 3.13 和 requests，历史 zstd 基包还需 zstd 可执行文件。

## 项目专用入口

- `scripts/recovery/paper.py --output <空目录>` 独立编译主稿并核对引文、图表、页数和版面。支持 `--version YYYYMMDDvN` 从历史提交取稿和同版校验清单，支持 `--redraw` 从受托管输入独立重绘。保留编译器、字体、矢量转换参数及版面判据。构建失败时不能把本机已有 PDF 视作成功。
- `scripts/recovery/evidence.py` 从冻结输入复核覆盖范围、数值、条件、种子、单位与数据划分。`--full` 补查原始运行、必要数组、清单和完成回执。依赖外部共享库的计算只能在有对应输入时宣称可复算。不能复算的测量保留其冻结来源，逐项标明覆盖范围。
- `scripts/recovery/benchmark.py` 可在私仓调度独立的代码仓验收。对外公开的安装、真实样本、模型来源与命令必须在代码仓内闭合。论文级规模复算的证据单独记录。
- `scripts/restore.py` 将以上构建与核验串联。没有项目专用入口就明确停止。

## 每次改稿和补实验

在有配置的项目按[日常整理入口](submissions.md)执行收尾并复查。实验独立运行时不读取或改写论文内容。重做旧稿、迁移已有文件夹或升级项目内旧版脚本均需属于用户本轮范围。


1. 新运行使用 `experiments/runs/<UTC-run-id>/`，不要覆盖旧运行。保存协议、输入版本、配置、种子、数组、结果和真实状态。完成记录使用 `completed.json`、`complete.json` 或 `progress.json`，明确完成状态。未确认、仍在运行、失败或局部缺失的结果先保留，不自动归档和清理。
2. 将审核过的轻量表、来源与可复算依据放到 `experiments/derived/<id>/`。选择正确的运行输入后再更新 `archive/paper/` 下的配置和正式统计，复算所需的统计量。候选写在 `working/`。防止不全的重算脚本覆盖冻结的基线、排名、配对比较或耗时。更新论文的同时重绘并核验图文一致性。
3. 使用固定稿名和[版次规则](paper-commit.md)。需要编译输入校验值的工程将版次元数据和对应稿件在同一获准提交保存。PDF 名为 `<Prefix>_YYYYMMDD_v<N>.pdf`，最新版放在本次投稿根层，历史版与旧 Word 一起进入 `backups/`。原 `working/manuscript_backups/` 按[文档整理](submissions.md)安全迁入。公开代码仓不携带论文材料。旧 Word 转 TeX 时核对公式、引用和图表，保留批注来源。仅在明确授权按原稿日期重建历史时逐版提交，说明重建依据，区分实际提交日期和稿件日期。
4. `scripts/archive.py status --quick` 只统计运行路径差异，日常不读取大数组。去掉 `--quick` 检查 SHA-256。`--remote` 比对已发布附件元数据。`--json` 支持脚本读取。另查工作树、未推送提交、本机覆盖和忽略目录。独有的原件复制到 `archive/inbox/`，仍属本地待备份。预览、过程稿、受限数据和密钥不得整目录打包。
5. 已核验的轻量输入按本轮或长期委托提交、推送。换机、投稿、返修、阶段结束或不愿承担本地丢失风险时，再按实际需要归档。若只有本机保存原始数据，即使已推送结果表，仍应明确这些原始文件尚不能从远端恢复。

## 增量归档

从私有主仓根目录运行。以下示例的版号、运行和文件按项目替换，各选项可重复或省略。将不同日期的多批实验放到同一里程碑中即可。

```powershell
$items = @('--tag','submission-v1','--run','20240101T000000Z_demo','--pdf-version','20241201v1',
           '--file','archive/inbox/annotated.docx')
python -I -B scripts/archive.py prepare @items --dry-run --list-files
python -I -B scripts/archive.py prepare @items
python -I -B scripts/archive.py verify --stage --version submission-v1
```

多次投稿使用 `prepare --paper papers/VenueA --pdf-version 20241201v1` 明确选择。每次准备一份投稿的版本，可以并入多个已核实运行。省略 `--paper` 时使用当前稿。可重复指定 `--file` 选择该投稿根层或 `backups/` 的 Word、`submissions/<stage>/` 的实际 PDF、ZIP、TXT 或 Word，以及 `archive/inbox/` 的原件。默认不搜集其他附件。批注、评审意见和投稿原件核实保密要求、共享范围与授权。只有本机的文件不能算远端已备份。

先查文件、协议和许可，复核详细选择列表。工具将新内容放进本地 `working/archive-build/<tag>/`，只把新清单写到 `archive/snapshots/<tag>.json.gz`。旧文件未在本地出现不表示删除。已归档 PDF 如有冲突必须改用新版本。先检查清单、分卷及忽略规则，获准后提交并推送清单。GitHub 操作使用 Git HTTPS 凭据或当前进程的 GH_TOKEN，禁止将令牌放进命令行、脚本、清单或日志。

`python -I -B scripts/archive.py publish --tag submission-v1` 预览私仓身份、主分支、代码提交、历史依赖与新分卷。仅另获授权时加 `--apply` 创建或续传私有草稿并发布。保留同一提交和分卷，上传中断时以原命令重试。不能用覆盖、删除或改写旧标签解决冲突。正式发布后独立下载验证。以后备份必须保留全部父版本附件。只存在本地的清单和分卷不算远端备份。

若本地待上传的分卷丢失，但原件与清单仍在，可用 `python -I -B scripts/archive.py prepare --tag submission-v1 --rebuild` 严格按原哈希重新生成。原件、压缩工具或分卷字节不一致时停止，保留历史清单。

## 可选的本地 README 译本

代码仓可以只提供一份 `README.md`。若项目另行维护私有译本，在代码仓配置忽略 `README.zh-CN.md`，核实索引中没有该文件。经授权在研究主仓跟踪 `archive/README.zh-CN.md` 后，发布检查会核对归档副本、已存在的本地译本和两种说明中的运行入口。恢复时仅在 `scripts/restore.py --mode research` 或 `--mode full` 后明确加 `--restore-local-readme` 才会写入本地译本。先核对目标仓的忽略规则，保留有冲突的副本。

## 还原和清理前

按 `--pdf-version` 新建归档时，每个投稿的每个版号选择一份主稿 PDF 或完整的同版 `_en.pdf` 与 `_zh.pdf`。混用或缺少一份时应核对文件，不能用另一版凑对。已登记的旧快照中若有带历史标签的文件，恢复时核对清单和哈希，按旧名保留在备份目录，不把它们当作当前稿。

- `python -I -B scripts/restore.py --mode pdf --paper papers/VenueA --version submission-v1 --target working/check` 只恢复指定投稿的稿件 PDF。省略 `--paper` 按各自前缀恢复全部投稿的 PDF。历史 PDF 和 Word 均回到所属 `backups/`。通过 `--file` 归档的 Word 与正式投稿附件需用 `--mode archive` 或 `--mode assets`。只用本地缓存时加 `--offline` 并说明未核验远端。
- 在独立目录 `git clone --recurse-submodules <PrivateURL> study`，核对私有提交与代码固定提交。以干净环境安装版本化依赖。不要用默认分支最新代码替代 gitlink 指定的版本。
- `python -I -B scripts/restore.py --mode research` 检查论文和轻量研究输入。`--mode paper --version 20241201v1` 从当前主仓历史取指定稿。`--version submission-v1 --target working/restore-check` 只恢复至给定标签的累计归档。恢复某一里程碑对应的完整研究版本时核对该标签的私仓提交，再用 `--mode full --version submission-v1`。没有归档的项目不运行完整附件验收。
- `scripts/archive.py verify` 默认重新下载并核对。`--offline --cache <目录>` 只能证明缓存有效。完整验收还要验证文件级恢复、真实编译、重绘、统计值和独立代码 benchmark。分别报告实际测试的范围。
- `scripts/archive.py clean --dry-run --verify` 只列出已结束、未受保护、本地内容完全匹配并已重新校验远端的运行，绝不删除文件。先人工复核其他未归档原件、仍被引用的运行、工作树与未同步修改。只有用户明确授权并且相应内容恢复通过后，才可按指定范围清理。范围仅限用户指定的项目。
