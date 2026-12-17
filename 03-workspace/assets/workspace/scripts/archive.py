"""Inspect daily work, prepare local increments and verify private archives. No automatic Git writes."""
from __future__ import annotations

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import re
import subprocess
import sys
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from recovery import snapshots as s
from recovery.github_release import GitHub, check_code, downloads


def changed_files(root, names, expected, quick=False):
    def measure(name):
        path = root / name
        state = "new" if name not in expected else "same" if quick or s.sha(path) == expected[name] else "changed"
        return name, path.stat().st_size, state

    changes = {}
    size = 0
    with ThreadPoolExecutor(4) as pool:
        for name, length, state in pool.map(measure, names):
            size += length
            if state != "same":
                changes[name] = state
    return size, changes


def inspect(root, cfg, records, quick=False):
    """Status is a comparison with manifests, never a promise of remote coverage."""
    root = s.io_root(root)
    old = s.inventory(records)
    old_runs = Counter(k.split("/")[2] for k in old if k.startswith(s.RUNS))
    runs = []
    folder = s.local(root, s.RUNS.rstrip("/"))
    for d in sorted(folder.iterdir()) if folder.exists() else []:
        s.require(s.ordinary(d).is_dir(), f"Unclassified entry in runs: {d.name}")
        state = s.run_state(root, d.name)
        names = list(s.walk(root, s.RUNS + d.name))
        size, delta = changed_files(root, names, old, quick)
        new = list(delta.values()).count("new")
        missing = old_runs.pop(d.name, 0) - (len(names) - new)
        runs.append(dict(run=d.name, state=state, files=len(names), bytes=size, new=new,
                         changed=None if quick else len(delta)-new, missing=missing, examples=list(delta)[:5],
                         keep=d.name in cfg.get("keep_runs", [])))
    inbox = list(s.walk(root, s.INBOX.rstrip("/")))
    _, pending = changed_files(root, inbox, old)
    manuscript = s.pdf_inventory(records)
    pdfs = {name: "new" if name not in manuscript else
            "same" if s.sha(path) == manuscript[name] else "conflict"
            for name, path in s.paper_files(root, cfg, archived=manuscript).items()}
    originals, scratch = {}, {}
    for paper in s.paper_registry(cfg):
        working = paper + "/working"
        scratch[paper] = sum(not p.startswith(working + "/manuscript_backups/")
                             for p in s.walk(root, working))
        files = [p.relative_to(root).as_posix() for p in s.local(root, paper).glob("*")
                 if p.suffix.lower() in (".doc", ".docx", ".docm")]
        for folder in ("backups", "submissions"):
            files.extend(s.walk(root, paper + "/" + folder))
        for name in sorted(files):
            member = s.original_name(paper, name)
            if member and not Path(name).name.startswith("~$"):
                path = s.local(root, name)
                s.require(path.is_file(), f"Invalid manuscript original: {name}")
                originals[name] = "new" if member not in old else "same" if s.sha(path) == old[member] else "conflict"
    return dict(run_hashes_checked=not quick, tags=[r["tag"] for r in records], inventory_files=len(old),
                inventory_pdfs=len(manuscript), runs=runs, archive_only_runs=sorted(old_runs),
                inbox_pending=pending, local_pdfs=pdfs, local_originals=originals,
                working_by_paper=scratch, working_unclassified=sum(scratch.values()),
                working_note="Review working/ separately. Previews and unclassified files are never auto-archived.")


def candidates(report):
    s.require(report["run_hashes_checked"], "Cleanup assessment needs a full hash check")
    return [r["run"] for r in report["runs"] if not r["keep"] and r["state"] == "complete"
            and r["files"] and not (r["new"] or r["changed"] or r["missing"])]


def remote_inventory(root, cfg, records, fresh=False):
    g = GitHub(root, cfg)
    for record in records:
        g.verify(record["tag"], record["parts"] + record["pdfs"])
    if not fresh:
        return "metadata only" if records else "no archive"
    head, pin = g.verify_branch(root, cfg)
    g.verify_history(records)
    with tempfile.TemporaryDirectory() as tmp:
        count = s.restore(root, cfg, records, Path(tmp), downloads(root, cfg, remote=g), "assets", None)
    s.require(g.verify_branch(root, cfg) == (head, pin), "Source changed during verification")
    return f"{count} downloaded entries checked at {head}"


