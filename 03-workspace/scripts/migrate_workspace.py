"""Plan, materialize or check an isolated copy of an old study. Never alter the source."""
import argparse
import ast
import io
import json
import os
from pathlib import Path, PurePosixPath
import posixpath
import re
import sys

import audit_workspace_layout as audit
import init_workspace as init
import maintenance
import paper_pdfs
import submissions
from paper_rules import STAGE, ROUND, local_poster
from recovery import snapshots as s


def absolute(path):
    path = Path(os.path.abspath(path))
    for item in (*reversed(path.parents), path):
        s.ordinary(item)
    s.require(path.resolve() == path and ".git" not in {p.casefold() for p in path.parts},
              f"Choose an ordinary path outside Git metadata: {path}")
    return path


def inspect_tree(root):
    """Include ignored files and nested checkouts. Git metadata stays at its owner."""
    s.require(root.is_dir(), f"Missing directory: {root}")
    files, repositories, directories = {}, [], []
    for base, dirs, names in os.walk(root, onerror=audit.walk_error):
        folder = Path(base)
        if folder != root:
            directories.append(folder.relative_to(root).as_posix())
        file_names = set(names)
        for name in sorted(dirs + names):
            path = s.ordinary(folder / name)
            if name.casefold() == ".git":
                if name in dirs:
                    dirs.remove(name)
                else:
                    s.require(path.stat().st_size <= 4096, f"Invalid Git pointer: {path}")
                    line = path.read_text(encoding="utf-8").strip()
                    s.require(line.startswith("gitdir: ") and (folder / line[8:]).resolve().is_relative_to(root),
                              f"External Git directory needs an independent history review: {folder}")
                repositories.append(folder)
            elif name in file_names:
                rel = s.relative(path.relative_to(root).as_posix())
                files[rel] = s.sha(path)
    history = []
    for repo in sorted(repositories):
        info = audit.inventory(repo, root)
        s.require(Path(info["toplevel"]).resolve() == repo, f"Unexpected Git root: {repo}")
        info.pop("remotes")  # Do not put credentials or private remote URLs in a reusable plan.
        info["remote_names"] = audit.stdout(audit.git(repo, "remote")).splitlines()
        info["head"] = audit.stdout(audit.git(repo, "rev-parse", "--verify", "--quiet", "HEAD"), (0, 1)).strip()
        info["refs"] = audit.stdout(audit.git(repo, "for-each-ref", "--format=%(objectname) %(refname)")).splitlines()
        index = audit.index_dir(repo) / "index"
        info["index_sha256"] = s.sha(s.ordinary(index)) if index.exists() else None
        history.append(info)
    return {"files": dict(sorted(files.items())), "repositories": history, "directories": sorted(directories)}


def configuration(spec):
    allowed = {"repository", "repository_id", "code", "code_url", "paper", "papers", "map",
               "duplicates", "rewrite", "retain_local", "keep_runs"}
    s.require(not set(spec) - allowed, f"Unknown fields: {sorted(set(spec) - allowed)}")
    active = spec["paper"]
    cfg = init.configuration(spec["repository"], spec["code"], spec["code_url"], active,
                             spec["papers"][active]["pdf_prefix"], spec.get("repository_id"))
    papers, roots = {}, {}
    for dest, item in spec["papers"].items():
        s.require(re.fullmatch(r"papers/[^/]+", dest), f"Expected papers/<venue>: {dest}")
        s.identifier(dest.split("/")[1])
        s.require(set(item) <= {"from", "pdf_prefix", "source", "status", "keep_word", "rounds", "submissions"},
                  f"Unknown manuscript field in {dest}")
        old = item.get("from", dest)
        prefix = "" if old == "." else s.relative(old) + "/"
        s.require(all(s.key(prefix) != s.key(other) for other in roots), f"Duplicate manuscript root: {old}")
        roots[prefix] = dest
        papers[dest] = dict(pdf_prefix=s.identifier(item["pdf_prefix"]), source=item.get("source", ""),
                            status=item.get("status", "draft" if dest == active else "closed"))
    cfg["papers"] = papers
    s.paper_registry(cfg)
    cfg["keep_runs"] = [s.identifier(run) for run in spec.get("keep_runs", [])]
    return cfg, roots


