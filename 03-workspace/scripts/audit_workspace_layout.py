#!/usr/bin/env python3
"""Inventory or verify a two-level paper workspace. All output goes to stdout."""
import argparse
import ast
from contextlib import contextmanager, nullcontext
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import tokenize
import tomllib

sys.dont_write_bytecode = True

from paper_rules import allowed_in_paper_repo

OUTER_CODE = ("src", "configs", "scripts", "tests", "examples", "pyproject.toml")
RESEARCH = ("papers", "experiments", "experiments/runs", "experiments/derived",
            "docs", "working", "work", "scripts/papers")
SCAN_DIRS = ("scripts", "tools", "analysis", "docs", "working", "work")
LOCAL_DIRS = {".git", ".venv", "venv", "__pycache__", ".pytest_cache", ".mypy_cache",
              ".ruff_cache", ".cache", ".devin", ".codex", ".claude"}
PRIVATE_DIRS = {"papers", "experiments", "tests", "docs", "outputs"}
MANUSCRIPTS = {".tex", ".pdf", ".docx", ".doc", ".docm", ".pptx", ".eps"}


class AuditError(RuntimeError):
    """A check could not gather its evidence."""


def linked(path):
    info = path.lstat()
    return (stat.S_ISLNK(info.st_mode) or
            bool(getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)))


def entries(path):
    return sorted(path.iterdir(), key=lambda item: item.name)


def walk_error(error):
    raise error


def git(path, *args, options=(), input_bytes=None, git_dir=None):
    # A caller's alternate index, worktree, trace log, or config override must not
    # redirect this audit. Changes to Git configuration apply to this process only.
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
    env.update(LC_ALL="C", GIT_OPTIONAL_LOCKS="0", GIT_TERMINAL_PROMPT="0",
               GIT_ALLOW_PROTOCOL="", GIT_NO_LAZY_FETCH="1", GIT_TRACE2="0",
               GIT_TRACE2_EVENT="0", GIT_TRACE2_PERF="0")
    config = ("safe.directory=" + path.as_posix(), "core.fsmonitor=false",
              "core.untrackedCache=false", "core.hooksPath=" + os.devnull,
              "core.quotePath=false", "maintenance.auto=false", *options)
    command = ["git", "--no-pager", "-C", str(path)]
    if git_dir is not None:
        command.extend(("--git-dir", str(git_dir), "--work-tree", str(path)))
    for item in config:
        command.extend(("-c", item))
    return subprocess.run([*command, *args], env=env, input=input_bytes or b"",
                          capture_output=True, check=False)


def decode(data):
    return data.decode("utf-8", errors="surrogateescape")


def stdout(result, accepted=(0,)):
    if result.returncode not in accepted:
        raise AuditError(decode(result.stderr).strip() or
                         f"Git command returned {result.returncode}")
    return decode(result.stdout)


def markers(root):
    # Do not descend through a junction to a separate workspace.
    return [child for child in entries(root)
            if child.name != ".git" and child.is_dir() and not linked(child)
            and os.path.lexists(child / ".git")]


def remote_lines(repo):
    lines = stdout(git(repo, "remote", "-v")).splitlines()
    # Shareable inventory: preserve the host, path, and direction, omit URL secrets.
    lines = [re.sub(r"(?i)([a-z][\w+.-]*://)[^\s/]+@", r"\1", line) for line in lines]
    return [re.sub(r"[?#]\S*(?=\s+\((?:fetch|push)\)$)", "", line) for line in lines]


def inventory(repo, root):
    # Status may run clean/process drivers (e.g. LFS writes its object cache).
    # Compute status against raw worktree bytes without invoking those programs.
    no_shared_index(repo)
    names = stdout(git(repo, "config", "--name-only", "--get-regexp",
                       r"^filter\..*\.(clean|process|required)$"), (0, 1)).splitlines()
    drivers = sorted({name.rsplit(".", 1)[0] for name in names})
    options = [f"{driver}.{setting}" for driver in drivers
               for setting in ("clean=", "process=", "required=false")]
    status = stdout(git(repo, "status", "--short", "--branch", "--untracked-files=normal",
                        "--ignore-submodules=all", options=options))
    return {"path": repo.relative_to(root).as_posix(), "marker":
            "directory" if (repo / ".git").is_dir() else "gitfile",
            "toplevel": stdout(git(repo, "rev-parse", "--show-toplevel")).strip(),
            "branches": stdout(git(repo, "branch", "--list", "--format=%(refname:short)")).splitlines(),
            "remotes": remote_lines(repo), "status": status.splitlines(),
            "disabled_filters": drivers}


def source_modules(root):
    base = root / "src"
    names = {"src", "configs"}
    if base.is_dir() and not linked(base):
        for item in entries(base):
            if item.is_dir() or item.suffix == ".py":
                names.add(item.stem if item.is_file() else item.name)
    return names


def dependencies(script, root, modules):
    with tokenize.open(script) as handle:
        tree = ast.parse(handle.read(), filename=str(script))
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            names = [node.module]
        else:
            names = []
        for name in names:
            if name.split(".")[0] in modules:
                found.add((node.lineno, "import", name))
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            value = node.value.strip()
            if re.search(r"(?:^|[/\\])(?:src|configs|resources|shared)(?:$|[/\\])", value, re.I):
                found.add((node.lineno, "path literal", value[:180]))
    return [{"file": script.relative_to(root).as_posix(), "line": line, "kind": kind,
             "reference": value} for line, kind, value in sorted(found)]


