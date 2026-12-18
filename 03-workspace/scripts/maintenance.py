"""Daily local maintenance and read-only checks, independent of Release publication."""
from contextlib import ExitStack
import json
import os
from pathlib import Path, PurePosixPath
import re

import audit_workspace_layout as audit
from init_workspace import s
import paper_pdfs
from paper_rules import ROUND, STAGE, allowed_in_paper_repo, index_block, local_poster
from submissions import INDEX, check_review_files, submission_version, validate_round

CACHE = re.compile(r"main(?:_zh)?\.(?:aux|bbl|blg|fls|log|out|toc|synctex\.gz|fdb_latexmk)")
LIGHT = {".csv", ".json", ".jsonl"}


def run_summary(root, cfg):
    records = s.snapshots(root, cfg)
    stored = {p.split("/")[2] for p in s.inventory(records) if p.startswith(s.RUNS)}
    results = {}
    folder = s.local(root, "experiments/runs")
    if folder.exists():
        for path in audit.entries(folder):
            name = s.identifier(path.name)
            state = s.run_state(root, name)
            known = name in stored
            results[name] = dict(state=state, in_local_manifest=known)
    return dict(runs=results, latest_local_snapshot=records[-1]["tag"] if records else None,
                remote_verified=False)


def derive(plan, args, summary):
    if args.derive:
        s.require(args.run, "Choose a verified --run for --derive")
    if args.run:
        run = s.identifier(args.run)
        s.require(run in summary["runs"], f"Missing experiment run: {run}")
        if args.derive:
            s.require(summary["runs"][run]["state"] == "complete", "Incomplete or unconfirmed run")
        for name in args.derive:
            rel = s.relative(name)
            s.require(PurePosixPath(rel).suffix.lower() in LIGHT, "Expected CSV, JSON or JSONL")
            src = s.local(plan.root, s.RUNS + run + "/" + rel)
            s.require(src.is_file() and src.stat().st_size, f"Missing derived data: {src}")
            s.check_publishable(src, rel)
            dest = "experiments/derived/" + run + "/" + rel
            plan.copy(src, dest)


def ordinary_moves(root, paper):
    """Move only known TeX intermediates or new figures deliberately staged for intake."""
    repo = s.local(root, paper)
    paths = [(p, "working/latex_build/loose/" + p.name) for p in audit.entries(repo)
             if CACHE.fullmatch(p.name)]
    intake = s.local(repo, "working/incoming")
    if intake.exists():
        for p in audit.entries(intake):
            rel = "figures/" + p.name
            s.require(allowed_in_paper_repo(rel), f"Unclassified figure input: {p}")
            paths.append((p, rel))
    moves = []
    if paths:
        audit.no_shared_index(root)
        paper_pdfs.require_ignored(repo, root, [p for p, _ in paths], tracked_rules=False)
    for src, rel in paths:
        target = s.local(repo, rel)
        s.require(s.ordinary(src).is_file() and not target.exists(), f"Unsafe or occupied target: {rel}")
        s.require(not os.path.lexists(target.parent / ".git"), f"Nested repository: {target.parent}")
        if rel.startswith("figures/"):
            s.require(src.stat().st_size and audit.git(root, "check-ignore", "--no-index", "-q", "--",
                      target.relative_to(root).as_posix()).returncode == 1,
                      f"Empty or ignored official figure: {target}")
        moves.append((src, target, s.sha(src)))
    return moves


