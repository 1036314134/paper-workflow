"""Preview or seed a new private paper workspace. No Git or network operations."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import sys

ASSETS = Path(__file__).resolve().parents[1] / "assets/workspace"
if sys.flags.isolated:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(ASSETS / "scripts"))
from recovery import snapshots as s
from paper_rules import PAPER_DIRS, index_block, paper_ignore

TOOLS = ("scripts/archive.py", "scripts/restore.py", "scripts/recovery/github_release.py",
         "scripts/recovery/snapshots.py", "tests/test_archive.py")
RESERVED = {"work", "working", "archive", "experiments", "papers", "paper", "manuscript", "scripts", "tests",
            "docs", "readme.md", "agents.md"}


def configuration(repo, code, code_url, paper, prefix, repo_id=None):
    s.require(re.fullmatch(r"[A-Za-z0-9_-][A-Za-z0-9_.-]*/[A-Za-z0-9_-][A-Za-z0-9_.-]*",
                           s.relative(repo)), "Use owner/private-repository")
    s.require(re.fullmatch(r"https://github\.com/[A-Za-z0-9_-][A-Za-z0-9_.-]*/[A-Za-z0-9_-][A-Za-z0-9_.-]*\.git",
                           code_url), "Use a credential-free GitHub HTTPS URL ending in .git")
    upstream = s.relative(code_url.removeprefix("https://github.com/").removesuffix(".git"))
    s.require(s.key(upstream) != s.key(repo), "The two repositories must be different")
    s.require(s.key(s.identifier(code)) not in RESERVED, "Code directory collides with the workspace")
    if paper not in ("paper", "manuscript"):
        s.require(s.relative(paper).startswith("papers/"), "Use paper, manuscript or papers/<venue>")
        s.identifier(paper.split("/", 1)[1])
        s.require(s.key(paper) != "papers/readme.md", "Reserved submission index")
    cfg = dict(repository=repo, code=code, code_url=code_url, paper=paper, pdf_prefix=s.identifier(prefix),
               legacy=False, keep_runs=[], originals=[])
    if paper.startswith("papers/"):
        cfg["papers"] = {paper: dict(pdf_prefix=prefix, source="", status="draft")}
    if repo_id is not None:
        s.require(isinstance(repo_id, int) and repo_id > 0, "Use the private GitHub repository's numeric ID")
        cfg["repository_id"] = repo_id
    return cfg


def ignore(cfg):
    registry = s.paper_registry(cfg)
    s.require(all(s.key(p) != "papers/readme.md" for p in registry), "Reserved submission index")
    parent = "!/papers/\n/papers/*\n!/papers/README.md\n" if any(
        path.startswith("papers/") for path in registry) else ""
    rules = "".join(paper_ignore(path) for path in registry)
    return f"""# Private sources only. The code directory becomes a gitlink.
/*
!/.gitignore
!/.gitattributes
!/.gitmodules
!/AGENTS.md
!/README.md
!/{cfg["code"]}/
/{cfg["code"]}/*
!/docs/
/docs/*
!/docs/*.md
!/scripts/
/scripts/*
!/scripts/archive.py
!/scripts/restore.py
!/scripts/recovery/
/scripts/recovery/*
!/scripts/recovery/*.py
!/scripts/recovery/requirements.txt
!/scripts/papers/
/scripts/papers/*
!/scripts/papers/*.py
!/tests/
/tests/*
!/tests/test_*.py
!/archive/
/archive/*
!/archive/workspace.json
!/archive/README.zh-CN.md
!/archive/snapshots/
/archive/snapshots/*
!/archive/snapshots/*.json.gz
!/archive/paper/
/archive/paper/*
!/archive/paper/*.md
!/archive/paper/*.json
!/archive/paper/working/
/archive/paper/working/*
!/archive/paper/working/*.json
!/experiments/
/experiments/*
!/experiments/derived/
/experiments/derived/**
!/experiments/derived/**/
!/experiments/derived/**/*.csv
!/experiments/derived/**/*.json
!/experiments/derived/**/*.jsonl
{parent}{rules}/working/
*.local.*
.env*
~$*
*.pdf
*.docx
*.doc
*.docm
*.key
*.pem
__pycache__/
"""


def guidance(cfg):
    return f"""# {cfg["repository"]} 私有研究工作区

论文只引用独立的 [复现代码仓]({cfg["code_url"][:-4]})。主仓和归档附件保持私有。代码远端默认私有，投稿或录用阶段按明确授权调整可见性。代码子模块位于 `{cfg["code"]}/`，初始稿件位于 `{cfg["paper"]}/`。当前稿和历史投稿见 `archive/workspace.json` 及 `papers/README.md`。在私有仓中核实 .gitmodules 和索引模式 160000，再使用递归克隆。

## 日常维护