def summarize(report):
    print("Local manifests:", " -> ".join(report["tags"]) or "(none)",
          f'({report["inventory_files"]} paths, {report["inventory_pdfs"]} PDFs)')
    print("Remote:", report["remote"])
    print("Git:", report["git"])
    if not report["run_hashes_checked"]:
        print("Quick view only. Existing run paths have not been hashed.")
    for r in report["runs"]:
        note = " [keep]" if r["keep"] else ""
        print(f'{r["run"]}{note}  {r["state"]}  {r["files"]} files  {r["bytes"]/2**20:.1f} MiB'
              f'  new={r["new"]} changed={r["changed"] if r["changed"] is not None else "?"} missing={r["missing"]}')
        for name in r["examples"]:
            print("  ", name)
    print("Runs only in manifests:", len(report["archive_only_runs"]))
    print("Inbox pending:", len(report["inbox_pending"]))
    for name, state in report["inbox_pending"].items():
        print(" ", state, name)
    print("Local edition PDFs:", dict(Counter(report["local_pdfs"].values())))
    for name, state in report["local_pdfs"].items():
        if state != "same":
            print(" ", state, name)
    print("Local Word and submission originals (explicit --file only):",
          dict(Counter(report["local_originals"].values())))
    for name, state in report["local_originals"].items():
        if state != "same":
            print(" ", state, name)
    print("Working files outside PDF backups:", report["working_unclassified"], report["working_note"])
    if "cleanup_candidates" in report:
        print("Dry run only. Nothing will be deleted.")
        print("Review candidates:", report["cleanup_candidates"] or "(none)")
        print(report["cleanup_note"])


def status(root, cfg, records, args):
    fresh = getattr(args, "verify", False)
    remote = remote_inventory(root, cfg, records, fresh) if args.remote or fresh else "not checked"
    report = inspect(root, cfg, records, getattr(args, "quick", False))
    report["remote"] = remote
    if (root / ".git").exists():
        changes = s.git(root, "status", "--porcelain=v1", "--untracked-files=all")
        report["git"] = f"{len(changes.splitlines())} pending path(s)"
        try:
            report["git"] += ", code pin " + check_code(root, cfg)
        except ValueError:
            report["git"] += ", check code submodule setup"
    else:
        report["git"] = "workspace not initialized"
    if args.command == "clean":
        report["cleanup_candidates"] = candidates(report) if fresh else []
        report["cleanup_note"] = ("Separate clone, paper, evidence, benchmark and deletion approval still required."
                                  if fresh else "No deletion assessment without --verify and fresh remote bytes.")
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        summarize(report)


