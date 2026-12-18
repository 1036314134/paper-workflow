"""Read-only release checks over the tracked worktree, without loading project code."""
import ast
from collections import defaultdict
import hashlib
import io
import json
import os
from pathlib import PurePosixPath, PureWindowsPath
import re
import stat
import tarfile
import tomllib
from urllib.parse import unquote
import zipfile

from release_sources import config_inventory, code_evidence


ARCHIVES = (".npz", ".zip", ".tar.gz", ".tgz", ".tar.xz", ".txz", ".tar.bz2", ".tbz2")
DATA = (".npy", ".csv", ".tsv", ".arrow", ".parquet", ".feather", ".h5", ".hdf5", ".mat",
        ".wav", ".tif", ".tiff", ".nc", ".jsonl", ".tsf")
TEXT = {".md", ".py", ".pyi", ".toml", ".cfg", ".ini", ".json", ".yaml", ".yml", ".sh",
        ".ps1", ".bat", ".cmd", ".r", ".jl", ".js", ".ts", ".cpp", ".c", ".h", ".java",
        ".ipynb", ".txt", ".env", ".rs", ".go", ".m", ".jsonc"}
PATH_RULE = re.compile(r"""(?ix)
    (?<![a-z0-9_])[a-z]:[/\\]|
    (?:^|[`'"\s=(])/(?:home|users)/[^/\s]+/|
    (?:\.\.[/\\]+)+(?:shared|resources|work(?:ing)?|experiments|private|artifacts)(?:\b|[/\\])""")
LOCAL_README = re.compile(r"""configs[/\\][^\s`"']+\.local\.[\w]+""")
EXTERNAL_IMPORT = re.compile(r"^\s*(?:from|import)\s+(work(?:ing)?|experiments|shared|resources|private_data)(?:\.|\s|$)", re.I)
OUTER_RUN = re.compile(r"""(?:\.\.[/\\]|WORKSPACE_ROOT|OUTER_ROOT|_LEGACY|/\s*["'])[^#\n]{0,60}experiments[/\\]runs""", re.I)


def local_file(repo, rel):
    """Reject links/junctions, alternate streams, directory escapes and non-regular files."""
    posix, win = PurePosixPath(rel), PureWindowsPath(rel)
    if (not posix.parts or posix.is_absolute() or win.anchor or "\\" in rel or ":" in rel
            or any(p in {"", ".", ".."} or p.lower() == ".git" for p in rel.split("/"))):
        return None
    path = repo
    for part in posix.parts:
        path = path / part
        try:
            info = path.lstat()
        except (FileNotFoundError, NotADirectoryError):
            return None
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 1024:
            return None
    return path if stat.S_ISREG(info.st_mode) else None


def data_member(name, sample, size):
    lower = name.lower()
    if not lower.endswith(DATA) or not sample or sample.startswith(b"version https://git-lfs"):
        return False
    if lower.endswith(".npy"):
        if not sample.startswith(b"\x93NUMPY") or len(sample) < 12:
            return False
        n = 2 if sample[6] == 1 else 4
        offset = 8 + n + int.from_bytes(sample[8:8+n], "little")
        if not 8 + n < offset < size or offset > len(sample):
            return False
        try:
            header = ast.literal_eval(sample[8+n:offset].decode("latin1").strip())
            return isinstance(header, dict) and all(int(i) > 0 for i in header["shape"])
        except (ValueError, TypeError, KeyError, SyntaxError):
            return False
    if lower.endswith((".csv", ".tsv", ".jsonl", ".tsf")):
        return len(sample.strip().splitlines()) >= 2
    if lower.endswith(".parquet"):
        return sample.startswith(b"PAR1")
    if lower.endswith((".arrow", ".feather")):
        return sample.startswith((b"ARROW1", b"FEA1", b"\xff\xff\xff\xff"))
    if lower.endswith((".h5", ".hdf5")):
        return sample.startswith(b"\x89HDF")
    return size > 0


def zip_member(source):
    with zipfile.ZipFile(source) as z:
        for info in z.infolist():
            if info.is_dir() or not info.filename.lower().endswith(DATA):
                continue
            with z.open(info) as fh:
                if data_member(info.filename, fh.read(4096), info.file_size):
                    return info.filename
    return None