1. 在 `experiments/runs/<UTC-run-id>/` 建立独立运行目录。只把核实过的轻量表、配置和来源写入 `experiments/derived/`。更新匹配的绘图输入和脚本，校验关键数值。
2. 每篇稿件以 `main.tex` 为主文件，双语稿另含 `main_zh.tex`，图件放入 `figures/`。稿件提交摘要使用本地日期 `YYYYMMDDvN`。每次独立投稿占一个 `papers/<venue>/`。每个投稿目录根层保留最新的 `<prefix>_YYYYMMDD_vN.pdf` （双语版用同版号的 `_en.pdf` 与 `_zh.pdf`）和可选的 Word 稿，前缀取自该投稿配置。历史文档放在 `backups/`，以上文档不进 Git。编译临时文件归 `working/`。审稿往来归 `review/round-01/` 等轮次，实际投稿件归 `submissions/`。海报源文件可在 `poster/` 下自定义分组，输出与临时文件放在 `poster/exports/` 和 `poster/working/`。重要原件按需单独备份。
3. `python -I -B scripts/archive.py status --quick` 快速盘点，去掉 `--quick` 可核对历史运行内容。`--remote` 检查私有附件元数据。日常改稿和补实验无需发布 Release。运行 `python -I -B -m unittest discover -s tests` 检验归档工具。

## 里程碑备份

使用 Python 3.13。批量选择已完成运行、稿件 PDF 或待备份单文件。下列命令中的示例编号替换为实际值，参数可以重复。

```powershell
python -I -B scripts/archive.py prepare --tag milestone-v1 --run 20240101T000000Z_demo --dry-run --list-files
python -I -B scripts/archive.py prepare --tag milestone-v1 --run 20240101T000000Z_demo
python -I -B scripts/archive.py verify --stage --version milestone-v1
```

`--pdf-version 20241201v1` 选取当前投稿指定版号的 PDF，加 `--paper {cfg["paper"]}` 可指定投稿。`--file archive/inbox/source.docx` 选取一个原件。检查 `archive/snapshots/` 下的新清单和 `working/archive-build/` 中的归档内容。确认私有主仓的清单已获授权提交、推送并到达默认分支后，以 `python -I -B scripts/archive.py publish --tag milestone-v1` 预览。只有单独获准发布时才附加 `--apply`。中断后保留本地分卷并使用相同命令重试。保留整个父版本链。

## 从远端恢复

```powershell
git clone --recurse-submodules https://github.com/{cfg["repository"]}.git study
Set-Location study
python -m venv working/env
$py = "working/env/Scripts/python.exe"
& $py -m pip install -r scripts/recovery/requirements.txt
& $py -I -B scripts/restore.py --version milestone-v1
```

读私有附件需 Git HTTPS 凭据或进程级 GH_TOKEN。`--version` 按标签恢复至该版的全部归档文件和 PDF。可使用 `--target working/check` 隔离数据。`--mode pdf` 仅取备份 PDF，`--mode archive` 仅取归档数据。遇到同名不同内容会停止。常规 Git 克隆不会自行下载附件。

项目专用入口由真实论文和实验决定。`scripts/recovery/paper.py --output <空目录> [--redraw] [--version YYYYMMDDvN]` 应编译并核对版面、图件和引文。`scripts/recovery/evidence.py [--full]` 应复算论文指标并在完整恢复后核对原始运行。实现它们后分别用 `scripts/restore.py --mode paper`、`--mode research`、`--mode full` 验收。工具缺失时会中止。最小真实数据 benchmark 另由代码仓独立运行。

删除任何原件前，先在新目录真实克隆和恢复，逐文件验证，核对稿件编译、重绘、关键指标和独立 benchmark。`scripts/archive.py clean --dry-run --verify` 只列候选，不执行删除。手工核对未归档材料和当前保留运行。删除必须另获明确授权。
"""


def agents(cfg):
    return f"""# Workspace & Git Boundary

Write all Git commit messages in the inner {cfg["code"]}/ code repository in English, including subjects, bodies and merge messages, even while private. Keep the outer research and manuscript commit conventions separate. Rewriting existing history requires explicit authorization.

For paper project renames, first ask which names and paths to change, what to back up and which remote actions to take. Wait for the user's reply before starting. Default to the in-place rename policy in paper-workflow (03-workspace/references/project-rename.md). Preserve existing conversations and experiment originals.

Keep the outer research repository and all its Release assets private. Only {cfg["code"]}/ is a code submodule for independent reproduction. Pin a remotely obtainable commit. Never place private paths, credentials, manuscripts, personal notes or experimental logs in the code repository.

Track main.tex and, when present, main_zh.tex in each registered manuscript directory, bibliographies, required templates, formal EPS, editable sources, recovery tools and verified small evidence. Do not track compiled manuscripts, Word drafts, raw experiment arrays, environments or local configuration. Keep run IDs immutable, receipts truthful and daily work independent of private Release publication. Use working/ at the project, manuscript and poster levels for local files. Check for unique inputs before cleanup.