def outer_python_sources(base):
    # DirEntry reuses Windows enumeration metadata. Historical runs can contain
    # many thousands of directories that have no Python sources at all.
    stack = [base]
    while stack:
        folder = stack.pop()
        with os.scandir(folder) as stream:
            children = list(stream)
        if any(item.name == ".git" for item in children):
            continue
        for item in children:
            if item.name in LOCAL_DIRS or item.is_symlink():
                continue
            is_dir = item.is_dir(follow_symlinks=False)
            if not is_dir and not item.name.endswith(".py"):
                continue
            info = item.stat(follow_symlinks=False)
            if getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0):
                continue
            if is_dir:
                stack.append(Path(item.path))
            elif stat.S_ISREG(info.st_mode):
                yield Path(item.path)


def scan_scripts(root, candidates, extra_dirs, report):
    modules = source_modules(root)
    files = {p for p in entries(root) if p.suffix == ".py" and p.is_file() and not linked(p)}
    defaults = [root / name for name in SCAN_DIRS if (root / name).is_dir()]
    selected = set(defaults)
    for value in extra_dirs:
        rel = Path(value)
        path = root / rel
        if (rel.is_absolute() or rel.drive or ".." in rel.parts or not rel.parts or
                not path.is_dir() or path.resolve() != path or
                any(path == r or r in path.parents for r in candidates)):
            raise AuditError(f"--scan-dir requires a local outer directory: {value}")
        selected.add(path)
    scanned = []
    skipped = []
    for base in sorted(selected):
        if linked(base) or base in candidates:
            skipped.append(base.relative_to(root).as_posix())
            continue
        scanned.append(base.relative_to(root).as_posix())
        files.update(outer_python_sources(base))
    findings = []
    for script in sorted(files):
        try:
            findings.extend(dependencies(script, root, modules))
        except (OSError, SyntaxError, UnicodeError, ValueError) as exc:
            report["errors"].append(f"{script.relative_to(root)}: {exc}")
    report.update(scan_dirs=scanned, skipped_roots=skipped, python_files=len(files),
                  module_names=sorted(modules), references=findings)


MANUSCRIPT_PDF = re.compile(
    r"(?P<prefix>.+)_(?P<date>[0-9]{8})(?:_v(?P<number>[1-9][0-9]*))?(?:_(?P<lang>en|zh))?\.pdf")


def valid_pdf_edition(names):
    """Accept one unlabelled PDF or a pair with identical prefix, date and version."""
    if len(names) not in (1, 2):
        return False
    fields = [MANUSCRIPT_PDF.fullmatch(name) for name in names]
    if not all(fields):
        return False
    if len(names) == 1:
        return fields[0]["lang"] is None
    return (names[0][:-6] == names[1][:-6] and
            {m["lang"] for m in fields} == {"en", "zh"})


def manuscript_issues(repo, paths, ignored):
    expected = ["main.tex"]
    if "main_zh.tex" in paths or os.path.lexists(repo / "main_zh.tex"):
        expected.append("main_zh.tex")
    issues = []
    for name in expected:
        path = repo / name
        if name not in paths:
            issues.append(f"missing tracked manuscript: {name}")
        elif not path.is_file() or linked(path) or not path.stat().st_size or ignored(name):
            issues.append(f"missing, empty, linked or ignored: {name}")
    return issues


def referenced_pdf_figures(tex_sources):
    """Conservative exception for a PDF-only template. Require literal figure paths."""
    figures = set()
    for source in tex_sources:
        source = re.sub(r"(?<!\\)%[^\n]*", "", source)
        figures.update(re.findall(
            r"\\includegraphics\*?\s*(?:\[[^\]]*\]\s*)?\{\s*(?:\./)?"
            r"(figures/[^/{}\\\r\n]+\.pdf)\s*\}", source))
    return figures


def paper_pdf_references(repo, names):
    references = set()
    for name in names:
        if name.startswith("poster/working/") or not name.lower().endswith(".tex"):
            continue
        path = repo / name
        if path.resolve() != path or not path.is_file() or linked(path):
            raise AuditError(f"Unsafe manuscript source: {name}")
        local_refs = referenced_pdf_figures([path.read_text(encoding="utf-8-sig")])
        references.update((PurePosixPath(name).parent / ref).as_posix() for ref in local_refs)
    return references


def is_paper_dir(path, root):
    rel = path.relative_to(root)
    parts = [part.casefold() for part in rel.parts]
    has_code = any(os.path.lexists(path / m)
                   for m in ("pyproject.toml", "setup.py", "src", "server.py", "core", "package.json"))
    if has_code:
        return False
    if parts == ["paper"] or (len(parts) == 2 and parts[0] == "papers"):
        return True
    if len(parts) != 1:
        return False
    return any(item.suffix.lower() == ".tex" and item.is_file() for item in entries(path))


