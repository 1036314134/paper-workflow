"""Record and recheck selected project inputs without capturing file contents."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path, PurePosixPath, PureWindowsPath
import re

ROLES = ("figure", "data", "script", "style_file", "source")
SCHEMA = "figure-sources/1"


def unique_fields(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate JSON field")
    return result


def local(root, label):
    if not isinstance(label, str) or not label:
        raise ValueError("A project-relative path is required")
    path = PurePosixPath(label.replace("\\", "/"))
    if (path.is_absolute() or PureWindowsPath(label).anchor or ":" in label
            or not path.parts or ".." in path.parts):
        raise ValueError("Use project-relative names without parent references or drives")
    cursor = root
    for part in path.parts:
        cursor = cursor / part
        if cursor.is_symlink() or getattr(cursor, "is_junction", lambda: False)():
            raise ValueError("Links inside the project are not supported")
    if not cursor.resolve().is_relative_to(root):
        raise ValueError("Path escapes project")
    return cursor


def digest(path):
    if not path.is_file():
        raise ValueError("Input must be a regular file")
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def validate(doc):
    keys = {"schema", "files", "style", "version", "run"}
    if not isinstance(doc, dict) or set(doc) != keys or doc["schema"] != SCHEMA:
        raise ValueError("Unknown source record")
    for k in ("style", "version", "run"):
        if doc[k] is not None and (not isinstance(doc[k], str)
                or not re.fullmatch(r"[\w.@+ -]{1,96}", doc[k]) or not doc[k].strip()):
            raise ValueError("Use short identifiers for style, version and run")
    if doc["version"] and not doc["style"]:
        raise ValueError("Style version needs a style identifier")
    entries = doc["files"]
    if not isinstance(entries, list) or not entries:
        raise ValueError("Empty source record")
    seen = set()
    for row in entries:
        if (not isinstance(row, dict) or set(row) != {"role", "path", "sha256"}
                or row["role"] not in ROLES or not isinstance(row["path"], str)
                or not isinstance(row["sha256"], str) or not re.fullmatch("[a-f0-9]{64}", row["sha256"])
                or (row["role"], row["path"]) in seen):
            raise ValueError("Malformed or duplicate file entry")
        seen.add((row["role"], row["path"]))
    if not any(r == "figure" for r, _ in seen):
        raise ValueError("No figure recorded")


def record(args):
    root = args.root.resolve(strict=True)
    target = local(root, args.manifest)
    rows = []
    for role in ROLES:
        for name in getattr(args, role) or []:
            file = local(root, name)
            rows.append(dict(role=role, path=file.relative_to(root).as_posix(), sha256=digest(file)))
    doc = dict(schema=SCHEMA, style=args.style, version=args.version, run=args.run, files=rows)
    validate(doc)
    with target.open("x", encoding="utf-8") as stream:
        json.dump(doc, stream, ensure_ascii=False, indent=2)
        stream.write("\n")
    return doc


def verify(args):
    root = args.root.resolve(strict=True)
    target = local(root, args.manifest)
    if not target.is_file():
        raise ValueError("No local record found")
    doc = json.loads(target.read_text(encoding="utf-8-sig"), object_pairs_hook=unique_fields)
    validate(doc)
    changes = []
    for row in doc["files"]:
        file = local(root, row["path"])
        if not file.exists():
            changes.append(dict(path=row["path"], state="missing"))
        elif digest(file) != row["sha256"]:
            changes.append(dict(path=row["path"], state="changed"))
    return dict(count=len(doc["files"]), changes=changes, style=doc["style"],
                version=doc["version"], run=doc["run"])
