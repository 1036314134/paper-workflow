"""Guard one local manuscript commit. See references/paper-commit.md.

Prepare the intended changes independently under PLAN/expected. No command
writes the manuscript, clears a user's index, or contacts a remote.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

from paper_rules import registered_target
from audit_workspace_layout import (allowed_in_paper_repo, independent, is_paper_dir, linked,
                                    manuscript_issues, no_shared_index, private_code_repo,
                                    paper_pdf_references)


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def git(repo, *args, index=None, data=b"", accepted=(0,)):
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
    env.update(GIT_OPTIONAL_LOCKS="0", GIT_LITERAL_PATHSPECS="1",
               GIT_TERMINAL_PROMPT="0", GIT_NO_LAZY_FETCH="1", GIT_ALLOW_PROTOCOL="")
    if index is not None:
        env["GIT_INDEX_FILE"] = str(index)
    result = subprocess.run(
        ["git", "-C", str(repo), "-c", "core.fsmonitor=false", "-c", "maintenance.auto=false", *args],
        input=data, capture_output=True, env=env)
    require(result.returncode in accepted, result.stderr.decode("utf-8", "replace").strip()
            or f"git {args[0]} failed")
    return result.stdout.decode("utf-8")


def manuscript_root(repo):
    """Accept a standalone old paper or one ordinary manuscript folder in a private workspace."""
    require(repo.resolve(strict=True) == repo and not linked(repo), "unsafe manuscript directory")
    if os.path.lexists(repo / ".git"):
        require(independent(repo), "need an independent manuscript Git directory")
        require(not any(os.path.lexists(repo / marker) for marker in (".gitmodules", "src", "pyproject.toml"))
                and not git(repo, "rev-parse", "--show-superproject-working-tree").strip(),
                "select the manuscript directory, not a workspace or code repository")
        no_shared_index(repo)
        return repo
    root = Path(git(repo, "rev-parse", "--show-toplevel").strip()).resolve(strict=True)
    rel = repo.relative_to(root).as_posix()
    require(re.fullmatch(r"paper|papers/[^/]+|manuscript", rel, re.I) and is_paper_dir(repo, root),
            "expected paper/, papers/<venue>/ or manuscript/ in a private research repository")
    registered_target(root, repo, active=True)
    code = private_code_repo(root)
    require(repo != code and code not in repo.parents, "manuscripts cannot live in the code repository")
    return root


def identity(repo, plan):
    root = manuscript_root(repo)
    require(root != plan and root not in plan.parents, "plan must be outside the owning Git repository")
    for name in ("MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "rebase-apply",
                 "rebase-merge", "sequencer", "BISECT_START"):
        require(not (root / ".git" / name).exists(), f"Git operation in progress: {name}")
    branch = git(root, "symbolic-ref", "-q", "HEAD").strip()
    head = git(root, "rev-parse", "--verify", "--quiet", "HEAD", accepted=(0, 1)).strip()
    return {"repo": str(repo), "root": str(root), "branch": branch, "head": head}


def names(output):
    return set(filter(None, output.split("\0")))


def inspect(repo, root):
    # The index belongs to the entire workspace. Never replace an index with unrelated changes.
    records = names(git(root, "status", "--porcelain=v1", "--no-renames", "-z", "-uall",
                        "--ignore-submodules=none"))
    staged = sorted(s[3:] for s in records if s[:2] not in {"??", " M"})
    require(not staged, f"staging, deletion or unsupported changes: {staged}")
    tracked = names(git(root, "ls-files", "-v", "-z"))
    require(all(row.startswith("H ") for row in tracked), "hidden or unresolved index entries")
    prefix = "" if repo == root else repo.relative_to(root).as_posix() + "/"
    outside = sorted(s[3:] for s in records if not s[3:].startswith(prefix))
    require(not outside, f"changes outside manuscript: {outside}")
    return ({s[3 + len(prefix):] for s in records},
            {s[2 + len(prefix):] for s in tracked if s[2:].startswith(prefix)})


def safe_path(root, name):
    require(name and not any(c in name for c in "\\:\r\n\0")
            and all(s not in ("", ".", "..") for s in name.split("/"))
            and allowed_in_paper_repo(name, {name}), f"disallowed manuscript path: {name!r}")
    path = root / name
    require(path.resolve() == path and (not os.path.lexists(path)
            or (path.is_file() and not linked(path))), f"unsafe file or link: {name}")
    return path


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else None


def begin(repo, plan, paths):
    base = identity(repo, plan)
    root = Path(base["root"])
    require(not (root / ".git/index.lock").exists(), "index is busy")
    changed, tracked = inspect(repo, root)
    require(not changed, f"pre-existing changes or untracked files: {sorted(changed)}")
    require(len(set(p.casefold() for p in paths)) == len(paths), "duplicate path")
    initial = {}
    for name in paths:
        source = safe_path(repo, name)
        require(not source.exists() or name in tracked, f"existing untracked file: {name}")
        initial[name] = digest(source)
    plan.mkdir(exist_ok=False)
    for name, original in initial.items():
        target = plan / "expected" / name
        target.parent.mkdir(exist_ok=True, parents=True)
        if original is not None:
            target.write_bytes((repo / name).read_bytes())
            require(digest(target) == original, f"changed while reading: {name}")
    require(identity(repo, plan) == base and not inspect(repo, root)[0], "repository changed during begin")
    (plan / "baseline.json").write_text(json.dumps(
        {"base": base, "initial": initial}, indent=2, ensure_ascii=False), encoding="utf-8")
    return dict(status="ready", expected=str(plan / "expected"), **base)


def check(repo, plan, baseline):
    base = identity(repo, plan)
    require(base == baseline["base"], "manuscript, repository, branch or HEAD changed")
    changed, tracked = inspect(repo, Path(base["root"]))
    initial = baseline["initial"]
    extra = changed.difference(initial)
    require(not extra, f"changes outside this round: {sorted(extra)}")
    expected = {}
    for name, before in initial.items():
        intended = safe_path(plan / "expected", name)
        actual = safe_path(repo, name)
        after = digest(intended)
        require(after == digest(actual), f"worktree differs from independent draft: {name}")
        require(after is not None or before is None, f"removal needs separate review: {name}")
        if after != before:
            expected[name] = after
    require(set(expected) == changed, "changed paths differ from draft (ignored, mode-only or normalized)")
    require(not baseline.get("migration"), "legacy migration plan requires separate review")
    if expected and any(name.lower().endswith(".tex") for name in tracked | changed):
        ignored = names(git(repo, "ls-files", "-ci", "--exclude-standard", "-z"))
        issues = manuscript_issues(repo, tracked | changed, ignored.__contains__)
        require(not issues, ", ".join(issues))
    pdfs = paper_pdf_references(repo, tracked | changed)
    require(pdfs.issubset(tracked | changed), f"untracked PDF references: {sorted(pdfs - tracked - changed)}")
    for name in tracked | changed:
        require(allowed_in_paper_repo(name, pdfs), f"not a manuscript asset: {name}")
    return expected


def commit(repo, plan, baseline, expected, version):
    require(re.fullmatch(r"[0-9]{8}v[1-9][0-9]*", version), "expected YYYYMMDDvN")
    root = Path(baseline["base"]["root"])
    prefix = repo.relative_to(root)
    old = baseline["base"]["head"]
    if old:
        require(not git(root, "log", "-1", "--format=%H", "--grep=^" + version + "$"),
                f"version already used: {version}")
    # Never override or bypass custom hooks. A hook can alter the proposed tree,
    # publish a commit or change the message, so automatic isolation is uncertain.
    hooks = root / git(root, "rev-parse", "--git-path", "hooks").strip()
    for name in ("pre-commit", "prepare-commit-msg", "commit-msg", "post-commit",
                 "post-index-change", "reference-transaction"):
        require(not (hooks / name).is_file(), f"custom Git hook needs manual review: {name}")
    folder = root / ".git"
    lock = folder / "index.lock"
    # Reserve Git's real index lock. Stage only into a disposable private index.
    # In particular, missing author identity or a failed commit leaves no staged edits.
    with lock.open("xb"):
        pass
    try:
        with tempfile.TemporaryDirectory(dir=folder, prefix="paper-") as tmp:
            index = Path(tmp) / "index"
            git(root, "read-tree", old or "--empty", index=index)
            for name, sha in sorted(expected.items()):
                entry = (prefix / name).as_posix()
                require(sha is not None, f"removal needs separate review: {name}")
                raw = safe_path(plan / "expected", name).read_bytes()
                require(hashlib.sha256(raw).hexdigest() == sha, f"draft changed: {name}")
                blob = git(root, "hash-object", "-w", "--path=" + entry, "--stdin",
                           index=index, data=raw).strip()
                mode = git(root, "ls-files", "--stage", "-z", "--", entry, index=index)[:6] or "100644"
                require(mode in {"100644", "100755"}, f"non-regular file: {name}")
                git(root, "update-index", "--add", "--cacheinfo", mode, blob, entry, index=index)
            staged = names(git(root, "diff", "--cached", "--no-renames", "--name-only", "-z", index=index))
            require(staged == {(prefix / name).as_posix() for name in expected},
                    "candidate commit differs from approved paths")
            require(check(repo, plan, baseline) == expected, "changes during verification")
            git(root, "commit", "-m", version, index=index)
            # Git has advanced HEAD. If the OS prevents installing its matching
            # index, preserve the prepared index and surface the recovery path.
            try:
                os.replace(index, folder / "index")
            except OSError as exc:
                recovery = plan / "committed.index"
                try:
                    recovery.write_bytes(index.read_bytes())
                except OSError as backup:
                    raise ValueError(f"HEAD advanced. Inspect HEAD and the old index. "
                                     f"Index installation and backup failed: {exc}, {backup}") from backup
                raise ValueError(f"HEAD advanced, index installation failed. Inspect HEAD and {recovery}: {exc}") from exc
    finally:
        lock.unlink(missing_ok=True)
    return dict(status="committed", previous=old, head=git(root, "rev-parse", "HEAD").strip(),
                version=version, paths=sorted(expected))


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("action", choices=("begin", "check", "commit"))
    parser.add_argument("--repo", required=True, type=Path, help="manuscript directory, not the workspace root")
    parser.add_argument("--plan", required=True, type=Path)
    parser.add_argument("--paths", nargs="+")
    parser.add_argument("--version")
    args = parser.parse_args()
    if bool(args.paths) != (args.action == "begin") or bool(args.version) != (args.action == "commit"):
        parser.error("begin requires --paths, commit requires --version, check takes neither")
    repo = args.repo.absolute()
    plan = args.plan.resolve()
    if args.action == "begin":
        return begin(repo, plan, args.paths)
    baseline = json.loads((plan / "baseline.json").read_text(encoding="utf-8"))
    expected = check(repo, plan, baseline)
    if not expected:
        return dict(status="no_changes")
    if args.action == "check":
        return dict(status="checked", sha256=expected)
    return commit(repo, plan, baseline, expected, args.version)


if __name__ == "__main__":
    try:
        print(json.dumps(main(), ensure_ascii=True))
    except (OSError, RuntimeError, ValueError, KeyError, TypeError, AttributeError) as exc:
        print(json.dumps(dict(status="blocked", reason=str(exc)), ensure_ascii=True))
        sys.exit(2)