def discover_repos(root, code_repo_name=None, paper_repo_args=(), private=False):
    explicit_papers = set()
    for raw in paper_repo_args:
        rel = Path(raw)
        target = root / rel
        if rel.is_absolute() or rel.drive or ".." in rel.parts or not rel.parts:
            raise AuditError(f"--paper-repo requires a workspace-relative path: {raw}")
        if not target.is_dir() or linked(target) or target.resolve() != target:
            raise AuditError(f"--paper-repo must be an existing local directory: {raw}")
        explicit_papers.add(target)

    if private:
        # Only the tracked private tree and direct children define the boundary.
        # Never descend into ignored, potentially enormous run or recovery folders.
        paths = stdout(git(root, "ls-files", "-z")).split("\0")
        parents = {folder for path in paths if path for folder in PurePosixPath(path).parents
                   if folder.parts}
        all_git_dirs = set(markers(root))
        for folder in {root / path for path in parents} | explicit_papers:
            if folder.resolve() != folder:
                raise AuditError("linked parent in private index")
            if os.path.lexists(folder / ".git"):
                all_git_dirs.add(folder)
    else:
        all_git_dirs = []
        for base, dirs, files in os.walk(root, onerror=walk_error, followlinks=False):
            base = Path(base)
            if base != root and (".git" in dirs or ".git" in files):
                all_git_dirs.append(base)
                dirs.clear()
            else:
                dirs[:] = [d for d in dirs if d != ".git" and d not in LOCAL_DIRS and not linked(base / d)]

    code_candidates = []
    paper_repos = []
    rogue_markers = []
    for repo in sorted(all_git_dirs):
        rel = repo.relative_to(root)
        if code_repo_name and rel.parts == (code_repo_name,):
            code_candidates.append(repo)
        elif repo in explicit_papers or is_paper_dir(repo, root):
            paper_repos.append(repo)
        elif len(rel.parts) == 1:
            code_candidates.append(repo)
        else:
            rogue_markers.append((repo / ".git").relative_to(root).as_posix())
    return code_candidates, paper_repos, explicit_papers, rogue_markers


def inspect(root, all_repos, extra_dirs, report, skip_outer_sources=False):
    report.update(outer_code=[p for p in OUTER_CODE if os.path.lexists(root / p)],
                  research_assets=[p for p in RESEARCH if os.path.lexists(root / p)],
                  repositories=[])
    repos = ([root] if os.path.lexists(root / ".git") else []) + all_repos
    for repo in repos:
        try:
            report["repositories"].append(inventory(repo, root))
        except (OSError, AuditError) as exc:
            rel = repo.relative_to(root).as_posix()
            report["repositories"].append({"path": rel, "error": str(exc)})
            report["errors"].append(f"{rel}: {exc}")
    if skip_outer_sources:
        report["outer_source_scan"] = "skipped_by_request"
    else:
        scan_scripts(root, all_repos, extra_dirs, report)


def index_dir(repo):
    git_dir = Path(stdout(git(repo, "rev-parse", "--absolute-git-dir")).strip())
    return git_dir


def no_shared_index(repo):
    git_dir = index_dir(repo)
    # Git freshens sharedindex.* even on ls-files with optional locks disabled.
    if any(p.name.startswith("sharedindex.") for p in git_dir.iterdir()):
        raise AuditError("split index detected; index inspection would update sharedindex timestamps")


@contextmanager
def public_index(repo):
    """Read ls-files without letting Git freshen the user's split-index files."""
    if Path(stdout(git(repo, "rev-parse", "--show-toplevel")).strip()).resolve() != repo:
        raise AuditError("expected the root of the selected code repository")
    original = index_dir(repo)
    shared = list(original.glob("sharedindex.*"))
    with (tempfile.TemporaryDirectory(prefix="paper-index-") if shared else nullcontext()) as tmp:
        shadow = None
        if shared:
            shadow = Path(tmp)
            (shadow / "refs").mkdir()
            (shadow / "objects").mkdir()
            (shadow / "HEAD").write_text("ref: refs/heads/unborn\n", encoding="ascii")
            if stdout(git(repo, "rev-parse", "--show-object-format")).strip() == "sha256":
                (shadow / "config").write_text("[core]\nrepositoryformatversion=1\n"
                                               "[extensions]\nobjectformat=sha256\n", encoding="ascii")
            for source in [original / "index", *shared]:
                if linked(source) or not source.is_file():
                    raise AuditError(f"invalid index file: {source.name}")
                shutil.copyfile(source, shadow / source.name)
        records = stdout(git(repo, "ls-files", "--stage", "-z", git_dir=shadow))
        tracked = {}
        for record in filter(None, records.split("\0")):
            meta, name = record.split("\t", 1)
            mode, _, stage = meta.split()
            if stage != "0":
                raise AuditError(f"unresolved Git index entry: {name}")
            tracked[name] = mode

        def ignored(name):
            result = git(repo, "check-ignore", "--no-index", "-v", "-z", "--stdin",
                         git_dir=shadow, input_bytes=name.encode("utf-8") + b"\0")
            fields = stdout(result, (0, 1)).split("\0")
            return (result.returncode == 0 and len(fields) >= 4
                    and tracked.get(fields[0]) in {"100644", "100755"}
                    and PurePosixPath(fields[0]).name == ".gitignore"
                    and not fields[2].startswith("!"))
        yield tracked, ignored


def independent(repo):
    marker = repo / ".git"
    if not marker.is_dir() or linked(marker):
        return False
    # A shared clone can own its .git yet still borrow the old outer object store.
    for name in ("alternates", "http-alternates"):
        alternate = marker / "objects" / "info" / name
        if os.path.lexists(alternate) and (linked(alternate) or alternate.read_bytes().strip()):
            return False
    top = stdout(git(repo, "rev-parse", "--show-toplevel")).strip()
    git_dir = stdout(git(repo, "rev-parse", "--absolute-git-dir")).strip()
    common = stdout(git(repo, "rev-parse", "--git-common-dir")).strip()
    return (Path(top).resolve() == repo and Path(git_dir).resolve() == marker and
            (repo / common).resolve() == marker)


