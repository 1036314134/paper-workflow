# 多次投稿、作者回复与日常整理

## 先选投稿

在技能根运行 [workspace.py](../scripts/workspace.py)，PowerShell 示例中的 `$root` 指私有研究主仓，`$w = '03-workspace/scripts/workspace.py'`。脚本使用 Python 3.11+，完整归档环境按[初始化与日常维护](daily-maintenance.md)配置。写操作默认预览，核对输出后用相同参数追加 `--apply` 落盘。工具只在本地整理。实际投稿、外部上传、Git 操作和删除原件分别遵循本轮授权。

`archive/workspace.json` 中 `paper` 和 `pdf_prefix` 指向当前稿，`papers` 按完整相对路径登记每次独立投稿的前缀、来源和状态。`papers/README.md` 展示同一信息，自动区域以外可写备注。未指定目标时仅维护当前稿。明确要求继续旧稿时先核实目录，若要切换当前维护对象，用 `select`。只查历史时不切换。

- 会议用简称加届次年份，期刊用简称加首次投稿年份。同一期刊跨年返修继续原目录，独立重投才加 `-02`。尚未选定目标可用 `Draft`。前缀在整个项目内唯一。
- 使用 [init_workspace.py](../scripts/init_workspace.py) 或 `workspace.py init` 初始化。已有旧仓不可在原地重新初始化。无配置先按原项目规则工作，明确要求升级才走[隔离迁移](migration.md)。已有单稿配置可读取，不要仅改当前路径来丢弃旧稿归属。使用多投稿归档前核对项目内工具是否支持 `--paper`。
- 新稿根层保存 `main.tex`、文献和模板。双语项目另放 `main_zh.tex`，可附 `supplement/supplement_zh.tex`。转投时已有的双语源稿一并复制。`figures/` 存放稿件自己的图件。选配 `supplement/supplement.tex`、`references.bib` 和 `supplement/figures/`。补充稿、回复中的本地图件按各自文档目录解析。

## 转投与状态

```powershell
python -B $w transfer --workspace $root --venue VenueB --prefix Demo_VenueB --templates $newTemplate --previous-status rejected
python -B $w select --workspace $root --paper papers/VenueB --status accepted
```

两行是独立场景。仅据实传入 `draft`、`submitted`、`revision`、`rejected`、`accepted` 或 `closed`。转投前确认当前主稿确实是转投起点，保留以前各稿的来源和历史，必要时先对指定版做隔离还原。转投复制主稿、文献、正式图件及补充稿，跳过旧模板、旧回复、旧海报、投稿原件、历史文档和临时构建。新模板参数只接收已核实模板目录中的 cls、bst、sty。新投稿启用后，按新模板调整正文并重编，检查匿名要求、版面限制和引用。新旧实验可以共用已核实来源，历史稿的版号、数据映射和图件保持不变。

## Rebuttal 和期刊多轮返修

```powershell
python -B $w review --workspace $root --round 1 --sent-version 20241210v1 --reviews $reviews
python -B $w review --workspace $root --round 1 --response $reply --revised-version 20241213v2
python -B $w review --workspace $root --round 1 --decision $decision
```

各步确认后分别应用。首次建轮必须给实际被审稿版号。之后可逐项补充，只有确有返修稿才登记返修版号。保留原有审稿人和问题编号、正文修订标记及原始意见。按顺序使用 `review/round-01/`、`round-02/`。同一次投稿的返修正文仍在根层。以下内容按需创建。

| 路径 | 内容 |
| --- | --- |
| `round.json` | 被审稿件的版号 sent 和可选返修版号 revised |
| `reviews.md`、`decision.md` | 审稿意见及实际决定 |
| `response.tex` | 作者回复。使用系统文本框时可改用同名 Markdown |
| `figures/`、`references.bib` | 回复专用图件和文献 |

`review` 只新增或复用同内容文件。日常润色已有回复时直接在所属轮次编辑和核验，不重复导入覆盖。同轮回复只维护一种可编辑格式，最终系统文本另放在投递原件中。已经归档的回执不可绑定到其他版号。真实意见和回复仅存于获准的私有位置。稿件提交工具仅适用于论文目录内的独立修改，涉及主仓配置和索引时按[版本与归档](paper-commit.md)处理。

双语审稿材料可以附加 `--reviews-zh reviews_zh.md` 和 `--response-zh response_zh.tex`。译稿须有同轮同扩展名原件。回复可用 Markdown 或 TeX，同一轮只保留一种可编辑格式。

## 会议海报

每次投稿独立使用 `poster/`。初始化和转投时建立空的 `poster/exports/` 和 `poster/working/`，克隆后按需创建。尺寸、方向、语言、分组层级和源文件名由会场与作者决定。例如 `poster/A0/overview.pptx`、`poster/source/poster.tex` 和 `poster/assets/logo.svg`。转投不复制旧海报。只整理已有材料，不用海报推断录用状态。