def archive_member(path):
    # Sample one data member, never extract, deserialize arrays or load pickle.
    if path.name.lower().endswith((".npz", ".zip")):
        return zip_member(path)
    else:
        with tarfile.open(path, "r|*") as tar:
            for info in tar:
                if info.isfile() and info.name.lower().endswith(DATA):
                    with tar.extractfile(info) as fh:
                        if data_member(info.name, fh.read(4096), info.size):
                            return info.name
                elif info.isfile() and info.name.lower().endswith(".npz") and info.size <= 64 * 1024**2:
                    with tar.extractfile(info) as fh:
                        nested = zip_member(io.BytesIO(fh.read(info.size)))
                        if nested:
                            return info.name + "!" + nested
    return None


def nonempty(value):
    return value is not None and value != "" and value != [] and value != {}


def rows_of(obj):
    rows = obj.get("datasets", []) if isinstance(obj, dict) else []
    if isinstance(rows, dict):
        return [dict(row, dataset_id=name) for name, row in rows.items() if isinstance(row, dict)]
    return [row for row in rows if isinstance(row, dict)] if isinstance(rows, list) else []


def archive_refs(mapping):
    refs = {}
    if not isinstance(mapping, dict):
        return refs
    for key, value in mapping.items():
        if isinstance(value, str) and value.lower().endswith(ARCHIVES):
            prefix = key.removesuffix("archive_file")
            ref = value if value.startswith("data/") else "data/" + value
            refs[ref] = mapping.get(prefix + "archive_sha256", mapping.get("sha256"))
    return refs