def checked_module(raw, name):
    """Only accept the two fields of one pinned, credential-free GitHub module."""
    records = [row.partition("\n") for row in raw.split("\0") if row]
    path_key, url_key = (f"submodule.{name}.{key}" for key in ("path", "url"))
    fields = {key: value for key, sep, value in records if sep}
    if len(records) != 2 or set(fields) != {path_key, url_key} or fields[path_key] != name:
        raise AuditError("expected one module with matching name/path and only path and url")
    url = fields[url_key]
    if not re.fullmatch(r"https://github\.com/[A-Za-z0-9][\w-]*/[A-Za-z0-9_][\w.-]*",
                        url, re.ASCII):
        raise AuditError("expected a plain HTTPS GitHub submodule URL without credentials")
    return url


def module_metadata(root, repo):
    """Accept a stand-alone .git directory or a gitfile bound to this parent only."""
    marker = repo / ".git"
    if repo.resolve() != repo or not repo.is_dir() or linked(repo) or not marker.exists() or linked(marker):
        raise AuditError("expected an initialized local code submodule")
    if marker.is_dir():
        if not independent(repo):
            raise AuditError("code directory borrows Git metadata")
        return marker
    if not marker.is_file() or marker.stat().st_size > 4096:
        raise AuditError("invalid code gitfile")
    ref = marker.read_text(encoding="utf-8").rstrip("\r\n")
    expected = root / ".git" / "modules" / repo.name
    if (not ref.startswith("gitdir: ") or "\n" in ref or not expected.is_dir()
            or expected.resolve() != expected or linked(expected.parent) or linked(expected)
            or (repo / ref[8:]).resolve() != expected):
        raise AuditError("gitfile must point to this parent's submodule directory")
    for name in ("alternates", "http-alternates"):
        if os.path.lexists(expected / "objects" / "info" / name):
            raise AuditError("borrowed submodule objects are not allowed")
    return expected


def private_code_repo(root):
    """Verify the private root and the exact public gitlink, with no network access."""
    if not independent(root):
        raise AuditError("expected an independent private workspace root")
    no_shared_index(root)
    records = stdout(git(root, "ls-files", "--stage", "-z"))
    links = {}
    has_modules = False
    for record in filter(None, records.split("\0")):
        metadata, path = record.split("\t", 1)
        mode, oid, stage = metadata.split()
        if stage != "0":
            raise AuditError("unmerged private index")
        if mode == "160000":
            links[path] = oid
        if path == ".gitmodules" and mode == "100644":
            has_modules = True
    if not has_modules or len(links) != 1:
        raise AuditError("track .gitmodules and exactly one public code gitlink")
    name, oid = next(iter(links.items()))
    if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]*", name):
        raise AuditError("expected a direct child as the code submodule")
    config = root / ".gitmodules"
    blob = git(root, "show", ":.gitmodules")
    if (blob.returncode or not config.is_file() or linked(config) or config.stat().st_size > 16384
            or blob.stdout.replace(b"\r\n", b"\n") != config.read_bytes().replace(b"\r\n", b"\n")):
        raise AuditError("missing or changed .gitmodules relative to the index")
    result = git(root, "config", "--no-includes", "--blob", ":.gitmodules", "-z", "--list")
    if result.returncode:
        raise AuditError("invalid indexed .gitmodules")
    url = checked_module(decode(result.stdout), name)
    repo = root / name
    metadata = module_metadata(root, repo)
    if (Path(stdout(git(repo, "rev-parse", "--show-toplevel")).strip()).resolve() != repo
            or index_dir(repo).resolve() != metadata
            or (repo / stdout(git(repo, "rev-parse", "--git-common-dir")).strip()).resolve() != metadata):
        raise AuditError("unexpected code repository root or metadata")
    if stdout(git(repo, "rev-parse", "--verify", "HEAD^{commit}")).strip() != oid:
        raise AuditError("code HEAD does not match the indexed private gitlink")
    origin = git(repo, "config", "--local", "--no-includes", "--get-all", "remote.origin.url")
    if origin.returncode or decode(origin.stdout).splitlines() != [url]:
        raise AuditError("code origin does not match the indexed GitHub URL")
    return repo


def forbidden(rel, directory):
    parts = [part.casefold() for part in PurePosixPath(rel).parts]
    dirs = parts if directory else parts[:-1]
    name = parts[-1]
    # A public Python package may implement the manuscript runners in a
    # subpackage named experiments. Keep the outer research asset rule at root.
    return (bool(dirs) and dirs[0] in PRIVATE_DIRS or
            any(part in LOCAL_DIRS or part == "tests" for part in dirs) or
            name in {"agents.md", "claude.md", ".git"} or
            PurePosixPath(name).suffix in MANUSCRIPTS)