def expand(mappings, files):
    """A more specific mapping takes precedence over a directory rule."""
    result = {}
    for key, dest in sorted(mappings.items(), key=lambda kv: len(kv[0])):
        folder = key.endswith("/")
        s.require(folder == dest.endswith("/"), f"Use matching trailing slashes: {key}")
        s.relative(key[:-1] if folder else key)
        s.relative(dest[:-1] if folder else dest)
        matches = [k for k in files if k.startswith(key)] if folder else [key] if key in files else []
        s.require(matches, f"Mapping matches no file: {key}")
        for k in matches:
            result[k] = dest + k[len(key):]
    return result


def paper_file(rel):
    if rel in {"main.tex", "main_zh.tex"} or re.fullmatch(r"[^/]+\.(?:bib|cls|bst|sty)", rel):
        return True
    if local_poster(rel) and rel.startswith("poster/exports/"):
        return True
    if rel.startswith(("review/", "supplement/", "figures/", "submissions/", "poster/")):
        if audit.allowed_in_paper_repo(rel, {rel}):
            return True
        return bool(re.fullmatch(rf"submissions/{STAGE}/[^/]+\.(?i:pdf|zip|docx?|txt)", rel))
    return bool(re.fullmatch(r"(?:backups/)?[^/]+\.(?:pdf|doc[xm]?)", rel, re.I))


def common_file(rel):
    return bool(re.fullmatch(r"experiments/runs/[^/]+/.+|experiments/derived/.+\.(?:jsonl?|csv)"
                             r"|docs/[^/]+\.md|scripts/(?:papers|recovery)/[^/]+\.py"
                             r"|tests/test_[^/]+\.py|archive/paper/[^/]+\.(?:json|md)"
                             r"|archive/README\.zh-CN\.md|archive/paper/working/[^/]+\.json"
                             r"|archive/snapshots/[^/]+\.json\.gz", rel))


def validate_target(name, dst, cfg):
    s.relative(dst)
    parts = dst.split("/")
    s.require(not any(p.casefold() in {"legacy", "misc", "unknown", "待整理", "backup_old"}
                      for p in parts[:-1]), f"Choose a meaningful destination: {dst}")
    for path in (name, dst):
        s.require(not re.search(r"(?i)(?:^|/)(?:\.env(?:\..*)?|id_rsa|id_ed25519|.*\.(?:local\.\w+|pem|key))$", path),
                  f"Private machine file: {path}")
    if parts[0] == cfg["code"] and len(parts) > 1:
        s.require(not audit.forbidden("/".join(parts[1:]), False) and
                  PurePosixPath(dst).suffix.lower() not in paper_pdfs.WORD_EXTENSIONS,
                  f"Private asset in code tree: {dst}")
    elif parts[0] == "papers" and len(parts) > 2:
        s.require("/".join(parts[:2]) in cfg["papers"] and paper_file("/".join(parts[2:])),
                  f"Unsupported manuscript asset: {dst}")
    else:
        s.require(common_file(dst) or re.fullmatch(r"archive/inbox/[^/]+/.+", dst),
                  f"Unknown or unclassified destination: {dst}")


def classify(source, files, spec, cfg, roots):
    explicit = spec.get("map", {})
    targets = expand(explicit, files)
    duplicates, retained = spec.get("duplicates", {}), spec.get("retain_local", {})
    for name, keep in duplicates.items():
        s.require(name not in explicit and keep not in duplicates and keep not in retained
                  and name in files and files[name] == files.get(keep), f"Not a verified duplicate: {name}")
        targets.pop(name, None)
    for name, reason in retained.items():
        s.require(name not in explicit and name not in duplicates and name in files
                  and files[name] == reason["sha256"] and reason["reason"].strip(),
                  f"Check source-only file and rationale: {name}")
        targets.pop(name, None)
    remaining = files.keys() - targets.keys() - duplicates.keys() - retained.keys()
    for prefix, dest in sorted(roots.items(), key=lambda kv: -len(kv[0])):
        directory = source / prefix
        s.require(directory.is_dir(), f"Missing manuscript directory: {prefix or '.'}")
        candidates = {name for name in remaining if name.startswith(prefix)}
        item = spec["papers"][dest]
        pdf = item["pdf_prefix"]
        if any(re.fullmatch(r"[^/]+\.(?:pdf|doc[xm]?)", name[len(prefix):], re.I) for name in candidates):
            docs = paper_pdfs.document_plan(directory, pdf, item.get("keep_word"),
                                            candidates={name[len(prefix):] for name in candidates})
            for name in docs["current"] + ([docs["word"]] if docs["word"] else []):
                if prefix + name in candidates:
                    targets[prefix + name] = dest + "/" + name
            for move in docs["moves"]:
                if prefix + move["source"] in candidates:
                    targets[prefix + move["source"]] = dest + "/" + move["target"]
        for name in candidates - targets.keys():
            rel = name[len(prefix):]
            if rel.startswith("working/manuscript_backups/"):
                rel = "backups/" + rel.split("/")[-1]
            if paper_file(rel) and not re.fullmatch(r"[^/]+\.(?:pdf|doc[xm]?)", rel, re.I):
                targets[name] = dest + "/" + rel
        remaining -= targets.keys()
    for name in remaining:
        if common_file(name):
            targets[name] = name
    for name, dst in targets.items():
        validate_target(name, dst, cfg)
        if dst.startswith("papers/"):
            s.require(files[name] != s.digest(b"") and not PurePosixPath(dst).name.startswith(("~$", ".~lock.")),
                      f"Empty or temporary manuscript file: {name}")
        if dst.startswith("archive/snapshots/"):
            s.require(name == dst, "Snapshot names and parents cannot be rewritten")
        if dst.startswith("experiments/runs/"):
            s.identifier(dst.split("/")[2])
    return dict(sorted(targets.items())), sorted(remaining - targets.keys())