def dataset_check(files, texts, declared, finding):
    archives = {}
    raw = [p for p in files if p.startswith("data/") and p.lower().endswith(DATA)]
    for rel, path in files.items():
        if not rel.startswith("data/") or not rel.lower().endswith(ARCHIVES):
            continue
        try:
            member = archive_member(path)
        except (OSError, ValueError, tarfile.TarError, zipfile.BadZipFile, RuntimeError, EOFError) as exc:
            finding("error", "data.invalid_archive", str(exc), [rel])
            continue
        if not member:
            finding("error", "data.no_member", "Archive has no recognized nonempty data member", [rel])
            continue
        with path.open("rb") as fh:
            archives[rel] = {"sample_member":member, "sha256":hashlib.file_digest(fh, "sha256").hexdigest()}
    if not archives:
        finding("error", "data.no_archive", f"No verified tracked compressed benchmark payload. "
                f"Found {len(raw)} tracked loose data files. Protocol dataset IDs: " +
                (", ".join(sorted(declared)) or "not enumerated in parsed configs"), ["data/"])
    canonical = "data/datasets_metadata.json"
    if canonical not in texts:
        finding("error", "data.metadata", "Missing per-dataset datasets_metadata.json", [canonical])
    refs, rows, default, source = {}, [], {}, canonical
    for source in ("data/manifest.json", canonical):
        if source not in texts:
            continue
        try:
            obj = json.loads(texts[source])
            if not isinstance(obj, dict):
                raise ValueError("expected an object")
        except ValueError as exc:
            finding("error", "data.metadata_invalid", str(exc), [source])
            continue
        if source == canonical:
            rows = rows_of(obj)
            default = obj
        refs.update(archive_refs(obj))
        archive_rows = obj.get("archives", {})
        group = archive_rows.values() if isinstance(archive_rows, dict) else archive_rows
        for row in list(group if isinstance(archive_rows, (dict, list)) else []) + rows_of(obj):
            refs.update(archive_refs(row))
    for rel in sorted(set(refs) | set(archives)):
        if rel not in archives:
            finding("error", "data.referenced_archive", "Metadata references a missing/invalid archive", [rel])
        elif str(refs.get(rel)).lower() != archives[rel]["sha256"]:
            finding("error", "data.checksum", "Archive SHA-256 missing or different from metadata", [rel])
    missing, explicit_members = defaultdict(list), defaultdict(list)
    ids, subsets = set(), []
    for row in rows:
        item = {**default, **row}
        key = next((str(row[k]) for k in ("dataset_id", "id", "name") if row.get(k)), "")
        if not key:
            missing["dataset identifier"].append("(unnamed)")
        ids.add(key)
        if row.get("member") or row.get("archive_member"):
            member = row.get("member", row.get("archive_member"))
            for archive in archive_refs(item):
                if isinstance(member, str):
                    explicit_members[archive].append((key, member))
        for label, keys in {
            "source":("source", "source_url", "url", "upstream", "citation", "source_record_key"), "license":("license", "license_id"),
            "frequency":("frequency", "sampling_frequency", "sampling_rate"),
            "channels":("channels", "channel_names", "channel_count", "n_channels", "channel_index", "mv_channel_names"),
            "window":("window_length", "evaluation_window", "context_length"),
            "mask rule":("mask_rule", "mask_rules", "mask_generation", "masking", "missingness"),
            "seed":("seed", "seeds", "test_seeds", "random_seed", "mask_seed")
        }.items():
            if not any(nonempty(item.get(k)) for k in keys):
                missing[label].append(key)
        splits = item.get("splits", item.get("split_boundaries", {}))
        if not (isinstance(splits, dict) and all(nonempty(splits.get(k)) for k in ("train", "test"))
                and nonempty(splits.get("validation", splits.get("val")))
                or all(nonempty(item.get(k)) for k in ("train_end", "validation_end", "length"))):
            missing["train/validation/test boundaries"].append(key)
        elif isinstance(splits, dict) and "train" in splits:
            ranges = [splits["train"], splits.get("validation", splits.get("val")), splits["test"]]
            if all(isinstance(r, list) and len(r) == 2 and all(type(i) is int for i in r) for r in ranges):
                if not (0 <= ranges[0][0] < ranges[0][1] <= ranges[1][0] < ranges[1][1] <= ranges[2][0] < ranges[2][1]):
                    missing["ordered nonoverlapping splits"].append(key)
            elif any(isinstance(r, (int, float)) for r in ranges):
                missing["explicit train/validation/test boundaries"].append(key)
        if item.get("subset") is True or item.get("coverage") == "subset":
            subsets.append(key)
    if canonical in texts and not rows:
        finding("error", "data.no_rows", "No structured per-dataset records", [canonical])
    for field, labels in missing.items():
        finding("error", "data.metadata_field", f"Missing {field}: " + ", ".join(labels), [canonical])
    for rel, entries in explicit_members.items():
        if rel not in archives:
            continue
        path = files[rel]
        if rel.lower().endswith((".npz", ".zip")):
            with zipfile.ZipFile(path) as z:
                names = {m.filename for m in z.infolist() if not m.is_dir()}
        else:
            with tarfile.open(path, "r|*") as tar:
                names = {m.name for m in tar if m.isfile()}
        absent = [f"{k}={m}" for k, m in entries if m not in names and m + ".npy" not in names]
        if absent:
            finding("error", "data.member_missing", "Referenced archive members missing: " + ", ".join(absent), [rel])
    if rows:
        unknown = sorted(set(declared) - ids)
        if unknown:
            finding("warning", "data.ids", "Match protocol IDs/aliases to metadata: " + ", ".join(unknown), [canonical])
    builders = [p for p in ("scripts/download_data.py", "scripts/prepare_data.py") if p in files]
    if subsets and not builders:
        finding("error", "data.full_builder", "Subset needs a public checksum-verified full-data builder: " +
                ", ".join(subsets), ["scripts/"])
    elif subsets:
        code = "\n".join(texts.get(p, "") for p in builders)
        try:
            calls = {getattr(node.func, "attr", getattr(node.func, "id", "")).lower()
                     for p in builders for node in ast.walk(ast.parse(texts.get(p, "")))
                     if isinstance(node, ast.Call)}
        except (ValueError, SyntaxError):
            calls = set()
        if (not any(re.search(r"download|urlopen|urlretrieve|request|get|fetch", c) for c in calls) or
                not any(re.search(r"digest|sha256|checksum|verify", c) for c in calls) or
                not any(re.search(r"extract|unpack|align|prepare|zipfile|tarfile|savez|decompress", c) for c in calls) or
                not re.search(r"https?://", code + texts.get(canonical, ""))):
            finding("error", "data.builder_evidence", "Full-data builder lacks identifiable retrieval, preparation or checksum "
                    "verification; follow delegated calls and verify reconstruction", builders)
    return {"archives":archives, "loose_data_files":len(raw), "loose_examples":raw[:5],
            "metadata_rows":len(rows), "builders":builders, "declared_datasets":sorted(declared)}