def disk_violations(repo):
    problems = []
    for base, dirs, files in os.walk(repo, onerror=walk_error, followlinks=False):
        base = Path(base)
        # Skip only the legitimate Git metadata at this repository's root.
        if base == repo:
            # The root marker was checked before traversal. Submodules use gitfiles.
            (dirs if ".git" in dirs else files).remove(".git")
        keep = []
        directories = set(dirs)
        for name in sorted(dirs + files):
            path = base / name
            rel = path.relative_to(repo).as_posix()
            directory = name in directories
            if forbidden(rel, directory):
                problems.append(rel + ("/" if directory else ""))
            elif linked(path):
                target = path.resolve()
                metadata = repo / ".git"
                if (not target.exists() or repo not in target.parents or
                        target == metadata or metadata in target.parents):
                    problems.append(f"{rel} (external, missing, or metadata link)")
            elif directory:
                keep.append(name)
        dirs[:] = keep
    return problems


@contextmanager
def paper_index(root, paper, private):
    if not private:
        with public_index(paper) as index:
            yield index
        return
    prefix = paper.relative_to(root).as_posix() + "/"
    with public_index(root) as (index, ignored):
        paths = {p[len(prefix):]: mode for p, mode in index.items() if p.startswith(prefix)}
        yield paths, lambda name: ignored(prefix + name)


def verify_paper_repo(paper_repo, root, check, private=False):
    rel = paper_repo.relative_to(root).as_posix()
    has_git = os.path.lexists(paper_repo / ".git")
    if private:
        local = (not has_git and paper_repo.resolve() == paper_repo and
                 Path(stdout(git(paper_repo, "rev-parse", "--show-toplevel")).strip()).resolve() == root)
        check(f"Paper directory '{rel}' belongs to the private root", local, [rel])
        if not local:
            return
    else:
        local = has_git and independent(paper_repo)
        check(f"Paper repository '{rel}' has independent .git", local, [rel])
        if not local:
            return
        has_ignore = (paper_repo / ".gitignore").is_file() and not linked(paper_repo / ".gitignore")
        check(f"Paper repository '{rel}' .gitignore present", has_ignore, [f"{rel}/.gitignore"])
    with paper_index(root, paper_repo, private) as (tracked, ignored):
        files = entries(paper_repo)
        issues = manuscript_issues(paper_repo, tracked, ignored)
        check(f"Paper repository '{rel}' tracks the manuscript source", not issues, issues)
        if private:
            invalid = [p for p in tracked if not (paper_repo / p).is_file()
                       or (paper_repo / p).resolve() != paper_repo / p or linked(paper_repo / p)
                       or not (paper_repo / p).stat().st_size]
            check(f"Paper directory '{rel}' has regular, nonempty sources", not invalid, invalid)
        pdf_figures = paper_pdf_references(paper_repo, tracked)
        bad_tracked = [p for p, mode in tracked.items()
                       if mode not in {"100644", "100755"}
                       or not allowed_in_paper_repo(p, pdf_figures)]
        check(f"Paper repository '{rel}' index tracks only whitelisted manuscript and poster sources",
              not bad_tracked, bad_tracked)
        missing_pdf = sorted(p for p in pdf_figures if p not in tracked or ignored(p))
        check(f"Paper repository '{rel}' allows and tracks directly referenced PDF figures",
              not missing_pdf, missing_pdf)
        probe_paths = ("__probe_20261212_v1.pdf", "main.md", "__probe.md",
                       "working/manuscript_backups/old.pdf", "backups/old.pdf", "backups/old.docx",
                       "working/__probe_notes.md",
                       "figures/__unlisted_probe.pdf",
                       "figures/fig1-eps-converted-to.pdf")
        # Fresh checkouts have no local builds. Check actual names when present.
        builds = {}
        for path in files:
            match = MANUSCRIPT_PDF.fullmatch(path.name)
            if match:
                builds.setdefault(match["prefix"], []).append(path.name)
        for prefix, names in builds.items():
            if prefix.casefold() in {"supplement", "supplementary", "appendix"}:
                continue
            valid = valid_pdf_edition(names) and all(
                (paper_repo / p).is_file() and not linked(paper_repo / p) and (paper_repo / p).stat().st_size
                for p in names)
            check(f"Paper repository '{rel}' has one current PDF edition for {prefix}", valid, names)
        if private and (root / "archive/workspace.json").is_file():
            missing_sources = []
            for folder in ("review", "submissions", "supplement", "figures", "poster"):
                base = paper_repo / folder
                if os.path.lexists(base) and linked(base):
                    raise AuditError(f"Linked manuscript subtree: {base}")
                if base.is_dir():
                    for directory, dirs, leaves in os.walk(base, onerror=walk_error):
                        if any(linked(Path(directory) / child) for child in dirs):
                            raise AuditError(f"Linked manuscript content: {directory}")
                        for leaf in leaves:
                            path = (Path(directory) / leaf).relative_to(paper_repo).as_posix()
                            if allowed_in_paper_repo(path, pdf_figures) and (path not in tracked or ignored(path)):
                                missing_sources.append(path)
            for file in files:
                if file.is_file() and allowed_in_paper_repo(file.name) and file.name not in tracked:
                    missing_sources.append(file.name)
            check(f"Paper directory '{rel}' indexes all approved manuscript sources",
                  not missing_sources, missing_sources)
        probes = set(probe_paths).union(*builds.values())
        if private:
            probes.update({"working/__unlisted_probe.json", "build/__probe.pdf", "__probe.docx"})
            probes.update(p.name for p in files if p.suffix.lower() in {".pdf", ".doc", ".docx", ".docm"})
        docs = [p.name for p in files if p.suffix.lower() in {".doc", ".docx", ".docm"}
                and not p.name.startswith("~$")]
        check(f"Paper directory '{rel}' has at most one current Word manuscript", len(docs) <= 1, docs)
        probes.update(p.name for p in files if p.suffix.lower() == ".md")
        unignored = [p for p in sorted(probes) if not ignored(p)]
        check(f"Paper repository '{rel}' .gitignore excludes Markdown drafts, manuscript and unlisted PDFs, working/, and EPS caches",
              not unignored, unignored)


