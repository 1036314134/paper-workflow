"""Verify an authorized task's commit range and its existing upstream before and after push."""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys


def git(repo, *args):
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0", GIT_NO_LAZY_FETCH="1")
    result = subprocess.run(["git", "--no-replace-objects", "-C", str(repo), *args],
                            stdin=subprocess.DEVNULL, capture_output=True, env=env)
    if result.returncode:
        # Transport diagnostics can contain credential-bearing URLs.
        raise ValueError(f"git {args[0]} failed ({result.returncode}). Check repository and access.")
    return result.stdout.decode("utf-8").rstrip("\r\n")


def push_checked(repo, base, head, remote, branch, *, apply=False):
    repo = repo.resolve(strict=True)
    if any(key in os.environ for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR",
                                         "GIT_OBJECT_DIRECTORY", "GIT_INDEX_FILE")):
        raise ValueError("Use the repository's own worktree and Git metadata")
    if Path(git(repo, "rev-parse", "--show-toplevel")).resolve() != repo:
        raise ValueError("Specify the owning repository root")
    if not all(re.fullmatch(r"[a-f0-9]{40}(?:[a-f0-9]{24})?", sha) for sha in (base, head)):
        raise ValueError("Use full commit IDs")
    if base == head or git(repo, "rev-parse", "HEAD") != head:
        raise ValueError("Expected a new, reviewed HEAD")
    git(repo, "merge-base", "--is-ancestor", base, head)
    if git(repo, "rev-list", "--merges", f"{base}..{head}"):
        raise ValueError("Review merged history separately")
    if not remote or remote.startswith("-") or remote not in git(repo, "remote").splitlines():
        raise ValueError("Expected a configured remote")
    ref = "refs/heads/" + branch
    git(repo, "check-ref-format", ref)
    local = git(repo, "symbolic-ref", "HEAD")
    upstream = git(repo, "for-each-ref", "--format=%(upstream:remotename)%09%(upstream:remoteref)", local)
    if upstream != f"{remote}\t{ref}":
        raise ValueError("Target does not match the current branch's upstream")
    fetch = git(repo, "remote", "get-url", "--all", remote).splitlines()
    push = git(repo, "remote", "get-url", "--push", "--all", remote).splitlines()
    if len(push) != 1 or push != fetch:
        raise ValueError("Expected a single shared fetch and push URL")
    if git(repo, "config", "--bool", "--default=false", f"remote.{remote}.mirror") != "false":
        raise ValueError("Mirror remotes are not supported")

    def tip():
        rows = git(repo, "ls-remote", "--refs", remote, ref).splitlines()
        if len(rows) != 1 or rows[0].partition("\t")[2] != ref:
            raise ValueError("Missing or ambiguous upstream branch")
        return rows[0].partition("\t")[0]

    before = tip()
    if before == head:
        status = "already_pushed"
    elif before != base:
        raise ValueError("Upstream differs from task start. Check pending commits or remote changes.")
    elif not apply:
        status = "ready"
    else:
        # Pin the reviewed object, even if another process advances HEAD during transport.
        git(repo, "push", "--no-follow-tags", "--recurse-submodules=no", remote, f"{head}:{ref}")
        if tip() != head:
            raise ValueError("Push returned but upstream HEAD could not be confirmed")
        status = "pushed"
    return dict(status=status, remote=remote, branch=branch, base=base, head=head)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--repo", required=True, type=Path)
    for key in ("base", "head", "remote", "branch"):
        parser.add_argument("--" + key, required=True)
    parser.add_argument("--apply", action="store_true", help="Push only after authorization and review")
    try:
        print(json.dumps(push_checked(**vars(parser.parse_args()))))
    except (ValueError, OSError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