def rewrite_content(path, rules):
    text = path.read_bytes().decode("utf-8")
    for old, new in rules.items():
        s.require(old and old in text and new and old != new, f"Unused or invalid rewrite in {path}: {old!r}")
        text = text.replace(old, new)
    return text


def check_references(root, name, dst, text, files, targets):
    """Catch static path literals, including those relative to a moved manuscript."""
    base = root.as_posix().casefold()
    flat = text.replace("\\\\", "/").replace("\\", "/").casefold()
    s.require(base + "/" not in flat, f"Old absolute path in {name}")
    if dst.endswith(".py"):
        ast.parse(text.lstrip("\ufeff"), filename=dst)
    for match in re.finditer(r"""["'{\x60]([^"'\r\n{}\x60]{1,500})["'}\x60]""", text):
        rel = match[1].replace("\\", "/")
        if "/" not in rel or "://" in rel:
            continue
        for a, b in (("", ""), (posixpath.dirname(name), posixpath.dirname(dst))):
            old = posixpath.normpath(posixpath.join(a, rel))
            new = posixpath.normpath(posixpath.join(b, rel))
            if old in files and new not in targets:
                raise ValueError(f"Stale path in {name}: {rel}")
    if dst.endswith(".tex"):
        text = re.sub(r"(?<!\\)%[^\n]*", "", text)
        for kind, rel in re.findall(r"\\(includegraphics|input|include|bibliography)\*?\s*"
                                    r"(?:\[[^\]]*\]\s*)?\{([^{}\\,#$]+)\}", text):
            resolved = posixpath.normpath(posixpath.join(posixpath.dirname(dst), rel.strip()))
            exts = {"includegraphics": (".eps", ".pdf", ".png", ".jpg"), "bibliography": (".bib",)}
            s.require(any(resolved + ext in targets for ext in ("", *exts.get(kind, (".tex",)))),
                      f"Unresolved TeX dependency in {name}: {rel}")


def add_records(source, spec, paths, templates, outputs):
    """Fill gaps only when the spec supplies the actual editions and dates."""
    inverse = {dst: name for name, dst in paths.items()}
    for venue, item in spec["papers"].items():
        review, sent = venue + "/review/", venue + "/submissions/"
        rounds = {d[len(review):].split("/")[0] for d in paths.values() if d.startswith(review)}
        rounds.update(item.get("rounds", {}))
        s.require(sorted(rounds) == [f"round-{i:02d}" for i in range(1, len(rounds)+1)],
                  f"Nonconsecutive rounds: {venue}")
        records = {}
        for stage in sorted(rounds):
            s.require(re.fullmatch(ROUND, stage), f"Invalid review round: {stage}")
            path = review + stage + "/round.json"
            supplied = item.get("rounds", {}).get(stage)
            if path in inverse:
                s.require(supplied is None, f"Use the existing {path}")
                record = read_spec(s.local(source, inverse[path]))
            else:
                s.require(supplied and set(supplied) <= {"sent", "revised"} and supplied.get("sent"),
                          f"Supply reviewed edition for {venue}/{stage}")
                record = dict(round=stage, **supplied)
                templates[path] = submissions.encoded(record)
            submissions.validate_round(record, stage)
            records[stage] = record
        stages = {d[len(sent):].split("/")[0] for d in paths.values() if d.startswith(sent)}
        stages.update(item.get("submissions", {}))
        for stage in sorted(stages):
            prefix = sent + stage + "/"
            path = prefix + "submission.md"
            supplied = item.get("submissions", {}).get(stage)
            if path in inverse:
                s.require(supplied is None, f"Use the existing {path}")
                continue
            s.require(supplied and set(supplied) == {"version", "date"}, f"Supply edition and date for {path}")
            if stage.startswith("round-"):
                record = records.get(stage)
                s.require(record and (record.get("revised") or record["sent"]) == supplied["version"],
                          f"Missing or inconsistent review for {path}")
            hashes = {d[len(prefix):]: outputs[d] for d in paths.values() if d.startswith(prefix)}
            templates[path] = submissions.receipt(venue, stage, supplied["version"], supplied["date"], hashes)