def verify_private_root(root, code, papers, check):
    with public_index(root) as (tracked, ignored):
        required = {".gitignore", "README.md", "AGENTS.md"}
        if (root / "archive/workspace.json").is_file() and (root / "papers/README.md").is_file():
            required.update({"archive/workspace.json", "papers/README.md"})
        missing = [name for name in sorted(required) if tracked.get(name) not in {"100644", "100755"}
                   or not (root / name).is_file() or linked(root / name)]
        check("Private workspace tracks its ignore rules and instructions", not missing, missing)
        hidden = stdout(git(root, "ls-files", "-ci", "-z", "--exclude-per-directory=.gitignore"))
        conflicts = list(filter(None, hidden.split("\0")))
        check("Tracked private files do not contradict project ignore rules", not conflicts, conflicts)
        blocked = []
        for name, mode in tracked.items():
            if name == code.name:
                continue
            rel = PurePosixPath(name.casefold())
            if (mode not in {"100644", "100755"} or ".local." in rel.name
                    or rel.name.startswith((".env", "~$"))
                    or rel.name in {"id_rsa", "id_ed25519", ".netrc", ".git-credentials", "credentials.json"}
                    or rel.suffix in {".pem", ".key", ".pfx", ".p12"}
                    or rel.parts[0] in {"working", "work"}
                    or rel.parts[:2] == ("experiments", "runs")
                    or any(part in LOCAL_DIRS for part in rel.parts)
                    or (rel.suffix in MANUSCRIPTS and not any(paper in (root / name).parents
                                                              for paper in papers))):
                blocked.append(name)
        check("No sensitive filename, raw runs, extra gitlink, link or misplaced manuscript",
              not blocked, blocked)
        unignored = [p for p in (".env", "storage.local.json", "experiments/runs/__probe/run.json",
                                 "working/__probe.tmp") if not ignored(p)]
        check("Private project ignores local configuration and raw work", not unignored, unignored)


def verify(root, code_candidates, paper_repos, explicit_papers, rogue_markers, repo_name, report,
           private_repo=None):
    checks = report["checks"] = []

    def check(name, passed, details=()):
        checks.append({"name": name, "passed": bool(passed), "details": list(details)})

    if private_repo:
        check("Private Git root pins the initialized code submodule", True, [private_repo.name])
        check("No nested standalone manuscript repository", not paper_repos,
              [p.relative_to(root).as_posix() for p in paper_repos])
        check("No obsolete work/ directory at the project root", not os.path.lexists(root / "work"))
        verify_private_root(root, private_repo, explicit_papers, check)
    else:
        outer_git = [p for p in (".git", ".gitignore") if os.path.lexists(root / p)]
        check("Outer Git metadata absent", not outer_git, outer_git)
        result = git(root, "rev-parse", "--is-inside-work-tree")
        diagnostic = decode(result.stderr).strip()
        # An ownership error, a corrupt repository, or running inside a bare repo
        # cannot establish that the outer workspace is outside all repositories.
        outside = result.returncode == 128 and "not a git repository" in diagnostic.lower()
        check("Outer root outside any Git repository", outside, [diagnostic or decode(result.stdout).strip()])
    missing = [p for p in ("README.md", "AGENTS.md")
               if not (root / p).is_file() or linked(root / p)]
    check("Outer README.md and AGENTS.md present", not missing, missing)
    check("No legacy outer src/ tree", not os.path.lexists(root / "src"))
    names = [p.name for p in code_candidates]
    check("Exactly one code submodule" if private_repo else "Exactly one independent code Git repository",
          len(names) == 1, names)
    check("No unexpected Git repositories outside code and paper directories",
          not rogue_markers, rogue_markers)

    paper_targets = sorted(set(paper_repos) | set(explicit_papers))
    check("At least one paper directory" if private_repo else
          "At least one paper Git repository (use --paper-repo for a custom location)",
          bool(paper_targets), [p.relative_to(root).as_posix() for p in paper_targets])
    if paper_targets:
        report["paper_repos"] = [p.relative_to(root).as_posix() for p in paper_targets]
        for paper_repo in paper_targets:
            verify_paper_repo(paper_repo, root, check, private=bool(private_repo))

    if repo_name:
        if (repo_name in (".", "..") or Path(repo_name).drive or
                "/" in repo_name or "\\" in repo_name):
            raise AuditError("--code-repo must be the name of one immediate child")
        check("Selected code repository has .git", repo_name in names, [repo_name])
        if repo_name not in names:
            return
        repo = root / repo_name
    elif len(code_candidates) == 1:
        repo = code_candidates[0]
    else:
        return
    report["code_repo"] = repo.name
    local = (repo == private_repo) if private_repo else independent(repo)
    check("Selected code repository matches the private gitlink" if private_repo else
          "Independent Git root and self-contained .git directory", local, [repo.name])
    if not local:
        return
    report["remotes"] = remote_lines(repo)
    missing = [p for p in ("README.md", ".gitignore")
               if not (repo / p).is_file() or linked(repo / p)]
    check("Inner README.md and .gitignore present", not missing, missing)
    problems = disk_violations(repo)
    check("Working tree free of prohibited paths (including ignored files)", not problems, problems)
    with public_index(repo) as (tracked, _):
        problems = [p for p, mode in tracked.items() if mode == "160000" or forbidden(p, False)]
        check("Index free of prohibited paths", not problems, problems)


