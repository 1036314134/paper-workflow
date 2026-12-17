#!/usr/bin/env python3
"""Build a reviewed supplementary ZIP from Git objects or selected worktree files."""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
from typing import BinaryIO, Iterator
import zipfile
from dataclasses import dataclass


CHUNK_SIZE = 1024 * 1024
ZIP_DATE = (1980, 1, 1, 0, 0, 0)


class PackagingError(Exception):
    """An input or validation error that must prevent publication."""


@dataclass
class Entry:
    path: str
    mode: str
    oid: str | None = None
    size: int = 0
    local: Path | None = None
    signature: tuple[int, int, int, int] | None = None


def positive_int(value: str) -> int:
    try:
        result = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("must be a positive integer in bytes") from exc
    if result <= 0:
        raise argparse.ArgumentTypeError("must be a positive integer in bytes")
    return result


def relative_path(value: str, label: str) -> str:
    if not value or "\\" in value or ":" in value or "\x00" in value:
        raise PackagingError(f"{label} must be a safe relative POSIX path: {value!r}")
    parts = value.split("/")
    if any(part in ("", ".", "..") or part.casefold() == ".git" for part in parts):
        raise PackagingError(f"{label} contains an unsafe path component: {value!r}")
    return value


def decode_path(raw: bytes) -> str:
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise PackagingError("Git contains a filename that is not valid UTF-8") from exc


class Git:
    def __init__(self, repo: Path):
        self.repo = repo
        self.env = os.environ.copy()
        self.env.update(
            GIT_OPTIONAL_LOCKS="0", GIT_TERMINAL_PROMPT="0", GIT_NO_LAZY_FETCH="1"
        )

    def command(self, *args: str) -> list[str]:
        return ["git", "--no-optional-locks", "-C", str(self.repo), *args]

    def run(self, *args: str, data: bytes | None = None, allow_no_match: bool = False) -> bytes:
        result = subprocess.run(
            self.command(*args), input=data, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, env=self.env, check=False,
        )
        allowed = (0, 1) if allow_no_match else (0,)
        if result.returncode not in allowed:
            detail = result.stderr.decode("utf-8", errors="replace").strip()
            raise PackagingError(f"Git command failed: {detail or result.returncode}")
        return result.stdout

    def ignored(self, paths: list[str]) -> list[str]:
        if not paths:
            return []
        raw = self.run(
            "check-ignore", "--no-index", "--stdin", "-z",
            data=b"".join(path.encode("utf-8") + b"\0" for path in paths),
            allow_no_match=True,
        )
        return [decode_path(path) for path in raw.split(b"\0") if path]


def commit_entries(git: Git, ref: str) -> list[Entry]:
    commit = git.run("rev-parse", "--verify", "--end-of-options", ref + "^{commit}")
    commit_id = commit.decode("ascii").strip()
    records = git.run("ls-tree", "-r", "-z", "--full-tree", "--long", commit_id, "--")
    entries = []
    for record in records.split(b"\0"):
        if not record:
            continue
        header, raw_path = record.split(b"\t", 1)
        mode, kind, oid, size = header.split()
        entries.append(Entry(
            path=decode_path(raw_path), mode=mode.decode("ascii"),
            oid=oid.decode("ascii"), size=int(size) if kind == b"blob" else 0,
        ))
    return entries


def worktree_entries(git: Git) -> list[Entry]:
    entries = []
    for record in git.run("ls-files", "--stage", "-z").split(b"\0"):
        if not record:
            continue
        header, raw_path = record.split(b"\t", 1)
        mode, _oid, stage = header.split()
        path = decode_path(raw_path)
        if stage != b"0":
            raise PackagingError(f"The index contains an unresolved conflict: {path!r}")
        entries.append(Entry(path=path, mode=mode.decode("ascii")))
    return entries


def signature(metadata: os.stat_result) -> tuple[int, int, int, int]:
    return metadata.st_dev, metadata.st_ino, metadata.st_size, metadata.st_mtime_ns