def acquisitions(sources, model_rows, explicit, readme, finding):
    results = {}
    downloads = re.findall(r"\b(?:hf|huggingface-cli)\s+download\s+([\w.-]+/[\w.-]+)"
                           r"[^\n]*?--revision[ =]+([a-fA-F0-9]{40})\b", readme)
    def model_stem(value):
        # Protocol keys often spell version 2.5 as 2p5.
        return re.sub(r"[^a-z0-9]", "", re.sub(r"(?<=\d)p(?=\d)", ".", value.lower()))

    for name, implementation in sources.items():
        row = model_rows.get(name, {})
        # Scope README evidence to the model's own row. A pin or license for
        # a different model must never satisfy this record.
        lines = [line for line in readme.splitlines() if re.search(r"(?<!\w)" + re.escape(name) + r"(?!\w)", line, re.I)]
        doc = "\n".join(lines)
        hub = row.get("repo_id", row.get("model_id", row.get("hf_repo_id", "")))
        hf_links = re.findall(r"https://huggingface\.co/([\w.-]+/[\w.-]+)", doc)
        if not hub and hf_links:
            hub = hf_links[0]
        pins = re.findall(r"(?<![0-9a-f])[0-9a-f]{40}(?![0-9a-f])", doc, re.I)
        revision = str(row.get("revision") or (pins[0] if len(set(pins)) == 1 and hf_links else ""))
        matching = {(model_id, sha) for model_id, sha in downloads
                    if model_id == hub or not hub and model_stem(model_id.split("/")[1]).startswith(model_stem(name))}
        if len(matching) == 1:
            resolved_id, resolved_pin = next(iter(matching))
            hub, revision = hub or resolved_id, revision or resolved_pin
        # A trained comparison model need not acquire pretrained weights.
        external = (hub or ("models", name) in explicit or
                    implementation["status"] in {"load-and-inference-candidate", "file-reader-without-inference"})
        if not external:
            results[name] = {"status":"verify-weight-role", "declared_in":implementation["declared_in"]}
            continue
        fields = {
            "Hub ID":bool(re.fullmatch(r"[\w.-]+/[\w.-]+", str(hub))),
            "weight revision":bool(re.fullmatch("[a-fA-F0-9]{40}", revision)),
            "source URL":bool(re.search(r"https?://(?:www\.)?(?:github\.com|gitlab\.com)/", str(row.get("source_url","")) + " " + doc)),
            "source commit":bool(re.fullmatch(r"[a-fA-F0-9]{40}", str(row.get("source_commit",""))) or
                                 re.search(r"(?:github|gitlab)\.com/[^\s)`]+(?:@|/tree/|/commit/)[a-fA-F0-9]{40}", doc)),
            "license":bool(row.get("license") or re.search(r"\b(?:Apache|MIT|BSD|CC-BY|GPL)\b", doc, re.I)),
            "memory":bool(row.get("memory") or re.search(r"\d+(?:\.\d+)?\s*(?:[GM]i?B)", doc, re.I)),
            "offline option":bool(row.get("offline_arg") or
                                  re.search(r"--(?:model|checkpoint|weight)s?-(?:root|dir|path)\b", doc) or
                                  (hub, revision) in downloads and re.search(r"\b(?:HF_HOME|HF_HUB_CACHE)\b", readme)),
        }
        missing = [key for key, ok in fields.items() if not ok]
        results[name] = {"repo_id":hub, "revision":revision, "missing_or_unresolved":missing}
        if missing:
            finding("error", "model.acquisition", f"{name}: source/config and model-specific README evidence "
                    "does not resolve " + ", ".join(missing), implementation["declared_in"] + ["README.md"])
        if implementation["status"] == "source-candidate":
            finding("warning", "model.inference", f"{name}: identify the weight loader and forward call on this model's route",
                    implementation["locations"])
    uncertain = [k for k, row in results.items() if row.get("status") == "verify-weight-role"]
    if uncertain:
        finding("warning", "model.weight_role", "Verify trained-from-scratch versus external weights and acquisition for: " +
                ", ".join(uncertain), ["configs/", "README.md"])
    return results