def maintain(plan, args, apply):
    summary = run_summary(plan.root, plan.cfg)
    derive(plan, args, summary)
    if args.experiments_only:
        s.require(not args.keep_word, "--experiments-only cannot select a Word file")
        return {**plan.execute(apply), **summary}
    if "papers" in plan.cfg:
        plan.metadata()
    repo = plan.root / plan.paper
    prefix = plan.cfg["pdf_prefix"]
    document = paper_pdfs.document_plan(repo, prefix, args.keep_word)
    if document["moves"] or os.path.lexists(plan.root / ".git"):
        document = paper_pdfs.organize(repo, prefix, False, args.keep_word)
    moves = ordinary_moves(plan.root, plan.paper)

    def finish():
        with ExitStack() as rollback:
            for source, dest, digest in moves:
                s.require(s.sha(s.ordinary(source)) == digest, f"Source changed: {source}")
                dest.parent.mkdir(exist_ok=True, parents=True)
                paper_pdfs.move_exclusive(source, dest)
                rollback.callback(paper_pdfs.move_exclusive, dest, source)
                s.require(s.sha(dest) == digest, f"Move verification failed: {dest}")
            if document["moves"]:
                s.require(paper_pdfs.document_plan(repo, prefix, args.keep_word) == document,
                          "Document set changed during maintenance")
                paper_pdfs.organize(repo, prefix, True, args.keep_word)
            rollback.pop_all()

    result = plan.execute(apply, finish)
    result.update(**summary, current=document["current"], word=document["word"],
                  unmanaged=document["unmanaged"], moves=document["moves"] + [
                      dict(source=p.relative_to(repo).as_posix(), target=t.relative_to(repo).as_posix())
                      for p, t, _ in moves])
    return result


def check_receipt(repo, stage, missing):
    rel = "submissions/" + stage
    record = s.local(repo, rel + "/submission.md")
    version = submission_version(record)
    rows = s.delivery_files(record)
    for name, digest in rows.items():
        path = s.local(repo, rel + "/" + name)
        if not path.exists():
            missing.append(f"{repo.name}/{rel}/{name}")
        else:
            s.require(path.is_file() and s.sha(path) == digest, f"Submitted original changed: {path}")
    extra = {item.name for item in record.parent.iterdir()} - {"submission.md", *rows}
    s.require(not extra, f"Unlisted files in {rel}: {sorted(extra)}")
    return version


def check_rounds(repo, missing):
    rounds = {}
    folder = s.local(repo, "review")
    for item in audit.entries(folder) if folder.exists() else []:
        name = item.name
        s.require(re.fullmatch(ROUND, name) and s.ordinary(item).is_dir(), f"Invalid review round: {name}")
        record = json.loads(s.local(item, "round.json").read_bytes())
        validate_round(record, name)
        rounds[name] = record
        check_review_files({p.name for p in item.iterdir()})
    s.require(sorted(rounds) == [f"round-{i:02d}" for i in range(1, len(rounds)+1)],
              f"Nonconsecutive review rounds: {sorted(rounds)}")
    folder = s.local(repo, "submissions")
    for item in audit.entries(folder) if folder.exists() else []:
        stage = item.name
        s.require(re.fullmatch(STAGE, stage) and s.ordinary(item).is_dir(), f"Invalid submission: {stage}")
        version = check_receipt(repo, stage, missing)
        if stage.startswith("round-"):
            r = rounds.get(stage)
            s.require(r and (r.get("revised") or r["sent"]) == version, f"Wrong submission version: {stage}")
    return list(rounds)