def inspect_local(path: Path, repo: Path | None = None) -> tuple[Path, os.stat_result]:
    if repo is not None:
        current = repo
        for part in path.relative_to(repo).parts:
            current = current / part
            if current.is_symlink():
                raise PackagingError(f"Worktree symlinks are not supported: {path}")
    elif path.is_symlink():
        raise PackagingError(f"Overlay must be a regular file, not a symlink: {path}")
    try:
        resolved = path.resolve(strict=True)
    except FileNotFoundError as exc:
        raise PackagingError(f"Selected file does not exist: {path}") from exc
    if repo is not None and not resolved.is_relative_to(repo):
        raise PackagingError(f"Selected file resolves outside the repository: {path}")
    metadata = resolved.stat()
    if not stat.S_ISREG(metadata.st_mode):
        raise PackagingError(f"Selected path is not a regular file: {path}")
    return resolved, metadata


def set_local(entry: Entry, path: Path, repo: Path | None = None) -> None:
    _resolved, metadata = inspect_local(path, repo)
    entry.local = path
    entry.size = metadata.st_size
    entry.signature = signature(metadata)


def select_entries(args: argparse.Namespace, git: Git) -> list[Entry]:
    if args.source == "commit":
        entries = commit_entries(git, args.ref or "HEAD")
    else:
        entries = worktree_entries(git)
    selected = {entry.path: entry for entry in entries}
    for path in args.include_file:
        path = relative_path(path, "--include-file")
        selected.setdefault(path, Entry(path=path, mode="100644"))
    excluded = [relative_path(path.rstrip("/"), "--exclude-prefix") for path in args.exclude_prefix]
    selected = {
        path: entry for path, entry in selected.items()
        if not any(path == item or path.startswith(item + "/") for item in excluded)
    }
    for path, entry in selected.items():
        relative_path(path, "Selected filename")
        if entry.mode not in ("100644", "100755"):
            raise PackagingError(f"Symlinks, submodules, or unsupported Git modes: {path!r} ({entry.mode})")
    if args.source == "worktree":
        ignored = git.ignored(list(selected))
        if ignored:
            preview = ", ".join(repr(path) for path in ignored[:10])
            raise PackagingError(f"Selected files match ignore rules; adjust the selection or index: {preview}")
        for entry in selected.values():
            set_local(entry, git.repo / entry.path, git.repo)
    overlaid = set()
    for value in args.overlay:
        path, separator, source = value.partition("=")
        if not separator or not source:
            raise PackagingError("--overlay must have the form PATH=FILE")
        path = relative_path(path, "Overlay target")
        if path not in selected:
            raise PackagingError(f"Overlay target is not a selected file: {path!r}")
        if path in overlaid:
            raise PackagingError(f"Duplicate overlay target: {path!r}")
        set_local(selected[path], Path(source).expanduser().absolute())
        overlaid.add(path)
    if not selected:
        raise PackagingError("No files remain in the selected release")
    return [selected[path] for path in sorted(selected)]


class BlobReader:
    """Read exact blob bytes without checkout filters or worktree access."""

    def __init__(self, git: Git):
        self.process = subprocess.Popen(
            git.command("cat-file", "--batch"), stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=git.env,
        )

    def __enter__(self) -> BlobReader:
        return self

    def chunks(self, entry: Entry) -> Iterator[bytes]:
        process = self.process
        assert process.stdin is not None and process.stdout is not None
        assert entry.oid is not None
        process.stdin.write(entry.oid.encode("ascii") + b"\n")
        process.stdin.flush()
        header = process.stdout.readline(256).strip().split()
        expected = [entry.oid.encode("ascii"), b"blob", str(entry.size).encode("ascii")]
        if header != expected:
            raise PackagingError(f"Cannot read the expected Git blob for {entry.path!r}")
        remaining = entry.size
        while remaining:
            chunk = process.stdout.read(min(CHUNK_SIZE, remaining))
            if not chunk:
                raise PackagingError(f"Git returned a truncated blob for {entry.path!r}")
            remaining -= len(chunk)
            yield chunk
        if process.stdout.read(1) != b"\n":
            raise PackagingError(f"Invalid Git blob boundary for {entry.path!r}")

    def __exit__(self, exc_type, exc_value, traceback) -> None:
        process = self.process
        if exc_type is not None:
            process.kill()
        if process.stdin is not None:
            try:
                process.stdin.close()
            except BrokenPipeError:
                pass
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
            if exc_type is None:
                raise PackagingError("Git blob reader did not terminate")
        finally:
            if process.stdout is not None:
                process.stdout.close()
            if process.stderr is not None:
                process.stderr.close()
        if exc_type is None and process.returncode:
            raise PackagingError("Git blob reader failed")