def release_probe(root, candidates, repo_name, report):
    from release_readiness import audit_release, local_file

    selected = [p for p in candidates if repo_name is None or p.name == repo_name]
    if len(selected) != 1:
        raise AuditError("release audit requires one identifiable inner repository; use --code-repo to select it")
    repo = selected[0]
    archived_zh = None
    if report.get("layout") == "private":
        rel = "archive/README.zh-CN.md"
        with public_index(root) as (private_files, private_ignored):
            if rel in private_files:
                archived_zh = local_file(root, rel)
                if (private_files[rel] not in {"100644", "100755"} or not archived_zh
                        or private_ignored(rel)):
                    raise AuditError("Expected a tracked, regular private archive/README.zh-CN.md")
                indexed = stdout(git(root, "show", ":" + rel))
                if indexed.replace("\r\n", "\n") != archived_zh.read_text(encoding="utf-8"):
                    raise AuditError("archive/README.zh-CN.md differs from the private index")
    with public_index(repo) as (tracked, ignored):
        result = audit_release(repo, tracked, ignored, archived_zh=archived_zh)
        outer_names = set()
        for base in (root, root / "src"):
            if not base.is_dir() or linked(base):
                continue
            for path in entries(base):
                if linked(path) or path in candidates:
                    continue
                if path.suffix == ".py" and path.is_file():
                    outer_names.add(path.stem)
                elif path.is_dir() and (path / "__init__.py").is_file():
                    outer_names.add(path.name)
        if outer_names:
            result["findings"].extend(outer_imports(repo, tracked, outer_names, local_file))
    if report["mode"] == "inspect" and report.get("layout") != "private":
        issues = []
        if len(candidates) != 1 or not independent(repo):
            issues.append("expected exactly one independent inner Git directory")
        outer = git(root, "rev-parse", "--is-inside-work-tree")
        if not (outer.returncode == 128 and "not a git repository" in decode(outer.stderr).lower()):
            issues.append("outer root could not be confirmed outside all Git repositories")
        if any(os.path.lexists(root / name) for name in (".git", ".gitignore")):
            issues.append("outer Git marker or ignore file present")
        if issues:
            result["findings"].append(dict(severity="error", code="layout.boundary",
                                           message="; ".join(issues), paths=[repo.name]))
    levels = {finding["severity"] for finding in result["findings"]}
    static_result = "FAIL" if "error" in levels else "REVIEW" if "warning" in levels else "PASS"
    result.update(repo=repo.name, tracked_files=len(tracked), cold_start="not_run", static_result=static_result)
    report["release_readiness"] = result


def outer_imports(repo, tracked, outer_names, local_file):
    """Identify public absolute imports that currently resolve only in the outer workspace."""
    public = {p.removeprefix("src/").split("/")[0].removesuffix(".py")
              for p in tracked if p.endswith(".py")}
    dependencies = set()
    config = local_file(repo, "pyproject.toml") if "pyproject.toml" in tracked else None
    if config:
        try:
            project = tomllib.loads(config.read_text(encoding="utf-8-sig")).get("project", {})
            groups = [project.get("dependencies", []), *project.get("optional-dependencies", {}).values()]
            dependencies = {m.group().lower().replace("-", "_") for group in groups for dep in group
                            if isinstance(dep, str) and (m := re.match(r"[\w.-]+", dep))}
        except (UnicodeError, ValueError, AttributeError, TypeError):
            pass  # The package checker reports malformed project metadata.
    names = {s for s in outer_names - public - sys.stdlib_module_names if s.lower() not in dependencies}
    if not names:
        return []
    hits = {}
    for rel, mode in tracked.items():
        if not rel.endswith(".py") or mode not in {"100644", "100755"}:
            continue
        source = local_file(repo, rel)
        if not source:
            continue
        try:
            tree = ast.parse(source.read_bytes(), rel)
        except (SyntaxError, ValueError, UnicodeError, RecursionError):
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imports = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and not node.level and node.module:
                imports = [node.module]
            else:
                continue
            for name in {module.split(".")[0] for module in imports} & names:
                hits.setdefault(name, []).append(f"{rel}:{node.lineno}")
    return [dict(severity="error", code="paths.outer_import",
                 message=f"Outer module {name!r} has no matching tracked module or declared distribution. "
                         "Resolve it in the isolated installation.", paths=paths) for name, paths in sorted(hits.items())]