def check_venue(root, paper, entry, missing):
    repo = s.local(root, paper)
    docs = paper_pdfs.document_plan(repo, entry["pdf_prefix"])
    s.require(not docs["unmanaged"] and not docs["moves"], f"Pending document cleanup: {docs}")
    docs["rounds"] = check_rounds(repo, missing)
    files = set()
    for p in audit.entries(repo):
        s.ordinary(p)
        if p.is_dir():
            s.require(p.name in {"figures", "supplement", "review", "submissions", "working", "backups", "poster"},
                      f"Unclassified folder: {p.name}")
            if p.name not in {"working", "backups"}:
                files.update(s.walk(repo, p.name))
        elif p.name not in docs["current"] and p.name != docs["word"]:
            files.add(p.name)
    s.require("main.tex" in files, "Missing main.tex")
    pdfs = audit.paper_pdf_references(repo, files)
    s.require(pdfs <= files, f"Missing referenced PDF figures: {sorted(pdfs - files)}")
    local, sources = [], []
    for name in sorted(files):
        if local_poster(name) or (re.fullmatch(rf"submissions/{STAGE}/[^/]+", name)
                                  and not name.endswith("/submission.md")):
            local.append(name)
            continue
        s.require(allowed_in_paper_repo(name, pdfs) and s.local(repo, name).stat().st_size,
                  f"Unclassified or empty manuscript asset: {name}")
        s.require("/" in name or not name.lower().endswith(".tex") or name in {"main.tex", "main_zh.tex"},
                  f"Extra main manuscript: {name}")
        sources.append(name)
    s.require(not ordinary_moves(root, paper), "Unfiled build products or new figures")
    if (root / ".git").exists():
        paper_pdfs.organize(repo, entry["pdf_prefix"])
        paper_pdfs.require_ignored(repo, root, [repo / n for n in local], tracked_rules=False)
        hidden = audit.stdout(audit.git(repo, "check-ignore", "--no-index", "-z", "--stdin",
                               input_bytes=("\0".join(sources)+"\0").encode()), (0, 1))
        s.require(not hidden, f"Required manuscript assets ignored: {hidden.split(chr(0))}")
    return docs


def inspect(plan, require_originals=False):
    root = plan.root
    failures, missing, papers = [], [], {}
    if any(path.startswith("papers/") for path in plan.papers):
        index = s.local(root, INDEX).read_text(encoding="utf-8")
        if index.count(index_block(plan.papers, plan.paper)) != 1:
            failures.append(f"Stale {INDEX}")
        expected = {INDEX, *plan.papers}
        failures.extend("Unregistered: " + p.name for p in audit.entries(root / "papers")
                        if "papers/" + p.name not in expected)
    expected_root = {".git", ".gitignore", ".gitattributes", ".gitmodules", "README.md", "AGENTS.md",
                     "archive", "docs", "scripts", "tests", "working", "experiments", plan.cfg["code"]}
    expected_root.update(k.split("/")[0] for k in plan.papers)
    failures.extend("Unclassified root entry: " + p.name for p in audit.entries(root)
                    if p.name not in expected_root)
    working = s.local(root, "working")
    if working.exists() and not working.is_dir():
        failures.append("Expected a directory: working")
    experiments = s.local(root, "experiments")
    if experiments.exists():
        failures.extend(f"Unclassified experiment path: {p.name}" for p in audit.entries(experiments)
                        if p.name not in ("runs", "derived") or not s.ordinary(p).is_dir())
        failures.extend(f"Unexpected derived file: {p}" for p in s.walk(root, "experiments/derived")
                        if PurePosixPath(p).suffix.lower() not in LIGHT)
    for rel, entry in plan.papers.items():
        try:
            papers[rel] = check_venue(root, rel, entry, missing)
        except (OSError, RuntimeError, ValueError, TypeError, KeyError) as exc:
            failures.append(f"{rel}: {exc}")
    if missing and require_originals:
        failures.extend("Missing delivery: " + p for p in missing)
    if (root / ".git").exists():
        audit.no_shared_index(root)
        tracked = audit.stdout(audit.git(root, "ls-files", "-z")).split("\0")
        for name in tracked:
            if (name.startswith(("experiments/runs/", "working/", "work/", "archive/inbox/"))
                    or Path(name).suffix.lower() in paper_pdfs.WORD_EXTENSIONS
                    or any(name.startswith(path + "/" + d + "/") for path in plan.papers
                           for d in ("working", "backups"))):
                failures.append(f"Unexpectedly tracked: {name}")
    return dict(status="fail" if failures else "pass", paper=plan.paper, papers=papers,
                issues=failures, missing_local_originals=missing, git_initialized=(root / ".git").exists(),
                **run_summary(root, plan.cfg))
