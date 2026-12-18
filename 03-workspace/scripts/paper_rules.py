"""Private manuscript paths shared by initialization, the index auditor and maintenance."""
from pathlib import PurePosixPath
import re

ROUND = r"round-(?:0[1-9]|[1-9][0-9])"
STAGE = rf"(?:initial|{ROUND}|camera-ready)"
ROOT_FILES = ("main.tex", "main_zh.tex", "*.bib", "*.cls", "*.bst", "*.sty")
REVIEW_FILES = ("round.json", "reviews.md", "reviews_zh.md", "decision.md",
                "response.tex", "response_zh.tex", "response.md", "response_zh.md", "references.bib")
SUPPLEMENT_FILES = ("supplement.tex", "supplement_zh.tex", "references.bib")
FIGURES = ("*.eps", "*.pptx")
PAPER_SUPPORT_EXTS = {".bib", ".cls", ".bst", ".sty"}
PAPER_FIG_EXTS = {".eps", ".pptx"}
POSTER_EXTS = PAPER_SUPPORT_EXTS | PAPER_FIG_EXTS | {
    ".tex", ".md", ".svg", ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".ai", ".indd", ".idml", ".drawio", ".psd",
}
POSTER_LOCAL = ("exports", "working")
PAPER_DIRS = ("figures", "backups", "working", "review", "submissions", "poster",
              *("poster/" + name for name in POSTER_LOCAL))


def local_poster(rel):
    """Only print deliveries and build files in the two reserved local trees."""
    path = PurePosixPath(rel)
    if len(path.parts) < 3 or path.parts[0] != "poster" or path.parts[1] not in POSTER_LOCAL:
        return False
    return (path.parts[1] == "working"
            or path.suffix.lower() in {".pdf", ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".svg", ".eps"})


BEGIN = "<!-- paper-workflow:begin -->"
END = "<!-- paper-workflow:end -->"
LABELS = {"draft": "撰写中", "submitted": "已投稿", "revision": "返修中", "accepted": "已录用",
          "rejected": "已拒稿", "closed": "已结束"}


def index_block(papers, current):
    lines = [BEGIN, "| 投稿目录 | 状态 | 当前维护 | 来源 |", "| --- | --- | --- | --- |"]
    for key, entry in papers.items():
        venue = key.split("/")[-1]
        link = "./" + venue if key.startswith("papers/") else "../" + venue
        source = entry.get("source", "").split("/")[-1] or "—"
        lines.append(f"| [{venue}]({link}/) | {LABELS[entry['status']]} | "
                     f"{'是' if current == key else ''} | {source} |")
    return "\n".join([*lines, END])


def paper_ignore(paper=""):
    """Keep nested directories closed by default, including per-round attachments."""
    base = "/" + paper if paper else ""
    lines = [f"!{base}/"] if paper else []
    def group(folder, patterns=()):
        path = base + ("/" + folder if folder else "")
        if folder:
            lines.append(f"!{path}/")
        lines.append(f"{path}/*")
        lines.extend(f"!{path}/{pattern}" for pattern in patterns)

    group("", (".gitignore", *ROOT_FILES))
    group("figures", FIGURES)
    poster = f"{base}/poster"
    lines.extend([f"!{poster}/", f"{poster}/**", f"!{poster}/**/"])
    lines.extend(f"!{poster}/**/*{ext}" for ext in sorted(POSTER_EXTS))
    lines.extend(f"{poster}/{d}/" for d in POSTER_LOCAL)
    lines.append(f"{poster}/**/.*")
    group("supplement", SUPPLEMENT_FILES)
    group("supplement/figures", FIGURES)
    group("review")
    for pattern in ("round-0[1-9]", "round-[1-9][0-9]"):
        group("review/" + pattern, REVIEW_FILES)
        group("review/" + pattern + "/figures", FIGURES)
    group("submissions")
    for stage in ("initial", "round-0[1-9]", "round-[1-9][0-9]", "camera-ready"):
        group("submissions/" + stage, ("submission.md",))
    # Keep these exclusions local. A later transfer must not hide approved PDF figures elsewhere.
    lines.extend(f"{base}/**/{name}" for name in ("*.local.*", ".env*", "~$*"))
    return "\n".join(lines) + "\n"


def allowed_in_paper_repo(rel_posix, pdf_figures=()):
    """Source allowlist. Actual submitted files and local documents stay off the index."""
    p = PurePosixPath(rel_posix)
    if (not p.parts or p.is_absolute() or p.as_posix() != rel_posix or ".." in p.parts
            or re.search(r'[\\:*?"<>|\x00-\x1f]', rel_posix)
            or p.name.lower().startswith(("~$", ".env")) or ".local." in p.name.lower()):
        return False
    parent = p.parent.as_posix()
    if parent == ".":
        return p.name in {".gitignore", "main.tex", "main_zh.tex"} or p.suffix.lower() in PAPER_SUPPORT_EXTS
    if p.parts[0] == "poster":
        if p.parts[1].lower() in POSTER_LOCAL or any(part.startswith(".") for part in p.parts[1:]):
            return False
        return (p.suffix.lower() in POSTER_EXTS or
                (p.parent.name == "figures" and p.suffix.lower() == ".pdf" and rel_posix in pdf_figures
                 and not p.name.lower().endswith("-eps-converted-to.pdf")))
    if parent == "supplement":
        return p.name in SUPPLEMENT_FILES
    if re.fullmatch("review/" + ROUND, parent):
        return p.name in REVIEW_FILES
    if re.fullmatch("submissions/" + STAGE, parent):
        return p.name == "submission.md"
    if re.fullmatch(rf"(?:(?:supplement|review/{ROUND})/)?figures", parent):
        if p.suffix.lower() == ".pdf":
            return rel_posix in pdf_figures and not p.name.lower().endswith("-eps-converted-to.pdf")
        return p.suffix.lower() in PAPER_FIG_EXTS
    return False


def registered_target(root, repo, *, prefix=None, active=False):
    """Do not write a new edition into an inactive venue from a stale command."""
    cfg_path = root / "archive/workspace.json"
    if root == repo or not cfg_path.exists():
        return
    from init_workspace import s
    cfg = s.config(root)
    if "papers" not in cfg:
        return
    rel = repo.relative_to(root).as_posix()
    registry = s.paper_registry(cfg)
    s.require(rel in registry, f"Unregistered manuscript directory: {rel}")
    s.require(not active or cfg["paper"] == rel, f"Inactive manuscript: {rel}. Check the current submission")
    s.require(prefix is None or registry[rel]["pdf_prefix"] == prefix, f"Wrong PDF prefix for {rel}")
