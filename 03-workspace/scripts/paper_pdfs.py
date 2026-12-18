"""Organize local documents or archive a checked manuscript PDF. Preview by default."""
import argparse
from contextlib import ExitStack, contextmanager
from datetime import datetime, timezone, timedelta
import json
import os
from pathlib import Path
import re
import shutil
import sys

from audit_workspace_layout import (MANUSCRIPT_PDF, valid_pdf_edition, entries, git, independent, is_paper_dir, linked,
                                    manuscript_issues, no_shared_index, stdout)
from paper_commit import manuscript_root, names
from paper_rules import registered_target

WORD_EXTENSIONS = {".docx", ".doc", ".docm"}
LEGACY = "working/manuscript_backups"


def require_ignored(repo, root, paths, *, tracked_rules=True):
    # Without --no-index Git omits tracked files. Require the repository's own rules.
    names = {p.relative_to(root).as_posix() for p in paths}
    if not names:
        return
    rules = {p.relative_to(root).as_posix() for p in (root / ".gitignore", repo / ".gitignore")
             if p.is_file() and not linked(p)}
    if tracked_rules:
        tracked = stdout(git(root, "ls-files", "-z", "--", *sorted(rules)))
        rules.intersection_update(tracked.split("\0"))
    data = "".join(name + "\0" for name in sorted(names)).encode()
    result = git(root, "check-ignore", "-v", "-z", "--stdin", input_bytes=data)
    fields = stdout(result, (0, 1)).split("\0")[:-1]
    for offset in range(0, len(fields), 4):
        source, _, pattern, name = fields[offset:offset + 4]
        if source in rules and not pattern.startswith("!"):
            names.discard(name)
    if names:
        raise ValueError(f"tracked or not ignored by paper .gitignore: {sorted(names)}")


def check_input(path, build):
    if (not path.is_relative_to(build) or path.suffix.lower() != ".pdf"
            or path.resolve(strict=True) != path or linked(path) or not path.is_file()):
        raise ValueError(f"expected a local PDF under {build}: {path}")
    with path.open("rb") as src:
        header = src.read(5)
        src.seek(max(0, path.stat().st_size - 1024))
        if header != b"%PDF-" or b"%%EOF" not in src.read():
            raise ValueError(f"invalid or incomplete PDF: {path}")


def move_exclusive(source, target):
    # Windows rename fails on collisions. POSIX rename would overwrite the target.
    if os.name == "nt":
        source.rename(target)
    else:
        os.link(source, target)
        try:
            source.unlink()
        except OSError:
            target.unlink()
            raise


def check_folders(repo, prefix):
    if not prefix.strip() or re.search(r'[\\/:*?"<>|\x00-\x1f]', prefix):
        raise ValueError("expected a filename prefix, without a path")
    if repo.resolve(strict=True) != repo or not repo.is_dir() or linked(repo):
        raise ValueError(f"unsafe manuscript directory: {repo}")
    for folder in (repo / "working", repo / LEGACY, repo / "backups"):
        if os.path.lexists(folder) and (linked(folder) or not folder.is_dir()
                                       or folder.resolve(strict=True) != folder
                                       or os.path.lexists(folder / ".git")):
            raise ValueError(f"unsafe document directory: {folder}")


def edition(path, prefix):
    # Parse numeric versions, never timestamps or lexicographic v9/v10 order.
    name = path.with_suffix(".pdf").name if path.suffix.lower() in WORD_EXTENSIONS else path.name
    match = MANUSCRIPT_PDF.fullmatch(name)
    if not match or match["prefix"] != prefix:
        return None
    date = datetime.strptime(match["date"], "%Y%m%d").date()
    return (date, int(match["number"] or 1))


def choose_word(words, prefix, keep_word):
    if keep_word is not None:
        for path in words:
            if path.name == keep_word:
                return path
        raise ValueError("--keep-word must name an existing Word file in the manuscript root")
    if len(words) <= 1:
        return next(iter(words), None)
    versions = {edition(p, prefix): p for p in words}
    if None in versions or len(versions) != len(words):
        raise ValueError(f"ambiguous Word editions, use --keep-word: {[p.name for p in words]}")
    return versions[max(versions)]