def audit_release(repo, tracked, ignore_check, *, archived_zh=None):
    """tracked maps git ls-files names to modes; ignore_check verifies repository rules."""
    findings = []
    def finding(severity, code, message, paths):
        findings.append(dict(severity=severity, code=code, message=message, paths=list(paths)))

    configs = repo / "configs"
    if configs.is_dir() and configs.resolve() == configs:
        for path in sorted(configs.glob("*.local.*")):
            name = "configs/" + path.name
            if name not in tracked and not ignore_check(name):
                finding("error", "config.unprotected", "Local override lacks a tracked repository ignore rule", [name])
    files, texts, private_refs, outer_refs = {}, {}, defaultdict(list), defaultdict(list)
    for rel, mode in sorted(tracked.items()):
        path = local_file(repo, rel) if mode in ("100644", "100755") else None
        if not path:
            finding("error", "tracked.unavailable", "Tracked path missing, linked, conflicted, or non-regular", [rel])
            continue
        files[rel] = path
        size = path.stat().st_size
        if size >= 50 * 1024**2:
            blocked = size >= 100 * 1024**2
            finding("error" if blocked else "warning", "size.limit" if blocked else "size.large",
                    f"{size / 1024**2:.2f} MiB; review repository size and compressed subset policy", [rel])
        if re.search(r"^configs/.*\.local\.", rel):
            finding("error", "config.private_tracked", "Machine override appears in the tracked index", [rel])
        if (rel in ("README.md", "pyproject.toml") or path.suffix.lower() in TEXT or
                rel.startswith("configs/") and path.suffix.lower() in {".csv", ".tsv", ".xml", ".properties"} or
                rel.startswith(("src/", "scripts/", "configs/")) and not path.suffix):
            try:
                # Inspect long logs/data tables as streams. Keep only code/config/required docs in memory.
                keep = (rel.endswith(".py") and rel.startswith(("scripts/", "examples/", "src/")) or
                        rel.startswith("configs/") or rel in ("README.md", "pyproject.toml",
                        "data/datasets_metadata.json", "data/manifest.json"))
                lines = []
                with path.open(encoding="utf-8-sig") as fh:
                    for n, line in enumerate(fh, 1):
                        imp = EXTERNAL_IMPORT.search(line) if rel.endswith(".py") else None
                        if (PATH_RULE.search(line) or rel == "README.md" and LOCAL_README.search(line) or
                                imp and not any(p.startswith("src/" + imp[1] + "/") or p == "src/" + imp[1] + ".py"
                                                for p in tracked)):
                            private_refs[rel].append(n)
                        if OUTER_RUN.search(line) and (rel.startswith(("src/", "scripts/")) or rel == "README.md"):
                            outer_refs[rel].append(n)
                        if keep:
                            lines.append(line)
                if keep:
                    texts[rel] = "".join(lines)
            except UnicodeError:
                finding("warning", "text.encoding", "Text encoding could not be inspected as UTF-8", [rel])
    if private_refs:
        finding("error", "paths.private", "Tracked source/config/document references a machine/shared path, "
                "unpublished module or untracked override. Inspect each location for runtime impact.",
                [f"{p}:" + ",".join(map(str, lines)) for p, lines in private_refs.items()])
    for match in re.finditer(r"\[[^\]\n]*\]\(\s*(?:<([^>\n]+)>|([^\s)]+))", texts.get("README.md", "")):
        target = (match.group(1) or match.group(2)).split("#", 1)[0]
        if not target or target.startswith("//") or re.match(r"^(https?|mailto):", target, re.I):
            continue
        target = unquote(target.partition("?")[0]).removeprefix("./").rstrip("/")
        if target in ("", "."):
            continue
        if target not in tracked and not any(p.startswith(target + "/") for p in tracked):
            line = texts["README.md"].count("\n", 0, match.start()) + 1
            finding("error", "readme.untracked_link", f"Local link is outside the public inventory: {target}",
                    [f"README.md:{line}"])
    if outer_refs:
        finding("warning", "paths.outer_runs", "Outer run-directory references. Trace required inputs separately "
                "from output destinations and optional replay.", [f"{p}:" + ",".join(map(str, lines)) for p, lines in outer_refs.items()])
    declared, explicit, model_rows = config_inventory(texts, finding)
    counts = {path: max(map(int, hits)) for path, text in texts.items()
              if path.startswith("configs/") or path == "README.md"
              if (hits := re.findall(r"\b(\d{1,4})\s+(?:complete\s+)?external\s+baselines?\b", text, re.I))}
    for path, count in counts.items():
        if count > len(declared["baselines"]):
            finding("warning", "baselines.coverage", f"Protocol mentions {count} external baselines; "
                    f"only {len(declared['baselines'])} method IDs (including controls) were enumerated "
                    "from tracked configs. Reconcile the reference table and register each comparator.", [path])
    data = dataset_check(files, texts, declared["datasets"], finding)
    sources = code_evidence(texts, declared, explicit, finding)
    if not any(declared[k] for k in ("baselines", "models")):
        finding("warning", "config.scope", "No machine-readable methods or models found; reconcile every paper table", ["configs/"])
    weights = acquisitions(sources["models"], model_rows, explicit, texts.get("README.md",""), finding)
    extras = []
    try:
        pkg = tomllib.loads(texts.get("pyproject.toml", ""))["project"]
        extras = sorted(pkg.get("optional-dependencies", {}))
    except (KeyError, ValueError, TypeError):
        finding("error", "package.pyproject", "Missing or invalid pyproject.toml [project]", ["pyproject.toml"])
    quick = "examples/quickstart.py"
    examples = [p for p in files if p.startswith("examples/") and p.endswith(".py")]
    scripts = [p for p in files if p.startswith("scripts/") and p.endswith(".py") and
               not PurePosixPath(p).name.startswith(("_", "prepare_", "download_", "verify_", "check_", "audit_"))]
    for rel in ("README.md", ".gitignore", quick):
        if rel not in files or not files[rel].stat().st_size:
            message = "Missing or empty required tracked file"
            if rel == quick and examples:
                message += "; alternative examples: " + ", ".join(examples)
            finding("error", "release.required", message, [rel])
    if not scripts:
        finding("error", "release.experiments", "No tracked Python experiment entry points identified", ["scripts/"])
    manuals = {"README.md": texts.get("README.md", "")}
    # A private archive copy explicitly opts into the translated README checks.
    if archived_zh is not None:
        zh = "README.zh-CN.md"
        translated = local_file(repo, zh)
        if zh in tracked or not ignore_check(zh):
            finding("error", "readme.local", "Ignore the local translation in the code repository", [zh])
        if os.path.lexists(repo / zh) and (not translated or
                translated.read_bytes().replace(b"\r\n", b"\n") != archived_zh.read_bytes().replace(b"\r\n", b"\n")):
            finding("error", "readme.archive_mismatch", "Local translation differs from private archive",
                    [zh, "archive/" + zh])
        manuals[zh] = archived_zh.read_text(encoding="utf-8-sig")
    documented, commands = {}, {}
    for path, text in manuals.items():
        documented[path] = sorted(p for p in scripts if p in text)
        modules = set(re.findall(r"\bpython(?:3)?\s+(?:-B\s+)?-m\s+([a-zA-Z_]\w*(?:\.\w+)+)", text))
        commands[path] = sorted(m for m in modules if "src/" + m.replace(".", "/") + ".py" in files or
                                m.replace(".", "/") + ".py" in files)
        if not any(p in text for p in examples) or not (documented[path] or commands[path]):
            finding("error", "readme.commands", "Document quickstart and full experiment command paths", [path])
    if archived_zh is not None and (documented["README.md"] != documented[zh] or commands["README.md"] != commands[zh]):
        finding("warning", "readme.parity", "English and Chinese documentation name different experiment entry points", list(manuals))
    evidence = {"tracked_files":len(tracked), "data":data, "implementations":sources, "model_acquisition":weights,
                "optional_dependencies":extras, "documented_scripts":documented, "documented_modules":commands, "examples":examples,
                "scope":"Static candidates require paper-table reconciliation, isolated registry imports, "
                         "weight-load/forward checks, and end-to-end execution."}
    return {"findings":findings, "evidence":evidence}