Keep the outer repository private. Start the code remote as private and obtain explicit authorization before making it public. Keep poster sources under poster/ at each venue, with local deliveries in poster/exports/ and builds in poster/working/. Use archive/workspace.json to select the active paper. Freeze previous venues. Use review/round-NN/ for author responses and submissions/<stage>/ for exact deliveries. Keep only the latest PDF or matched bilingual PDF pair and an optional current Word draft at each venue root. Put older local documents in backups/, never in working/. At the end of scoped edits use the paper-workflow skill's workspace.py maintain preview and apply only safe in-scope moves. Check the result with workspace.py audit. Do not publish or remove originals as part of housekeeping.

Use the local date (YYYYMMDDvN) for authorized manuscript commits and matching PDF names. Preserve existing versions. Check the user's Git instructions before editing. Honor explicit standing requests to commit and push verified task changes automatically, subject to current limits. Review the index and selected files, push the code repository before the outer repository and verify each upstream commit. New branches, visibility changes, release publication and deletion each require separate authorization. Never prune based on a local manifest alone.
"""


def plan(root, cfg):
    for folder in (*reversed(root.parents), root):
        s.ordinary(folder)
        if folder != root:
            s.require(not os.path.lexists(folder / ".git"), "Choose a root outside any parent checkout")
    if root.exists():
        s.require(root.is_dir(), "Workspace must be a directory")
        for child in root.iterdir():
            s.require(s.ordinary(child).is_dir() and child.name in {".git", cfg["code"]},
                      f"Existing content needs a migration review: {child.name}")
            if child.name == cfg["code"]:
                s.require(s.ordinary(child / ".git").is_dir(), "Expected an existing independent code checkout")
    papers = s.paper_registry(cfg)
    dirs = [path + "/" + sub for path in papers for sub in PAPER_DIRS]
    dirs += ["archive/paper/working", "archive/snapshots", "archive/inbox", "experiments/runs",
             "experiments/derived", "scripts/papers", "docs", "working"]
    files = {rel: (ASSETS / rel).read_bytes() for rel in TOOLS}
    sources = {"archive/workspace.json": json.dumps(cfg, indent=2) + "\n",
               "scripts/recovery/requirements.txt": "requests>=2.32,<3\n",
               ".gitignore": ignore(cfg),
               ".gitattributes": "* -text\n*.gz binary\n*.pptx binary\n",
               "README.md": guidance(cfg), "AGENTS.md": agents(cfg)}
    if any(path.startswith("papers/") for path in papers):
        sources["papers/README.md"] = "# 投稿索引\n\n" + index_block(papers, cfg["paper"]) + "\n"
    files.update({k: v.encode("utf-8") for k, v in sources.items()})
    for path in [*dirs, *files]:
        s.require(not s.local(root, path).exists(), f"Path exists: {path}")
    return dirs, files


def seed(root, cfg, apply=False):
    root = Path(os.path.abspath(root))
    dirs, files = plan(root, cfg)
    if apply:
        root.mkdir(parents=True, exist_ok=True)
        for folder in dirs:
            s.local(root, folder).mkdir(parents=True, exist_ok=True)
        for rel, data in files.items():
            dest = s.local(root, rel)
            dest.parent.mkdir(parents=True, exist_ok=True)
            with dest.open("xb") as out:
                out.write(data)
            s.require(s.sha(dest) == s.digest(data), f"Write verification failed: {rel}")
        s.require(s.config(root) == cfg and not s.snapshots(root, cfg), "Unexpected initial archive")
    return dict(workspace=str(root), action="created" if apply else "preview",
                directories=dirs, files=sorted(files), git_operations=False,
                code_remote=cfg["code_url"], private_repository=cfg["repository"])


def main():
    p = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    p.add_argument("--workspace", type=Path, required=True)
    p.add_argument("--repository", required=True, help="owner/private-repository")
    p.add_argument("--repository-id", type=int, help="GitHub numeric ID if known")
    p.add_argument("--code-repo", required=True, help="Direct subdirectory for the code submodule")
    p.add_argument("--code-url", required=True, help="Code remote HTTPS URL ending in .git")
    p.add_argument("--paper-repo", required=True, help="papers/<venue>, paper or manuscript")
    p.add_argument("--prefix", required=True, help="Manuscript PDF filename prefix")
    p.add_argument("--apply", action="store_true", help="Create the local files after preview")
    args = p.parse_args()
    try:
        cfg = configuration(args.repository, args.code_repo, args.code_url, args.paper_repo, args.prefix,
                            args.repository_id)
        print(json.dumps(seed(args.workspace, cfg, args.apply), indent=2, ensure_ascii=False))
    except (OSError, ValueError) as exc:
        p.error(str(exc))


if __name__ == "__main__":
    main()
