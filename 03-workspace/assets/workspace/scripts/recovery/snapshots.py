"""Local inventory, immutable incremental releases and checked extraction. No Git writes."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import date, datetime
import gzip
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import tarfile
import tempfile
import unicodedata
import zipfile

CHUNK = 32 * 1024**2
RUNS = "experiments/runs/"
INBOX = "archive/inbox/"
EDITION = r"[0-9]{8}v[1-9][0-9]*"
ID = r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}"
SHA = r"[a-f0-9]{64}"
DELIVERY_STAGE = r"(?:initial|camera-ready|round-(?:0[1-9]|[1-9][0-9]))"
DELIVERY_FILE = r"[^/]+\.(?i:pdf|zip|docx|doc|txt)"


def require(ok, message):
    if not ok:
        raise ValueError(message)


def git(root, *args):
    proc = subprocess.run(["git", "-C", str(root), *args], capture_output=True,
                          env={**os.environ, "GIT_OPTIONAL_LOCKS": "0"})
    require(not proc.returncode, f"Git {args[0]} failed. Check the checkout and available history.")
    return proc.stdout.decode("utf-8").strip()


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def digest(data):
    return hashlib.sha256(data).hexdigest()


def key(name):
    return unicodedata.normalize("NFC", name).casefold()


def relative(name):
    """Keep manifests portable, including on case-insensitive Windows filesystems."""
    require(isinstance(name, str) and name and not re.search(r'[\\:*?"<>|\x00-\x1f]', name),
            f"Invalid relative path: {name!r}")
    for part in name.split("/"):
        require(part and not part.endswith((".", " ")) and part.casefold() != ".git" and
                not re.fullmatch(r"(?i)(con|prn|aux|nul|com\d|lpt\d)(\..*)?", part),
                f"Unsafe path: {name!r}")
    return name


def identifier(value):
    require(isinstance(value, str) and re.fullmatch(ID, value) and ".." not in value
            and not value.casefold().endswith(".lock"),
            f"Invalid name: {value!r}")
    return relative(value)


def edition_id(value):
    require(re.fullmatch(EDITION, value), "Expected YYYYMMDDvN")
    datetime.strptime(value[:8], "%Y%m%d")
    return value


def ordinary(path):
    if os.path.lexists(path):
        st = path.lstat()
        require(not (getattr(st, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)
                and (stat.S_ISDIR(st.st_mode) or stat.S_ISREG(st.st_mode)), f"Unsafe path: {path}")
    return path


def io_root(root):
    """Enable long member names for local Windows I/O without changing Git paths or OS settings."""
    if os.name != "nt":
        return root
    absolute = os.path.abspath(root)
    if absolute.startswith("\\\\?\\"):
        return Path(absolute)
    require(not absolute.startswith("\\\\.\\"), "Invalid device path")
    if absolute.startswith("\\\\"):
        return Path("\\\\?\\UNC\\" + absolute[2:])
    return Path("\\\\?\\" + absolute)


def local(root, name):
    path = ordinary(root)
    for part in relative(name).split("/"):
        path = ordinary(path / part)
    return path


def safe_output(root, cfg, path):
    """Generated files inside the workspace must stay in ignored working/."""
    dest = path.resolve()
    if dest.is_relative_to(root):
        require(dest.is_relative_to(root / "working") and
                not dest.is_relative_to(root / cfg["code"]), "Use an ignored working/ path or an external directory")
    require(not root.is_relative_to(dest) and ".git" not in {p.casefold() for p in dest.parts},
            "Invalid output path")
    return dest


def walk(root, folder):
    root = io_root(root)
    top = local(root, folder)
    if not top.exists():
        return
    require(top.is_dir(), f"Expected a directory: {folder}")
    def visit(d):
        with os.scandir(d) as scan:
            entries = sorted(scan, key=lambda entry: entry.name)
        for entry in entries:
            path = Path(entry.path)
            st = entry.stat(follow_symlinks=False)
            require(not (getattr(st, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT) and
                    (stat.S_ISDIR(st.st_mode) or stat.S_ISREG(st.st_mode)), f"Unsafe path: {path}")
            if stat.S_ISDIR(st.st_mode):
                yield from visit(path)
            else:
                yield relative(path.relative_to(root).as_posix())
    yield from visit(top)


def install(path, reader, expected, size=None):
    """Check existing bytes before reuse. Never replace a different local file."""
    ordinary(path)
    if path.exists():
        require(path.is_file() and sha(path) == expected, f"Existing file differs: {path}")
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        part = Path(tmp.name)
        try:
            shutil.copyfileobj(reader, tmp, 1024**2)
        except BaseException:
            tmp.close()
            part.unlink(missing_ok=True)
            raise
    try:
        require((size is None or part.stat().st_size == size) and sha(part) == expected,
                f"Checksum mismatch: {path.name}")
        # Exclusive creation on both Windows and POSIX. No race with a concurrent writer.
        if os.name == "nt":
            part.rename(path)
        else:
            os.link(part, path)
    finally:
        part.unlink(missing_ok=True)


def check_asset(item):
    name = relative(item["name"])
    require("/" not in name and isinstance(item["bytes"], int) and item["bytes"] > 0 and
            re.fullmatch(SHA, item["sha256"]), f"Invalid asset: {name}")
    return item


def canonical(record):
    return json.dumps(record, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def repository_names(cfg):
    """Accept recorded names only for reading manifests. Remote requests use the current name."""
    current = cfg["repository"]
    previous = cfg.get("previous_repositories", [])
    require(isinstance(previous, list), "Expected a list of previous repository names")
    names = {current}
    if previous:
        require(type(cfg.get("repository_id")) is int and cfg["repository_id"] > 0,
                "Pin the numeric repository ID before registering previous names")
        owner = current.split("/")[0]
        code = cfg["code_url"].removeprefix("https://github.com/").removesuffix(".git")
        for name in previous:
            require(re.fullmatch(r"[\w.-]+/[\w.-]+", relative(name)) and name not in names and
                    key(name.split("/")[0]) == key(owner) and key(name) != key(code),
                    f"Invalid previous research repository: {name}")
            names.add(name)
    return names


def config(root):
    cfg = json.loads(local(root, "archive/workspace.json").read_bytes())
    require(re.fullmatch(r"[\w.-]+/[\w.-]+", cfg["repository"]) and
            re.fullmatch(r"https://github\.com/[\w.-]+/[\w.-]+\.git", cfg["code_url"]),
            "Expected credential-free GitHub coordinates")
    relative(cfg["repository"])
    repository_names(cfg)
    identifier(cfg["code"])
    paper_registry(cfg)
    for run in cfg.get("keep_runs", []):
        identifier(run)
    require(key(cfg["repository"]) + ".git" != key(cfg["code_url"].split("github.com/")[1]),
            "Research and code repositories must be separate")
    return cfg


def paper_registry(cfg):
    """Accept older projects without an explicit registry. Never retarget a historical PDF."""
    paper = relative(cfg["paper"])
    prefix = identifier(cfg["pdf_prefix"])
    entries = cfg.get("papers", {paper: dict(pdf_prefix=prefix, source="", status="draft")})
    require(isinstance(entries, dict) and paper in entries, "Register the active manuscript in papers")
    paths, prefixes = set(), set()
    for path, item in entries.items():
        relative(path)
        if "papers" in cfg and path not in ("paper", "manuscript"):
            require(path.startswith("papers/"), "Expected papers/<venue>")
            identifier(path.split("/", 1)[1])
        require(key(path.split("/")[0]) not in {key(cfg.get("code", "")), "working", "work", "experiments",
                                               "archive", "scripts", "tests", "docs"},
                "Invalid manuscript directory")
        require(isinstance(item, dict) and item.get("status") in
                ("draft", "submitted", "revision", "rejected", "accepted", "closed"),
                f"Invalid manuscript status for {path}")
        source = item.get("source")
        require(isinstance(source, str) and (not source or source in entries),
                f"Unknown submission source for {path}")
        previous = item.get("previous_pdf_prefixes", [])
        require(isinstance(previous, list), "Expected a list of previous PDF prefixes")
        names = [identifier(value) for value in [item.get("pdf_prefix"), *previous]]
        stems = {key(name) for name in names}
        require(key(path) not in paths and len(names) == len(set(names)) and prefixes.isdisjoint(stems),
                "Duplicate manuscript path or PDF prefix")
        paths.add(key(path))
        prefixes.update(stems)
    for path in entries:
        seen = set()
        while path:
            require(path not in seen, "Cycle in submission sources")
            seen.add(path)
            path = entries[path]["source"]
    require(entries[paper]["pdf_prefix"] == prefix, "Active manuscript and PDF prefix disagree")
    return entries


def selected_paper(cfg, paper):
    paper = cfg["paper"] if paper is None else paper
    require(paper in paper_registry(cfg), f"Unregistered manuscript: {paper}")
    return paper


def pdf_name(cfg, name, *, archived=False):
    # Old prefixes and edition labels apply only to recorded assets.
    label = r"(?:_[A-Za-z0-9-]+)?" if archived else r"(?:_(?:en|zh))?"
    previous = cfg.get("previous_pdf_prefixes", []) if archived else []
    prefixes = "|".join(re.escape(value) for value in [cfg["pdf_prefix"], *previous])
    return re.fullmatch(r"(?:" + prefixes + r")_[0-9]{8}_v[1-9][0-9]*" + label + r"\.pdf", name)


def complete_editions(names):
    """A version is either a single PDF or one matched pair. Never combine editions."""
    groups = {}
    for name in names:
        match = re.fullmatch(r"(.+_[0-9]{8}_v[1-9][0-9]*)(?:_(en|zh))?\.pdf", name)
        require(match, f"Invalid manuscript PDF edition: {name}")
        groups.setdefault(match[1], set()).add(match[2])
    for stem, langs in groups.items():
        require(langs == {None} or langs == {"en", "zh"}, f"Incomplete or mixed PDF edition: {stem}")


def pdf_owner(entries, name, *, archived=False):
    for paper, item in entries.items():
        if pdf_name(item, name, archived=archived):
            return paper
    raise ValueError(f"Invalid manuscript PDF name or missing historical registration: {name}")


def original_name(paper, name):
    """An explicitly chosen Word file always restores to backups/, never over the live draft."""
    if not relative(name).startswith(paper + "/"):
        return None
    tail = name[len(paper) + 1:]
    if re.fullmatch(r"(?:backups/)?[^/]+\.doc[xm]?", tail, re.I):
        return paper + "/backups/" + tail.split("/")[-1]
    if re.fullmatch(rf"submissions/{DELIVERY_STAGE}/{DELIVERY_FILE}", tail):
        return name
    return None


def delivery_files(path):
    """Parse the filing receipt independently of any local copies of the delivered originals."""
    path = Path(path)
    stage = path.parent.name
    require(path.name == "submission.md" and path.parent.parent.name == "submissions"
            and re.fullmatch(DELIVERY_STAGE, stage) and ordinary(path).is_file(),
            f"Missing or invalid submission.md: {path}")
    lines = [line for line in path.read_text(encoding="utf-8-sig").splitlines() if line.strip()]
    require(len(lines) >= 6 and lines[0] == f"# {path.parents[2].name} · {stage}",
            f"Wrong venue or stage, or empty delivery: {path}")
    require(lines[1].startswith("稿件版号 ") and lines[2].startswith("投稿日期 "),
            f"Missing submission version or date: {path}")
    edition_id(lines[1].removeprefix("稿件版号 "))
    stamp = lines[2].removeprefix("投稿日期 ")
    require(date.fromisoformat(stamp).isoformat() == stamp, f"Invalid submission date: {path}")
    require(lines[3:5] == ["| 文件 | SHA-256 |", "| --- | --- |"], f"Invalid delivery table: {path}")
    files, seen = {}, set()
    for line in lines[5:]:
        row = re.fullmatch(rf"\| ({DELIVERY_FILE}) \| ({SHA}) \|", line)
        require(row, f"Invalid submission attachment or SHA-256: {path}")
        name, checksum = row.groups()
        relative(name)
        require(key(name) not in seen, f"Duplicate submission attachment: {name}")
        seen.add(key(name))
        files[name] = checksum
    return files


def check_deliveries(root, entries, files, *, check_sources):
    """Never infer permission to archive an adjacent file from its extension."""
    prefixes = tuple(paper + "/submissions/" for paper in entries)
    receipts = {}
    for name, checksum in files.items():
        if not name.startswith(prefixes):
            continue
        path = local(root, name)
        receipt = path.with_name("submission.md")
        if receipt not in receipts:
            receipts[receipt] = delivery_files(receipt)
        expected = receipts[receipt].get(path.name)
        require(expected, f"Attachment not registered in submission.md: {name}")
        require(expected == checksum, f"Submitted original changed since filing: {name}")
        if check_sources:
            require(path.is_file() and path.stat().st_size and sha(path) == expected,
                    f"Submitted original missing or changed during preparation: {name}")


def original_member(entries, name):
    return any(original_name(p, name) == name for p in entries)


def historical_target(entries, name):
    """Keep old checksums and source paths, without restoring drafts over the active manuscript."""
    if name.startswith("work/experiment-supervision/"):
        return "working/" + name.split("/", 1)[1]
    for paper, entry in entries.items():
        if not name.startswith(paper + "/"):
            continue
        tail = name[len(paper) + 1:]
        if pdf_name(entry, tail, archived=True) or re.fullmatch(r"working/manuscript_backups/[^/]+\.(?i:pdf|doc[xm]?)", tail):
            return paper + "/backups/" + tail.split("/")[-1]
        return original_name(paper, name) or name
    return name


def source_file(root, name, entries):
    """Rebuild a Word backup from the same bytes before or after local rotation."""
    path = local(root, name)
    if not path.exists() and original_member(entries, name) and name.rsplit("/", 2)[-2] == "backups":
        return local(root, name.rsplit("/", 2)[0] + "/" + path.name)
    return path


def snapshots(root, cfg):
    """Read one unambiguous chain. A locally absent old file is never a deletion."""
    entries = paper_registry(cfg)
    repositories = repository_names(cfg)
    folder = local(root, "archive/snapshots")
    records = []
    if cfg.get("legacy"):
        base = json.loads(local(root, "archive/manifest.json").read_bytes())
        pdf = json.loads(local(root, "archive/pdf.json").read_bytes())
        require(base["repository"] == pdf["repository"] in repositories and
                base["tag"] == pdf["tag"], "Legacy archive coordinates disagree")
        hashes = json.loads(gzip.decompress(local(root, "archive/history.json.gz").read_bytes()))
        require(base["files"] == len(hashes), "Invalid legacy inventory")
        records.append(dict(tag=base["tag"], repository=base["repository"], parts=base["parts"],
                            bytes=base["bytes"], files=hashes, pdfs=pdf["parts"], legacy=True))
    children = {}
    if folder.exists():
        for p in sorted(folder.glob("*.json.gz")):
            record = json.loads(gzip.decompress(ordinary(p).read_bytes()))
            require(record["schema"] == 1 and not record.get("legacy") and
                    record["repository"] in repositories and
                    p.name == record["tag"] + ".json.gz" and
                    re.fullmatch("[a-f0-9]{40}", record["code_commit"]), f"Invalid snapshot: {p}")
            parent = record["parent"]
            require(parent not in children, f"Two snapshots have the same parent: {parent}")
            children[parent] = record
    while children:
        parent = records[-1] if records else None
        record = children.pop(parent["tag"] if parent else None, None)
        require(record and record["parent_sha256"] == (digest(canonical(parent)) if parent else None),
                "Missing, modified or disconnected archive parent")
        records.append(record)
    seen, locations, assets = set(), {}, set()
    for r in records:
        tag = identifier(r["tag"])
        require(key(tag) not in seen and not re.fullmatch(EDITION, tag), f"Repeated or reserved tag: {tag}")
        seen.add(key(tag))
        require(isinstance(r["bytes"], int) and r["bytes"] >= 0 and
                bool(r["files"]) == bool(r["parts"]) and (r["parts"] or r["pdfs"]),
                f"Incomplete snapshot: {tag}")
        if not r.get("legacy"):
            require(all(p["name"] == f"{tag}.tar.gz.{n:04d}" for n, p in enumerate(r["parts"], 1)),
                    f"Invalid part order for {tag}")
        for f in r["parts"] + r["pdfs"]:
            name = check_asset(f)["name"]
            require(key(name) not in assets, f"Reused asset name: {name}")
            assets.add(key(name))
        for f in r["pdfs"]:
            owner = pdf_owner(entries, f["name"], archived=True)
            require(r.get("pdf_paper", owner) == owner, "Archived PDF prefix was reassigned")
        for name, checksum in r["files"].items():
            if r.get("legacy"):
                allowed = relative(name).startswith((RUNS, "work/experiment-supervision/",
                                                     *(paper + "/" for paper in entries)))
            else:
                allowed = relative(name).startswith((RUNS, INBOX)) or original_member(entries, name)
            require(allowed and re.fullmatch(SHA, checksum) and
                    locations.setdefault(key(name), name) == name, f"Unsafe archive member: {name}")
    return records


def through(records, tag):
    if tag is None:
        return records
    for n, record in enumerate(records):
        if record["tag"] == tag:
            return records[:n + 1]
    raise ValueError(f"Unknown archive tag: {tag}")


def inventory(records):
    return {k: v for r in records for k, v in r["files"].items()}


def pdf_inventory(records):
    return {f["name"]: f["sha256"] for r in records for f in r["pdfs"]}


def check_private_name(rel):
    for segment in rel.lower().split("/"):
        require(not (segment.startswith((".env", "~$", ".ssh", ".aws", ".gnupg")) or ".local." in segment or
                     segment in {"id_rsa", "id_ed25519", ".netrc", "credentials.json", ".git-credentials",
                                 "__pycache__", "node_modules", ".venv", ".npmrc", ".pypirc", "token.json"}
                     or segment.endswith((".key", ".pem", ".pfx", ".p12", ".lock", ".tmp", ".partial"))),
                f"Local, sensitive or transient file: {rel}")


def check_private_stream(fd, rel):
    token = re.compile(rb"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----|github_pat_[A-Za-z0-9_]{20,}|"
                       rb"gh[pousr]_[A-Za-z0-9]{20,}|sk-[A-Za-z0-9_-]{30,}|https?://[^\s/@]+:[^\s/@]+@")
    tail = b""
    while data := fd.read(1024**2):
        require(not token.search(tail + data), f"Potential credential in {rel}")
        tail = data[-128:]


def check_publishable(path, rel):
    # These checks supplement the user's review of explicitly selected files.
    check_private_name(rel)
    with path.open("rb") as fd:
        check_private_stream(fd, rel)
    if path.suffix.lower() not in (".zip", ".docx", ".docm") or not zipfile.is_zipfile(path):
        return
    # Inspect the first level without extracting files. Nested or restricted
    # material still needs a manual permission and contents review.
    try:
        with zipfile.ZipFile(path) as archive:
            for member in archive.infolist():
                name = relative(member.filename.removesuffix("/"))
                check_private_name(name)
                require(not member.flag_bits & 1 and not stat.S_ISLNK(member.external_attr >> 16),
                        f"Encrypted or linked member in {rel}: {name}")
                if not member.is_dir():
                    with archive.open(member) as src:
                        check_private_stream(src, f"{rel}/{name}")
    except zipfile.BadZipFile as exc:
        raise ValueError(f"Corrupt ZIP member in {rel}") from exc


def run_state(root, run):
    path = local(root, RUNS + identifier(run))
    require(path.is_dir(), f"Missing run: {run}")
    finished = False
    for name in ("progress.json", "completed.json", "complete.json"):
        marker = ordinary(path / name)
        if marker.is_file():
            obj = json.loads(marker.read_text(encoding="utf-8-sig"))
            require(isinstance(obj, dict), f"Invalid run receipt: {run}/{name}")
            state = str(obj.get("status", obj.get("state", ""))).lower()
            if state and state not in ("completed", "complete", "finished", "success", "succeeded"):
                return state
            if obj.get("run_id", run) != run or any(obj.get(k) is False for k in
                    ("complete", "completed", "all_requests_terminal", "all_blocks_verified")):
                return "inconsistent"
            # A terminal event may include failures or skipped tasks. Check both
            # flat receipts and the nested counts used by experiment supervision.
            expected, success = set(), set()
            for counts in (obj, obj.get("counts", {})):
                if not isinstance(counts, dict):
                    return "inconsistent"
                if any(counts.get(k) for k in ("remaining", "failed", "skipped", "pending",
                                               "remaining_count", "failed_count", "skipped_count")):
                    return "incomplete"
                for names, target in ((("total", "expected", "expected_total", "expected_count"), expected),
                                      (("success", "succeeded", "success_count", "completed_count"), success)):
                    for k in names:
                        if k not in counts or (k == "success" and isinstance(counts[k], bool)):
                            continue
                        if type(counts[k]) is not int or counts[k] < 0:
                            return "inconsistent"
                        target.add(counts[k])
                if counts.get("success") is False:
                    return "incomplete"
                if type(counts.get("completed")) is int:
                    success.add(counts["completed"])
            if len(expected) > 1 or len(success) > 1 or (expected and expected != success):
                return "incomplete"
            if 0 in expected or 0 in success:
                return "incomplete"
            finished |= bool(state) or obj.get("complete") is True or obj.get("completed") is True
    return "complete" if finished else "unconfirmed"


def paper_files(root, cfg, paper=None, *, archived=()):
    root = io_root(root)
    entries = paper_registry(cfg)
    result = {}
    for owner in (entries if paper is None else [selected_paper(cfg, paper)]):
        paths = list(local(root, owner).glob("*.pdf"))
        for backup in ("backups", "working/manuscript_backups"):
            paths.extend(root / k for k in walk(root, owner + "/" + backup) if k.lower().endswith(".pdf"))
        for p in sorted(paths):
            if not pdf_name(entries[owner], p.name, archived=p.name in archived):
                continue
            require(ordinary(p).is_file(), f"Invalid PDF: {p}")
            if p.name in result:
                require(sha(result[p.name]) == sha(p), f"Conflicting copies of {p.name}")
            result[p.name] = p
    return result


def select(root, cfg, records, runs, extra, editions, paper=None):
    root = io_root(root)
    paper = selected_paper(cfg, paper)
    entries = paper_registry(cfg)
    old, old_pdf = inventory(records), pdf_inventory(records)
    selected, pdfs = {}, {}
    for run in sorted(set(runs)):
        require(run_state(root, run) == "complete", f"Run is not confirmed complete: {run}")
        prefix = RUNS + run + "/"
        names = set(walk(root, prefix.rstrip("/")))
        require(names and not any(k.startswith(prefix) and k not in names for k in old),
                f"Partial run: {run}. Restore missing files or use a new run ID.")
        for name in sorted(names):
            path = root / name
            checksum = sha(path)
            if checksum != old.get(name):
                check_publishable(path, name)
                selected[name] = checksum
    for name in extra:
        member = name if relative(name).startswith(INBOX) else original_name(paper, name)
        require(member, "Select a file under archive/inbox/ or an explicit Word or submission original")
        path = local(root, name)
        require(path.is_file(), f"Missing input: {name}")
        check_publishable(path, name)
        checksum = sha(path)
        if member.startswith(paper + "/submissions/"):
            require(path.stat().st_size, f"Empty submission attachment: {name}")
            check_deliveries(root, entries, {member: checksum}, check_sources=False)
        if member != name:
            target = local(root, member)
            require(not target.exists() or sha(target) == checksum, f"Word backup differs: {member}")
        if checksum != old.get(member):
            require(member.startswith(INBOX) or member not in old,
                    f"Archived original changed. Use a new filename: {member}")
            selected[member] = checksum
    if editions:
        available = paper_files(root, cfg, paper)
        for edition in editions:
            edition_id(edition)
            version = f"_{edition[:8]}_{edition[8:]}"
            endings = (".pdf", "_en.pdf", "_zh.pdf")
            for prefix in entries[paper].get("previous_pdf_prefixes", []):
                require(not any(prefix + version + end in old_pdf for end in endings),
                        f"PDF edition already recorded under a previous prefix: {prefix}{version}")
            stem = entries[paper]["pdf_prefix"] + version
            names = [stem + end for end in endings if stem + end in available]
            require(names, f"Missing PDF: {stem}.pdf")
            complete_editions(names)
            for name in names:
                path = available[name]
                check_publishable(path, name)
                with path.open("rb") as f:
                    require(f.read(5) == b"%PDF-", f"Invalid PDF: {name}")
                    f.seek(max(0, path.stat().st_size - 1024))
                    require(b"%%EOF" in f.read(), f"Truncated PDF: {name}")
                checksum = sha(path)
                if name in old_pdf:
                    require(checksum == old_pdf[name], f"Published PDF changed. Use a new edition: {name}")
                else:
                    pdfs[name] = path
    return selected, pdfs


def asset(path):
    return {"name": path.name, "bytes": path.stat().st_size, "sha256": sha(path)}


def pack(root, stage, tag, selected, chunk_size, entries):
    """Deterministic gzip stream. Split after compression, including inside large files."""
    root = io_root(root)
    if not selected:
        return [], 0
    parts = []
    total = 0
    with tempfile.TemporaryFile(dir=stage) as tmp:
        with gzip.GzipFile(filename="", fileobj=tmp, mode="wb", compresslevel=6, mtime=0) as z:
            with tarfile.open(fileobj=z, mode="w|") as tar:
                for name in sorted(selected):
                    path = source_file(root, name, entries)
                    with path.open("rb") as src:
                        info = tarfile.TarInfo(name)
                        info.size = os.fstat(src.fileno()).st_size
                        tar.addfile(info, src)
                        total += info.size
        tmp.seek(0)
        while block := tmp.read(chunk_size):
            path = stage / f"{tag}.tar.gz.{len(parts)+1:04d}"
            install(path, io.BytesIO(block), digest(block))
            parts.append(asset(path))
    return parts, total


class Parts:
    def __init__(self, paths):
        self.paths = iter(paths)
        self.f = None

    def read(self, n):
        data = bytearray()
        while len(data) < n:
            if self.f is None:
                path = next(self.paths, None)
                if path is None:
                    break
                self.f = path.open("rb")
            block = self.f.read(n - len(data))
            if block:
                data.extend(block)
                continue
            self.f.close()
            self.f = None
        return bytes(data)


@contextmanager
def stream(paths, legacy):
    src = Parts(paths)
    try:
        if not legacy:
            with gzip.GzipFile(fileobj=src, mode="rb") as data:
                yield data
                while data.read(1024**2):
                    pass
            return
        # Existing snapshots are a split zstd stream, not independent zstd frames.
        with subprocess.Popen(["zstd", "-q", "-dc"], stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE) as child:
            def feed():
                with child.stdin as sink:
                    shutil.copyfileobj(src, sink, 1024**2)
            with ThreadPoolExecutor(1) as pool:
                job = pool.submit(feed)
                try:
                    yield child.stdout
                    while child.stdout.read(1024**2):
                        pass
                    job.result()
                except BaseException:
                    child.kill()
                    raise
            require(child.wait() == 0, "Cannot decompress legacy archive")
    finally:
        if src.f:
            src.f.close()


def unpack(record, paths, dest=None, latest=None, legacy_entries=None):
    """Verify every member. Only materialize the last revision of an updated path."""
    require(len(paths) == len(record["parts"]), "Incomplete volume list")
    for p, item in zip(paths, record["parts"]):
        require(ordinary(p).is_file() and asset(p) == item, f"Missing or corrupt part: {p.name}")
    pending = record["files"].copy()
    if not paths:
        require(not pending and not record["bytes"], "Missing archive data")
        return
    total = 0
    with stream(paths, record.get("legacy")) as data:
        with tarfile.open(fileobj=data, mode="r|", bufsize=1024**2) as tar:
            for entry in tar:
                name = relative(entry.name)
                require(entry.isfile() and name in pending, f"Unexpected member: {name}")
                expected = pending.pop(name)
                total += entry.size
                require(total <= record["bytes"], "Archive exceeds recorded length")
                with tar.extractfile(entry) as member:
                    target = None
                    if dest is not None and (latest is None or latest[name] == expected):
                        target = local(dest, historical_target(legacy_entries, name) if legacy_entries else name)
                    if target is None or target.exists():
                        require(hash_stream(member) == expected, f"Checksum mismatch: {name}")
                        if target is not None:
                            require(sha(target) == expected, f"Existing file differs: {name}")
                    else:
                        install(target, member, expected, entry.size)
    require(not pending and total == record["bytes"], "Incomplete archive")


def hash_stream(stream):
    h = hashlib.sha256()
    while block := stream.read(1024**2):
        h.update(block)
    return h.hexdigest()


def stage_path(root, tag):
    return local(io_root(root), "working/archive-build/" + identifier(tag))


def manifest_path(root, tag):
    return local(root, "archive/snapshots/" + identifier(tag) + ".json.gz")


def prepare(root, cfg, records, tag, selected, pdfs, code_commit, chunk_size=CHUNK):
    identifier(tag)
    require(not re.fullmatch(EDITION, tag) and all(key(tag) != key(r["tag"]) for r in records),
            "Tag already exists or reserved for a paper edition")
    require(selected or pdfs, "Nothing new to archive")
    require(re.fullmatch("[a-f0-9]{40}", code_commit), "Missing code commit")
    entries = paper_registry(cfg)
    require(all(relative(n).startswith((RUNS, INBOX)) or original_member(entries, n)
                for n in selected), "Invalid archive input")
    check_deliveries(io_root(root), entries, selected, check_sources=True)
    complete_editions(pdfs)
    owners = {pdf_owner(entries, n) for n in pdfs}
    require(len(owners) <= 1 and all(n not in pdf_inventory(records) and p.name == n
                                    for n, p in pdfs.items()), "Invalid or duplicate PDF")
    require(len({key(n) for n in [*inventory(records), *selected]}) ==
            len(set(inventory(records)) | set(selected)), "Archive path case collision")
    require(0 < chunk_size <= 512 * 1024**2, "Unexpected part size")
    history = pdf_inventory(records)
    for name in pdfs:
        stem = re.sub(r"(?:_(?:en|zh))?\.pdf$", "", name)
        require(not any(stem + suffix in history for suffix in (".pdf", "_en.pdf", "_zh.pdf")),
                f"PDF edition already recorded: {stem}")
    parent = records[-1] if records else None
    edition = local(root, "archive/paper/edition.json")
    stage = stage_path(root, tag)
    stage.mkdir(parents=True, exist_ok=True)
    parts, size = pack(root, stage, tag, selected, chunk_size, entries)
    paper_assets = []
    for name, path in sorted(pdfs.items()):
        meta = asset(path)
        with path.open("rb") as source:
            install(stage / name, source, meta["sha256"])
        paper_assets.append(meta)
    record = dict(schema=1, repository=cfg["repository"], tag=tag, code_commit=code_commit,
                  edition_sha256=sha(edition) if edition.is_file() else None,
                  parent=parent["tag"] if parent else None,
                  parent_sha256=digest(canonical(parent)) if parent else None,
                  files=selected, bytes=size, parts=parts, pdfs=paper_assets, chunk_size=chunk_size)
    if owners:
        record["pdf_paper"] = next(iter(owners))
    verify_stage(root, record)
    payload = gzip.compress(canonical(record), mtime=0)
    install(manifest_path(root, tag), io.BytesIO(payload), digest(payload))
    return record


def verify_stage(root, record):
    stage = stage_path(root, record["tag"])
    for item in record["pdfs"]:
        f = local(stage, check_asset(item)["name"])
        require(f.is_file() and asset(f) == item, f"Missing or corrupt PDF: {f.name}")
    unpack(record, [local(stage, a["name"]) for a in record["parts"]])


def rebuild_stage(root, cfg, record):
    """Recreate missing local volumes, only from inputs matching the committed inventory."""
    root = io_root(root)
    require(not record.get("legacy"), "Never repack the historical base")
    tag = record["tag"]
    stage = stage_path(root, tag)
    expected = record["files"]
    entries = paper_registry(cfg)
    check_deliveries(root, entries, expected, check_sources=False)
    for name, checksum in expected.items():
        path = source_file(root, name, entries)
        require(path.is_file() and sha(path) == checksum, f"Missing or changed source: {name}")
        check_publishable(path, name)
    papers = paper_files(root, cfg, archived=pdf_inventory([record])) if record["pdfs"] else {}
    for item in record["pdfs"]:
        path = papers.get(item["name"])
        require(path and asset(path) == item, "Missing or changed PDF: " + item["name"])
    stage.mkdir(parents=True, exist_ok=True)
    require(0 < record["chunk_size"] <= 512 * 1024**2, "Unexpected part size")
    parts, total = pack(root, stage, tag, expected, record["chunk_size"], entries)
    require(parts == record["parts"] and total == record["bytes"],
            "Repacked bytes differ. Check the Python and compression versions before publication.")
    for item in record["pdfs"]:
        with papers[item["name"]].open("rb") as src:
            install(local(stage, item["name"]), src, item["sha256"], item["bytes"])
    verify_stage(root, record)


def restore(root, cfg, records, cache, provider, mode, destination, paper=None):
    """destination=None checks downloaded bytes without touching the workspace."""
    require(mode in ("assets", "pdf", "archive", "full"), "Unknown recovery mode")
    require(records, "There is no archive manifest yet")
    entries = paper_registry(cfg)
    if paper is not None:
        require(mode == "pdf", "--paper filters --mode pdf only")
        selected_paper(cfg, paper)
        require(any(pdf_name(entries[paper], f["name"], archived=True) for r in records for f in r["pdfs"]),
                f"No archived PDF for {paper} through {records[-1]['tag']}")
    cache = io_root(cache)
    latest = inventory(records)
    count = 0
    if destination is not None:
        destination = io_root(destination)
        require(not destination.exists() or destination.is_dir(), "Target must be a directory")
        ordinary(destination)
    for record in records:
        want_data = mode != "pdf"
        want_pdfs = mode != "archive"
        pdfs = [f for f in record["pdfs"] if paper is None or pdf_owner(entries, f["name"], archived=True) == paper]
        items = (record["parts"] if want_data else []) + (pdfs if want_pdfs else [])
        if not items:
            continue
        paths = provider(record["tag"], items, cache)
        require(len(paths) == len(items), "Missing assets")
        if want_data:
            unpack(record, paths[:len(record["parts"])], destination, latest,
                   entries if record.get("legacy") else None)
            count += len(record["files"])
        if want_pdfs:
            for meta, path in zip(pdfs, paths[len(record["parts"]) if want_data else 0:]):
                require(asset(path) == meta, f"Invalid PDF: {path.name}")
                if destination is not None:
                    owner = pdf_owner(entries, meta["name"], archived=True)
                    dst = local(destination, owner + "/backups/" + meta["name"])
                    with path.open("rb") as src:
                        install(dst, src, meta["sha256"])
                count += 1
    if mode != "pdf":
        for item in cfg.get("originals", []):
            name = relative(item["path"])
            require(any(name.startswith(p + "/") for p in entries) and re.fullmatch("[a-f0-9]{40}", item["commit"]),
                    "Invalid original source")
            data = subprocess.check_output(["git", "-C", str(root), "show", item["commit"] + ":" + name])
            require(digest(data) == item["sha256"], "Original source hash mismatch")
            if destination is not None:
                install(local(destination, historical_target(entries, name)), io.BytesIO(data), item["sha256"])
            count += 1
    return count