def plan(source, target, spec):
    source, target = absolute(source), absolute(target)
    s.require(not target.is_relative_to(source) and not source.is_relative_to(target),
              "Source and destination must be independent")
    s.require(target.parent.is_dir(), "Create the parent of the destination first")
    cfg, roots = configuration(spec)
    # Build the same scaffold in memory for both a fresh copy and a subsequent exact comparison.
    probe = target if not target.exists() else target / ".migration-preview"
    s.require(not os.path.lexists(probe), f"Unexpected preview path in destination: {probe}")
    dirs, templates = init.plan(probe, cfg)
    inventory = inspect_tree(source)
    files = inventory["files"]
    paths, unknown = classify(source, files, spec, cfg, roots)
    changes = spec.get("rewrite", {})
    s.require(changes.keys() <= paths.keys(), "Only mapped files may be rewritten")
    outputs = {k: s.digest(data) for k, data in templates.items()}
    seen = {s.key(p) for p in outputs}
    for name, dst in paths.items():
        s.require(s.key(dst) not in seen, f"Destination collision: {dst}")
        seen.add(s.key(dst))
        outputs[dst] = files[name]
    spelled = {}
    for name in [*dirs, *outputs]:
        for ancestor in PurePosixPath(name).parents:
            key = s.key(ancestor.as_posix())
            s.require(key not in seen and spelled.setdefault(key, ancestor) == ancestor,
                      f"File or directory aliases another path: {name}")
    if not unknown:
        add_records(source, spec, paths, templates, outputs)
        if any(p.startswith("archive/snapshots/") for p in paths.values()):
            s.snapshots(source, cfg)
        figures = set()
        for venue, item in cfg["papers"].items():
            s.require(f"{venue}/main.tex" in outputs, f"Missing manuscript source: {venue}/main.tex")
            docs = [p[len(venue)+1:] for p in outputs if p.startswith(venue + "/") and p.count("/") == 2]
            pdfs = sorted(p for p in docs if p.lower().endswith(".pdf"))
            if pdfs:
                m = audit.MANUSCRIPT_PDF.fullmatch(pdfs[0])
                s.require(audit.valid_pdf_edition(pdfs) and m and m["prefix"] == item["pdf_prefix"] and m["number"],
                          f"Expected one versioned manuscript PDF or matching pair: {venue}")
                s.edition_id(m["date"] + "v" + m["number"])
            s.require(sum(PurePosixPath(p).suffix.lower() in paper_pdfs.WORD_EXTENSIONS for p in docs) <= 1,
                      f"Select one current Word document: {venue}")
        for name, dst in paths.items():
            editable = (not dst.startswith(("archive/", "experiments/")) and "/submissions/" not in dst
                        and not dst.endswith("/round.json")
                        and PurePosixPath(dst).suffix in {".py", ".md", ".tex", ".yaml", ".yml", ".json", ".toml"})
            s.require(editable or name not in changes, f"Preserve original bytes: {name}")
            if editable:
                text = rewrite_content(s.local(source, name), changes.get(name, {}))
                check_references(source, name, dst, text, files, outputs)
                if dst.startswith("papers/") and dst.endswith(".tex"):
                    figures.update(posixpath.join(posixpath.dirname(dst), fig)
                                   for fig in audit.referenced_pdf_figures([text]))
                if name in changes:
                    outputs[dst] = s.digest(text.encode("utf-8"))
        supplied = {k for k in outputs if k.startswith("papers/") and "/figures/" in k
                    and "/poster/exports/" not in k and k.lower().endswith(".pdf")}
        s.require(supplied == figures, f"Check literal PDF figure references: {sorted(supplied ^ figures)}")
        for name in sorted(figures):
            s.require(not re.search(r"[\[\]*?]", name), f"Expected literal PDF figure name: {name}")
            templates[".gitignore"] += f"!/{name}\n".encode()
        outputs.update({k: s.digest(data) for k, data in templates.items()})
    result = dict(source=str(source), target=str(target), inventory=inventory, mapping=paths, outputs=outputs,
                  unknown=unknown, duplicates=spec.get("duplicates", {}), retain_local=spec.get("retain_local", {}))
    result["fingerprint"] = s.digest(s.canonical(result))
    return result, dirs, templates