def local_chunks(entry: Entry, repo: Path) -> Iterator[bytes]:
    assert entry.local is not None
    boundary = repo if entry.local.is_relative_to(repo) else None
    _resolved, metadata = inspect_local(entry.local, boundary)
    if signature(metadata) != entry.signature:
        raise PackagingError(f"Selected file changed before packaging: {entry.path!r}")
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
    with os.fdopen(os.open(entry.local, flags), "rb") as source:
        opened = os.fstat(source.fileno())
        if not stat.S_ISREG(opened.st_mode) or signature(opened) != entry.signature:
            raise PackagingError(f"Selected file changed while opening: {entry.path!r}")
        while chunk := source.read(CHUNK_SIZE):
            yield chunk
        if signature(os.fstat(source.fileno())) != entry.signature:
            raise PackagingError(f"Selected file changed while reading: {entry.path!r}")


def stream_hash(source: BinaryIO) -> str:
    digest = hashlib.sha256()
    while chunk := source.read(CHUNK_SIZE):
        digest.update(chunk)
    return digest.hexdigest()


def check_limit(actual: int, limit: int | None, label: str) -> None:
    if limit is not None and actual >= limit:
        raise PackagingError(f"{label} must be below {limit} bytes; actual size is {actual} bytes")


def output_path(value: str | None, git: Git) -> Path | None:
    if value is None:
        return None
    candidate = Path(value).expanduser().absolute()
    if candidate.exists() or candidate.is_symlink():
        raise PackagingError(f"Output already exists; choose another path: {candidate}")
    output = candidate.resolve()
    if not output.parent.is_dir():
        raise PackagingError(f"Output directory does not exist: {output.parent}")
    if output.is_relative_to(git.repo):
        relative = relative_path(output.relative_to(git.repo).as_posix(), "Output path")
        if not git.ignored([relative]):
            raise PackagingError("An output inside the repository must match its ignore rules")
    return output