def display(report):
    print(f"{report['mode'].upper()}  {report['workspace']}")
    if report["mode"] == "verify":
        for row in report.get("checks", []):
            print(f"[{'PASS' if row['passed'] else 'FAIL'}] {row['name']}")
            for line in row["details"]:
                print(f"    {line}")
        if "remotes" in report:
            print("Remotes: " + (", ".join(report["remotes"]) or "(none configured)"))
    else:
        for key, title in (("outer_code", "Outer code/tool candidates"),
                           ("research_assets", "Research assets")):
            print(f"{title}: " + (", ".join(report.get(key, [])) or "(none)"))
        for repo in report.get("repositories", []):
            print(f"Repository {repo['path']}")
            if "error" in repo:
                continue
            print(f"  {repo['marker']}  {repo['toplevel']}")
            print("  Local branches: " + (", ".join(repo["branches"]) or "(none)"))
            print("  Remotes: " + (", ".join(repo["remotes"]) or "(none)"))
            for line in repo["status"]:
                print(f"  {line}")
            if repo["disabled_filters"]:
                print("  Status compares raw worktree bytes; disabled " +
                      ", ".join(repo["disabled_filters"]))
        if "python_files" in report:
            print(f"Python scan: {report['python_files']} files in workspace root and " +
                  (", ".join(report["scan_dirs"]) or "(no additional directories)"))
            if report["skipped_roots"]:
                print("  Skipped links/repositories: " + ", ".join(report["skipped_roots"]))
            print("  Outer module candidates: " + ", ".join(report["module_names"]))
            for hit in report["references"]:
                print(f"  {hit['file']}:{hit['line']}  {hit['kind']}  {hit['reference']}")
    if "release_readiness" in report:
        release = report["release_readiness"]
        print(f"Release audit: {release['static_result']}  {release['repo']} "
              f"({release['tracked_files']} indexed paths; cold start not run)")
        for item in release["findings"]:
            print(f"[{item['severity'].upper()}] {item['code']}  {item['message']}")
            for path in item.get("paths", []):
                print(f"    {path}")
    for message in report["errors"]:
        print(f"[ERROR] {message}")
    print("Result: " + report["result"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", required=True, type=Path)
    parser.add_argument("--mode", required=True, choices=("inspect", "verify"))
    parser.add_argument("--layout", choices=("independent", "private"), default="independent",
                        help="private: a private workspace with a pinned public GitHub submodule")
    parser.add_argument("--code-repo", help="select a named direct child for verify or release inspection")
    parser.add_argument("--paper-repo", action="append", default=[], metavar="RELATIVE_DIR",
                        help="explicitly verify a manuscript directory (repeatable)")
    parser.add_argument("--release-readiness", action="store_true",
                        help="audit the public tracked release in inspect mode (always enabled in verify)")
    parser.add_argument("--skip-outer-sources", action="store_true",
                        help="skip the outer research Python inventory for a focused release inspection")
    parser.add_argument("--scan-dir", action="append", default=[], metavar="RELATIVE_DIR",
                        help="inspect additional outer Python sources (repeatable)")
    parser.add_argument("--json", action="store_true", help="emit one JSON object")
    args = parser.parse_args()
    if args.layout == "private" and not args.code_repo:
        parser.error("--layout private requires --code-repo")
    if args.skip_outer_sources and (args.mode != "inspect" or not args.release_readiness or args.scan_dir):
        parser.error("--skip-outer-sources requires inspect --release-readiness without --scan-dir")
    report = {"mode": args.mode, "workspace": str(args.workspace), "errors": []}
    try:
        root = args.workspace.resolve(strict=True)
        report["workspace"] = str(root)
        if not root.is_dir():
            raise AuditError("workspace must be a directory")
        private_repo = None
        if args.layout == "private":
            report.update(layout="private", remote_visibility="not_verified")
            config = root / "archive/workspace.json"
            if os.path.lexists(config):
                from submissions import Plan
                plan = Plan(root)
                if "papers" in plan.cfg:
                    if not set(args.paper_repo) <= plan.papers.keys() or args.code_repo != plan.cfg["code"]:
                        raise AuditError("The requested directories disagree with archive/workspace.json")
                    args.paper_repo = list(plan.papers)
                    if args.mode == "verify":
                        import maintenance
                        summary = maintenance.inspect(plan)
                        report["manuscripts"] = summary
                        report["errors"].extend(summary["issues"])
            if not args.paper_repo:
                raise AuditError("Specify --paper-repo for a workspace without a manuscript registry")
            private_repo = private_code_repo(root)
            if args.code_repo != private_repo.name:
                raise AuditError("--code-repo differs from the private gitlink")
        code_candidates, paper_repos, explicit_papers, rogue_markers = discover_repos(
            root, args.code_repo, args.paper_repo, private=bool(private_repo)
        )
        all_repos = sorted({*code_candidates, *paper_repos,
                            *[root / Path(m).parent for m in rogue_markers]})
        if args.mode == "inspect":
            if args.code_repo and not args.release_readiness and not private_repo:
                raise AuditError("--code-repo in inspect mode requires --release-readiness")
            inspect(root, all_repos, args.scan_dir, report, args.skip_outer_sources)
        else:
            if args.scan_dir:
                raise AuditError("--scan-dir applies to inspect only")
            verify(root, code_candidates, paper_repos, explicit_papers,
                   rogue_markers, args.code_repo, report, private_repo=private_repo)
        if args.release_readiness or args.mode == "verify" and report.get("code_repo"):
            release_probe(root, code_candidates, args.code_repo, report)
    except (OSError, RuntimeError, AuditError, ValueError, KeyError, TypeError) as exc:
        report["errors"].append(str(exc))
    code = 0
    if report["errors"]:
        code = 2
    elif (any(not row["passed"] for row in report.get("checks", [])) or
          any(row["severity"] == "error" for row in report.get("release_readiness", {}).get("findings", []))):
        code = 1
    report["result"] = ("PASS", "FAIL", "INCOMPLETE")[code]
    if args.json:
        print(json.dumps(report, ensure_ascii=True, indent=2))
    else:
        display(report)
    return code


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="backslashreplace")
    raise SystemExit(main())