def prepare(root, cfg, records, args):
    if args.rebuild:
        s.require(not (args.run or args.file or args.pdf_version or args.dry_run or args.list_files or args.paper),
                  "Use --rebuild with --tag only")
        record = s.through(records, args.tag)[-1]
        s.rebuild_stage(root, cfg, record)
        print("Local increment rebuilt and verified:", args.tag)
        return
    s.require(args.run or args.file or args.pdf_version, "Specify --run, --file or --pdf-version")
    tag = s.identifier(args.tag)
    s.require(not re.fullmatch(s.EDITION, tag) and all(s.key(tag) != s.key(r["tag"]) for r in records),
              "Choose a new archive tag distinct from a paper edition")
    paper = s.selected_paper(cfg, args.paper)
    selected, pdfs = s.select(root, cfg, records, args.run, args.file, args.pdf_version, paper)
    entries = s.paper_registry(cfg)
    size = sum(s.source_file(s.io_root(root), k, entries).stat().st_size for k in selected)
    size += sum(p.stat().st_size for p in pdfs.values())
    result = dict(tag=tag, paper=paper, parent=records[-1]["tag"] if records else None, files=len(selected),
                  pdfs=list(pdfs), bytes=size, action="preview" if args.dry_run else "local only")
    if args.list_files:
        result["paths"] = list(selected)
    if not selected and not pdfs:
        result["action"] = "no changes"
    elif not args.dry_run:
        pin = check_code(root, cfg)
        s.require(not s.git(root / cfg["code"], "status", "--porcelain=v1"), "Code checkout has edits")
        record = s.prepare(root, cfg, records, tag, selected, pdfs, pin)
        s.require(s.snapshots(root, cfg)[-1] == record, "Check snapshot chain")
        result["manifest"] = s.manifest_path(root, tag).relative_to(root).as_posix()
        result["parts"] = len(record["parts"])
    print(json.dumps(result, ensure_ascii=False, indent=2))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="command", required=True)
    for name, help_text in (("status", "Compare local files to the cumulative inventory"),
                            ("clean", "Read-only cleanup assessment. No delete operation exists")):
        a = sub.add_parser(name, help=help_text)
        a.add_argument("--remote", action="store_true", help="Check published asset metadata")
        a.add_argument("--json", action="store_true")
        if name == "clean":
            a.add_argument("--dry-run", action="store_true", required=True)
            a.add_argument("--verify", action="store_true", help="Re-download all layers and check remote pins")
        else:
            a.add_argument("--quick", action="store_true", help="Compare run paths only. Skip existing run hashes.")
    a = sub.add_parser("prepare", help="Build only the selected delta in working/ and save its local manifest")
    a.add_argument("--tag", required=True)
    a.add_argument("--run", action="append", default=[], help="Completed run ID, repeatable")
    a.add_argument("--paper", help="Registered path, e.g. papers/VenueA. Default: active manuscript")
    a.add_argument("--file", action="append", default=[],
                   help="One archive/inbox/ file, Word original or submission PDF, ZIP, TXT or Word, repeatable")
    a.add_argument("--pdf-version", action="append", default=[], help="Manuscript edition YYYYMMDDvN, repeatable")
    a.add_argument("--dry-run", action="store_true", help="No files written")
    a.add_argument("--list-files", action="store_true")
    a.add_argument("--rebuild", action="store_true", help="Recreate missing local parts using an existing manifest")
    a = sub.add_parser("verify", help="Validate all bytes without installing files")
    a.add_argument("--version", help="Include archives through this tag")
    a.add_argument("--stage", action="store_true", help="Validate only the selected local increment")
    a.add_argument("--cache", type=Path, help="Use a download cache. Default is a fresh download")
    a.add_argument("--offline", action="store_true", help="Only use --cache")
    a = sub.add_parser("publish", help="Preview publication of an already committed private increment")
    a.add_argument("--tag", required=True)
    a.add_argument("--apply", action="store_true", help="Create/resume and publish the private release")
    args = p.parse_args()
    cfg = s.config(ROOT)
    records = s.snapshots(ROOT, cfg)
    if args.command in ("status", "clean"):
        status(ROOT, cfg, records, args)
    elif args.command == "prepare":
        prepare(ROOT, cfg, records, args)
    elif args.command == "verify":
        chain = s.through(records, args.version)
        s.require(chain, "No archive manifests")
        if args.stage:
            s.require(not (args.cache or args.offline or chain[-1].get("legacy")), "Expected a local increment")
            s.verify_stage(ROOT, chain[-1])
            print("Local increment verified:", chain[-1]["tag"])
        else:
            s.require(not args.offline or args.cache, "Supply --cache for offline verification")
            with tempfile.TemporaryDirectory() as tmp:
                cache = args.cache.resolve() if args.cache else Path(tmp)
                s.safe_output(ROOT, cfg, cache)
                count = s.restore(ROOT, cfg, chain, cache, downloads(ROOT, cfg, args.offline), "assets", None)
            print("Entries verified:", count, "through", chain[-1]["tag"],
                  "(cache allowed)" if args.cache else "(fresh download)")
    else:
        s.require(records and records[-1]["tag"] == args.tag and not records[-1].get("legacy"),
                  "Only the latest prepared increment can be published")
        print(GitHub(ROOT, cfg).publish(records, args.apply))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError, KeyError, EOFError, tarfile.TarError,
            subprocess.SubprocessError) as exc:
        sys.exit(f"Archive stopped: {exc}")