def write_archive(args: argparse.Namespace, git: Git, entries: list[Entry], output: Path) -> dict:
    descriptor, temporary_name = tempfile.mkstemp(prefix=".supplement-", suffix=".zip", dir=output.parent)
    os.close(descriptor)
    temporary = Path(temporary_name)
    expected: dict[str, tuple[int, str]] = {}
    try:
        reader_context = BlobReader(git) if any(entry.local is None for entry in entries) else contextlib.nullcontext()
        with reader_context as blobs:
            with zipfile.ZipFile(temporary, "w", compression=zipfile.ZIP_DEFLATED, allowZip64=False) as archive:
                archive.comment = b""
                for entry in entries:
                    name = args.prefix + "/" + entry.path
                    info = zipfile.ZipInfo(name, ZIP_DATE)
                    info.create_system = 0
                    info.external_attr = 0x20
                    info.comment = b""
                    info.extra = b""
                    info.compress_type = zipfile.ZIP_DEFLATED
                    info.file_size = entry.size
                    digest = hashlib.sha256()
                    size = 0
                    chunks = local_chunks(entry, git.repo) if entry.local is not None else blobs.chunks(entry)
                    with archive.open(info, "w") as destination:
                        for chunk in chunks:
                            destination.write(chunk)
                            digest.update(chunk)
                            size += len(chunk)
                    if size != entry.size:
                        raise PackagingError(f"Selected file size changed: {entry.path!r}")
                    expected[name] = (size, digest.hexdigest())
        raw_size = sum(size for size, _digest in expected.values())
        zip_size = temporary.stat().st_size
        check_limit(raw_size, args.max_unpacked_bytes, "Unpacked size")
        check_limit(zip_size, args.max_bytes, "ZIP size")
        with zipfile.ZipFile(temporary, "r") as archive:
            if archive.comment or archive.namelist() != list(expected):
                raise PackagingError("ZIP entries or archive metadata failed verification")
            for info in archive.infolist():
                if (info.extra or info.comment or info.create_system != 0
                        or info.date_time != ZIP_DATE or info.compress_type != zipfile.ZIP_DEFLATED):
                    raise PackagingError(f"Unexpected ZIP metadata: {info.filename!r}")
                size, digest = expected[info.filename]
                with archive.open(info) as source:
                    if info.file_size != size or stream_hash(source) != digest:
                        raise PackagingError(f"ZIP content verification failed: {info.filename!r}")
        with temporary.open("rb") as source:
            digest = stream_hash(source)
        # Same-directory linking publishes atomically and cannot replace an existing file.
        os.link(temporary, output)
        return {
            "source": args.source, "file_count": len(entries), "raw_size": raw_size,
            "zip_size": zip_size, "sha256": digest, "output": str(output),
        }
    finally:
        temporary.unlink(missing_ok=True)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", required=True, help="Repository directory")
    parser.add_argument("--source", required=True, choices=("commit", "worktree"))
    parser.add_argument("--ref", help="Commit reference (commit mode only; default: HEAD)")
    parser.add_argument("--output", help="New ZIP path in an existing directory")
    parser.add_argument("--prefix", default="Supplementary Material", help="Root directory inside the ZIP")
    parser.add_argument("--exclude-prefix", action="append", default=[], metavar="PATH")
    parser.add_argument("--include-file", action="append", default=[], metavar="PATH")
    parser.add_argument("--overlay", action="append", default=[], metavar="PATH=FILE")
    parser.add_argument("--max-bytes", type=positive_int, help="ZIP size must be strictly below this byte count")
    parser.add_argument("--max-unpacked-bytes", type=positive_int, help="Unpacked size must be strictly below this byte count")
    parser.add_argument("--dry-run", action="store_true", help="Report selection without creating a ZIP")
    args = parser.parse_args()
    if not args.dry_run and not args.output:
        parser.error("--output is required unless --dry-run is used")
    if args.source == "worktree" and args.ref is not None:
        parser.error("--ref is only valid with --source commit")
    if args.source == "commit" and args.include_file:
        parser.error("--include-file is only valid with --source worktree")
    return args


def main() -> int:
    args = parse_args()
    try:
        repo = Path(args.repo).expanduser().resolve(strict=True)
        initial_git = Git(repo)
        root = initial_git.run("rev-parse", "--show-toplevel").decode("utf-8").strip()
        if repo != Path(root).resolve(strict=True):
            raise PackagingError("Pass the code repository root; a subdirectory would select its enclosing tree")
        git = Git(repo)
        # Reject a research parent before processing any prefix exclusions or overlays.
        tracked = git.run("ls-files", "-z", "--", ".gitmodules", "papers", "paper", "manuscript", "archive")
        paths = [decode_path(path) for path in tracked.split(b"\0") if path]
        if ".gitmodules" in paths and any(
            p.casefold().startswith(("paper/", "papers/", "manuscript/", "archive/")) for p in paths
        ):
            raise PackagingError("Private research workspace selected; pass its code submodule instead")
        args.prefix = relative_path(args.prefix.rstrip("/"), "--prefix")
        entries = select_entries(args, git)
        raw_size = sum(entry.size for entry in entries)
        check_limit(raw_size, args.max_unpacked_bytes, "Unpacked size")
        output = output_path(args.output, git)
        if args.dry_run:
            top_level: dict[str, int] = {}
            for entry in entries:
                group = entry.path.split("/", 1)[0] if "/" in entry.path else "(root files)"
                top_level[group] = top_level.get(group, 0) + entry.size
            result = {
                "source": args.source, "file_count": len(entries), "raw_size": raw_size,
                "files": [{"path": entry.path, "size": entry.size} for entry in entries],
                "top_level_bytes": top_level,
            }
        else:
            assert output is not None
            result = write_archive(args, git, entries, output)
        print(json.dumps(result, ensure_ascii=True, indent=2))
        return 0
    except (PackagingError, OSError, RuntimeError, UnicodeError, zipfile.BadZipFile, zipfile.LargeZipFile) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("error: interrupted", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