def migrate(source, target, spec, *, apply=False, verify=False, expect=None):
    report, dirs, templates = plan(source, target, spec)
    source, target = Path(report["source"]), Path(report["target"])
    s.require(not expect or expect == report["fingerprint"], "Preview no longer matches. Inspect again.")
    if report["unknown"]:
        return dict(report, status="blocked")
    if not apply and not verify:
        return dict(report, status="preview")
    written = False
    if apply and not target.exists():
        target.mkdir()
        written = True
        for folder in dirs:
            s.local(target, folder).mkdir(parents=True, exist_ok=True)
        for rel, data in templates.items():
            s.install(s.local(target, rel), io.BytesIO(data), report["outputs"][rel])
        for name, dst in report["mapping"].items():
            source_file = s.local(source, name)
            rules = spec.get("rewrite", {}).get(name)
            reader = io.BytesIO(rewrite_content(source_file, rules).encode("utf-8")) if rules else source_file.open("rb")
            with reader:
                s.install(s.local(target, dst), reader, report["outputs"][dst])
    actual = inspect_tree(target)
    expected = report["outputs"]
    changes = sorted(k for k in actual["files"].keys() | expected.keys() if actual["files"].get(k) != expected.get(k))
    allowed_dirs = {str(p) for d in [*dirs, *expected] for p in PurePosixPath(d).parents} | set(dirs)
    extra = sorted(set(actual["directories"]) - allowed_dirs)
    missing = sorted(set(dirs) - set(actual["directories"]))
    s.require(not (actual["repositories"] or changes or extra or missing),
              f"Target differs from isolated copy. Files: {changes}, extra: {extra}, missing: {missing}, "
              f"Git roots: {[r['path'] for r in actual['repositories']]}")
    checked = maintenance.inspect(submissions.Plan(target), require_originals=True)
    s.require(checked["status"] == "pass", f"Layout issues: {checked['issues']}")
    if written:
        s.require(inspect_tree(source) == report["inventory"], "Source changed while migrating. Preserve both copies.")
    return dict(report, status="copied" if written else "verified", git_history_copied=False,
                functional_validation=False, deleted=0, local_audit=checked)


def read_spec(path):
    def unique(pairs):
        s.require(len(pairs) == len(dict(pairs)), "Duplicate JSON key")
        return dict(pairs)
    return json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=unique)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--source", required=True, type=Path)
    p.add_argument("--target", type=Path, help="Fresh isolated directory outside all checkouts")
    p.add_argument("--spec", type=Path, help="External mapping JSON")
    p.add_argument("--expect", help="Require an exact preview fingerprint")
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--inspect", action="store_true", help="Inventory source only")
    mode.add_argument("--apply", action="store_true", help="Copy to a new target or verify an exact prior copy")
    mode.add_argument("--verify", action="store_true", help="Compare all files without writing")
    args = p.parse_args(argv)
    try:
        source = absolute(args.source)
        if args.inspect:
            result = dict(inspect_tree(source), status="inventory")
        else:
            s.require(args.target and args.spec, "Provide --target and --spec")
            target, spec = absolute(args.target), absolute(args.spec)
            s.require(not spec.is_relative_to(source) and not spec.is_relative_to(target),
                      "Keep the migration spec outside both trees")
            result = migrate(source, target, read_spec(spec), apply=args.apply, verify=args.verify, expect=args.expect)
    except (OSError, ValueError, TypeError, KeyError, AttributeError, SyntaxError, audit.AuditError) as exc:
        result = dict(status="blocked", reason=str(exc))
    print(json.dumps(result, ensure_ascii=True, indent=2))
    return 2 if result["status"] == "blocked" else 0


if __name__ == "__main__":
    sys.exit(main())