def scan_documents(repo, prefix, keep_word, *, replacing=False, candidates=None):
    check_folders(repo, prefix)
    words, current, previous, saved, other = [], [], [], [], []
    for folder in (repo, repo / LEGACY, repo / "backups"):
        if not folder.exists():
            continue
        for path in entries(folder):
            if path.name.startswith(("~$", ".~lock.")):
                raise ValueError(f"document lock present: {path}")
            # In a migration, explicitly mapped originals already have a verified destination.
            if candidates is not None and path.relative_to(repo).as_posix() not in candidates:
                continue
            suffix = path.suffix.lower()
            if suffix != ".pdf" and suffix not in WORD_EXTENSIONS:
                if folder != repo:
                    raise ValueError(f"unexpected item in document backups: {path}")
                continue
            if linked(path) or not path.is_file() or not path.stat().st_size:
                raise ValueError(f"unsafe or empty manuscript document: {path}")
            if folder == repo / LEGACY:
                previous.append(path)
            elif folder != repo:
                saved.append(path)
            elif suffix in WORD_EXTENSIONS:
                words.append(path)
            elif edition(path, prefix):
                current.append(path)
            else:
                other.append(path.name)
    word = choose_word(words, prefix, keep_word)
    previous.extend(p for p in words if p != word)
    versions = {}
    for p in current:
        versions.setdefault(edition(p, prefix), []).append(p)
    for group in versions.values():
        if not valid_pdf_edition([p.name for p in group]):
            raise ValueError(f"ambiguous PDF editions or incomplete pair: {[p.name for p in group]}")
    keep = sorted(versions[max(versions)]) if versions and not replacing else []
    previous.extend(p for p in current if p not in keep)
    destinations = {p.name.casefold() for p in saved}
    for old in previous:
        if old.name.casefold() in destinations:
            raise ValueError(f"backup destination already exists: {old.name}")
        destinations.add(old.name.casefold())
    return keep, word, previous, saved, other


def document_plan(repo, prefix, keep_word=None, *, candidates=None):
    """Pure filesystem inspection for audit and isolated migrations, including non-Git sources."""
    current, word, previous, _, other = scan_documents(repo, prefix, keep_word, candidates=candidates)
    return dict(status="preview", current=[p.name for p in current],
                word=word.name if word else None, unmanaged=other,
                moves=[dict(source=p.relative_to(repo).as_posix(), target="backups/" + p.name)
                       for p in previous])


@contextmanager
def document_lock(repo):
    working = repo / "working"
    working.mkdir(exist_ok=True)
    lock = working / ".paper-pdfs.lock"
    with lock.open("xb"):
        pass
    try:
        yield
    finally:
        lock.unlink()


def organize(repo, prefix, apply=False, keep_word=None):
    """Only move ignored documents, including before a new private repo has its first commit."""
    plan = document_plan(repo, prefix, keep_word)
    root = Path(stdout(git(repo, "rev-parse", "--show-toplevel")).strip()).resolve(strict=True)
    if repo == root:
        manuscript_root(repo)
    else:
        rel = repo.relative_to(root).as_posix()
        if not (re.fullmatch(r"paper|papers/[^/]+|manuscript", rel, re.I)
                and is_paper_dir(repo, root) and independent(root)):
            raise ValueError("expected an ordinary manuscript directory under its owning repository")
        no_shared_index(root)
        registered_target(root, repo, prefix=prefix)
    previous = [repo / row["source"] for row in plan["moves"]]
    targets = [repo / row["target"] for row in plan["moves"]]
    present = [repo / name for name in plan["current"]]
    if plan["word"]:
        present.append(repo / plan["word"])
    if (repo / "backups").exists():
        present.extend(entries(repo / "backups"))
    require_ignored(repo, root, present + previous + targets, tracked_rules=False)
    if apply:
        if previous:
            with document_lock(repo):
                if document_plan(repo, prefix, keep_word) != plan:
                    raise ValueError("document set changed during organization")
                publish([], [], previous, repo / "backups")
        plan["status"] = "organized"
    return plan


def publish(inputs, outputs, previous, archive):
    with ExitStack() as rollback:
        if not archive.exists():
            archive.mkdir()
            rollback.callback(archive.rmdir)
        for source, target in zip(inputs, outputs):
            with source.open("rb") as src, target.open("xb") as dst:
                rollback.callback(target.unlink)
                shutil.copyfileobj(src, dst)
            if source.stat().st_size != target.stat().st_size:
                raise OSError(f"incomplete copy: {target}")
        for old in previous:
            saved = archive / old.name
            move_exclusive(old, saved)
            rollback.callback(move_exclusive, saved, old)
        rollback.pop_all()


def plan_pdf(repo, prefix, pdf, apply, keep_word=None, *, utc_offset=None):
    return plan_edition(repo, prefix, [pdf], apply, keep_word, utc_offset)


def plan_pair(repo, prefix, inputs, apply, keep_word=None, *, utc_offset=None):
    if len(inputs) != 2:
        raise ValueError("Provide both --en and --zh")
    return plan_edition(repo, prefix, list(inputs), apply, keep_word, utc_offset)