- 可编辑源和配套素材随私有主仓跟踪，允许 PPTX、TeX 及模板、文献、Markdown、SVG、EPS、PNG、JPEG、TIFF、AI、INDD、IDML、PSD 与 draw.io。TeX 直接引用的 `figures/*.pdf` 向主仓逐项放行。检查第三方素材许可和文件中的批注、隐藏信息。
- 将打印 PDF 和展示图片放在 `poster/exports/`，预览、缓存和临时构建放在 `poster/working/`。两者都不进 Git，不参加主稿或 Word 版次轮换。要逐字节备份的交付件按原件流程经 `archive/inbox/` 归档。旧仓迁移时显式映射原先散落的海报，保留原名与独有素材，检查链接。

## 实际投递原件

```powershell
python -B $w submit --workspace $root --stage initial --date 2024-12-10 --version 20241210v1 --file $sentPdf --file $sentZip
python -B $w submit --workspace $root --stage round-01 --date 2024-12-13 --version 20241213v2 --file $revisedPdf --file $sentReply
```

只登记确实提交过的材料。阶段还支持 `camera-ready`。文本框中的最终回复按原文保存为 TXT 后选入。所有同阶段文件一次提供，文件名唯一，已归档阶段不覆盖。`submissions/<stage>/submission.md` 保存真实日期、版号与逐文件 SHA-256，私仓仅跟踪清单。实际 PDF、ZIP、Word、TXT 必须列入对应清单并通过哈希核对，由本机保留，按授权通过 `archive.py prepare --paper ... --file ...` 逐件备份。新克隆若缺少原件，`audit` 会单列，需验证原件时加 `--require-originals`。

## 每次工作结束时

按已配置的项目约定和用户授权范围执行适用步骤。只读咨询、进度查询、聊天润色和模拟评价不用整理。未经要求不安装后台监听器。

1. 直接在约定目录写本轮成果。运行保存在 `experiments/runs/<ID>/`，轻量依据在 `experiments/derived/<ID>/`，工作区临时文件归 `working/`。论文编译输出放在各稿的 `working/latex_build/`。仅将已核对、尚无同名目标的新图暂放在该稿 `working/incoming/`，供整理脚本送入 `figures/`。已有正式图按改稿范围单独修订。
2. 有正文变更时先做[编译与归档](paper-commit.md)。论文日常维护运行下列命令。检查预览中的 `paper`、`files`、`moves`、`unmanaged`，只对本轮授权且判定明确的文件执行。已有用户修改或未知文件逐件核实，保留独有输入，禁止整目录收走。

   ```powershell
   python -B $w maintain --workspace $root
   python -B $w maintain --workspace $root --apply
   python -B $w audit --workspace $root
   ```

3. 每个投稿根层仅保留最新的一版 PDF 和可选的一份 Word。双语 PDF 采用[同版配对命名](paper-commit.md)。单语 PDF 采用 `<Prefix>_YYYYMMDD_v<N>.pdf`，Word 可用同名的 `.docx`。Word 按需生成，独立取最新已存在版本，版号可以落后于 PDF。旧文档和原 `working/manuscript_backups/` 中的文档原名平铺到 `backups/`，不进 Git，保留批注和字节。歧义时根据实际交付稿明确 `--keep-word "review.docx"`，不能只按修改时间猜。文档锁、同名冲突、版号歧义或已被跟踪时先保全并解决冲突。确认无需处理后重跑相同预览，应无新增文件或移动。只需针对某个明确的旧投稿整理文档时，可单独使用 `paper_pdfs.py --repo <PaperDir> --prefix <Prefix> --organize`。
4. 仅补实验时用 `maintain --workspace $root --experiments-only --run <ID> --derive metrics.csv` 预览，核实后应用。仅复制明确选择并已核实的 CSV、JSON、JSONL，可重复传入 `--derive`。保留原始运行。缺项或失败不覆盖已确认数据。实验任务不改稿或调整投稿索引。
5. `audit` 检查所有投稿、根层和实验目录杂项、轮次、索引、文档和投递清单。另用 `audit_workspace_layout.py --layout private --mode verify --workspace <Root> --code-repo <CodeRepo>` 核实完整 Git 边界、跟踪文件和代码发布条件。未登记多个投稿的旧工程显式传 `--paper-repo`。两项都不替代真实编译或复算。
6. 从项目根运行 `python -I -B scripts/archive.py status --quick --json`，仅对照路径和本地清单。大批正式实验、首投、返修结束、转投前或终稿等约定节点，按[增量备份](daily-maintenance.md)核对变更、准备并验证增量。标签可用 `20241213-VenueA-rebuttal-r1`。有明确发布授权时再按相应仓库、标签和附件范围执行私有发布并重新下载核验。只做了本地检查时如实说明。无变更不重复归档，检查结果直接返回，不往项目写过程报告。