def plan_edition(repo, prefix, inputs, apply, keep_word, utc_offset):
    check_folders(repo, prefix)
    root = manuscript_root(repo)
    registered_target(root, repo, prefix=prefix, active=True)
    if not any(path.is_file() and not linked(path) for path in (repo / ".gitignore", root / ".gitignore")):
        raise ValueError("expected an ignore file in the paper or its owning repository")
    if root != repo:
        # New sources can be present before their first approved manuscript commit.
        sources = names(stdout(git(repo, "ls-files", "-co", "--exclude-standard", "-z")))
        ignored = names(stdout(git(repo, "ls-files", "-ci", "--exclude-standard", "-z")))
        issues = manuscript_issues(repo, sources, ignored.__contains__)
        if issues:
            raise ValueError(", ".join(issues))
    if len(inputs) not in (1, 2):
        raise ValueError("Expected one PDF or an EN/ZH pair")
    for path in inputs:
        check_input(path, repo / "working/latex_build")
    if len(inputs) == 2 and inputs[0].samefile(inputs[1]):
        raise ValueError("Provide two distinct PDFs")
    if not apply:
        return archive_edition(repo, root, prefix, inputs, False, keep_word, utc_offset)
    with document_lock(repo):
        return archive_edition(repo, root, prefix, inputs, True, keep_word, utc_offset)


def archive_edition(repo, root, prefix, inputs, apply, keep_word, utc_offset):
    archive = repo / "backups"
    zone = None if utc_offset is None else timezone(timedelta(hours=utc_offset))
    today = datetime.now(zone).strftime("%Y%m%d")
    versions = [0]
    if stdout(git(root, "rev-parse", "--verify", "--quiet", "HEAD"), (0, 1)).strip():
        subjects = stdout(git(root, "log", "--format=%s"))
        versions.extend(map(int, re.findall(rf"^{today}v([1-9][0-9]*)$", subjects, re.M)))
    _, word, previous, saved, unmanaged = scan_documents(repo, prefix, keep_word, replacing=True)
    for path in previous + saved:
        match = MANUSCRIPT_PDF.fullmatch(path.name)
        if match and match["prefix"] == prefix and match["date"] == today:
            versions.append(int(match["number"] or 1))

    number = max(versions) + 1
    suffixes = ("",) if len(inputs) == 1 else ("_en", "_zh")
    outputs = [repo / f"{prefix}_{today}_v{number}{s}.pdf" for s in suffixes]
    backups = [archive / old.name for old in previous]
    for target in outputs + backups:
        if os.path.lexists(target):
            raise FileExistsError(f"destination already exists: {target}")
    require_ignored(repo, root, inputs + outputs + previous + backups + saved + ([word] if word else []))
    if apply:
        publish(inputs, outputs, previous, archive)
    return {"status": "archived" if apply else "preview", "version": f"{today}v{number}",
            "current": [p.name for p in outputs], "word": word.name if word else None,
            "backups": [p.relative_to(repo).as_posix() for p in backups], "unmanaged": unmanaged}


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--repo", type=Path, required=True, help="manuscript directory, not the workspace root")
    parser.add_argument("--prefix", required=True, help="exact prefix of the main manuscript PDFs")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--pdf", type=Path, action="append", help="one checked PDF in working/latex_build/")
    mode.add_argument("--en", type=Path, action="append", help="English PDF, only together with --zh")
    parser.add_argument("--zh", type=Path, action="append", help="Chinese PDF, only together with --en")
    parser.add_argument("--utc-offset", type=int, choices=range(-12, 15), metavar="HOURS",
                        help="Date for edition numbering, integer offset from UTC. Default: local time")
    mode.add_argument("--organize", action="store_true", help="tidy existing documents without adding a PDF")
    parser.add_argument("--keep-word", help="exact root Word filename to retain for ambiguous or annotated drafts")
    parser.add_argument("--apply", action="store_true", help="write the planned changes")
    args = parser.parse_args()
    if args.en or args.zh:
        if not args.en or not args.zh or len(args.en) != 1 or len(args.zh) != 1:
            parser.error("Provide exactly one --en and one --zh without --pdf or --organize")
        return plan_pair(args.repo.absolute(), args.prefix, [args.en[0].absolute(), args.zh[0].absolute()],
                         args.apply, args.keep_word, utc_offset=args.utc_offset)
    if args.organize:
        return organize(args.repo.absolute(), args.prefix, args.apply, args.keep_word)
    if len(args.pdf) != 1:
        parser.error("provide exactly one --pdf")
    return plan_pdf(args.repo.absolute(), args.prefix, args.pdf[0].absolute(), args.apply, args.keep_word,
                    utc_offset=args.utc_offset)


if __name__ == "__main__":
    try:
        print(json.dumps(main()))
    except (OSError, RuntimeError, ValueError) as exc:
        print(json.dumps({"status": "blocked", "reason": str(exc)}))
        sys.exit(2)
