#!/usr/bin/env python3
"""Export tracked worktree bytes, or exercise that export in a disposable OS environment."""
import argparse
import csv
import json
import math
import os
from pathlib import Path, PureWindowsPath
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import venv

sys.dont_write_bytecode = True


def within(root, name):
    """Reject traversal, drive paths, symlinks and Windows junctions before reading."""
    if not isinstance(name, str) or not name or "\\" in name or PureWindowsPath(name).drive:
        raise ValueError(f"expected a repository-relative path: {name!r}")
    parts = name.split("/")
    if any(p in {"", ".", ".."} or p.casefold() == ".git" or ":" in p for p in parts):
        raise ValueError(f"unsafe relative path: {name!r}")
    target = root
    for part in parts:
        target /= part
        if os.path.lexists(target):
            info = target.lstat()
            if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
                raise ValueError(f"linked path requires separate materialization: {name}")
    return target


def export(repo):
    from audit_workspace_layout import AuditError, public_index

    repo = repo.resolve(strict=True)
    temp_root = Path(tempfile.gettempdir()).resolve()
    if temp_root == repo or repo in temp_root.parents:
        raise ValueError("the system temporary directory must be outside the source repository")
    with public_index(repo) as (tracked, _):
        if not tracked:
            raise ValueError("empty public Git index")
        sources = []
        for name, mode in tracked.items():
            source = within(repo, name)
            if mode not in {"100644", "100755"} or not source.is_file():
                raise AuditError(f"missing, linked, or unsupported index entry: {name}")
            if name.startswith("configs/") and ".local." in source.name:
                raise ValueError(f"private override is tracked: {name}")
            sources.append((name, source, mode))
        dest = Path(tempfile.mkdtemp(prefix="paper-release-", dir=temp_root))
        try:
            for name, source, mode in sources:
                target = dest / name
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source, target)
                target.chmod(0o755 if mode == "100755" else 0o644)
        except BaseException:
            shutil.rmtree(dest)
            raise
        print(dest)


def command(recipe, key, checkout):
    argv = recipe.get(key)
    if not isinstance(argv, list) or not argv or not all(isinstance(a, str) for a in argv):
        raise ValueError(f"{key} must contain a script path and its arguments as a JSON array")
    script = within(checkout, argv[0])
    if not script.is_file() or script.suffix != ".py":
        raise ValueError(f"{key} must start with a Python script in the export")
    return [str(script), *argv[1:]]


def check_table(checkout, spec, outputs):
    """Check the main method and comparator rows in a named, newly produced table."""
    if not isinstance(spec, dict) or spec.get("path") not in outputs:
        raise ValueError("table check must reference an expected output")
    wanted = spec.get("methods")
    metrics = spec.get("metric_columns")
    column = spec.get("method_column")
    if (not isinstance(column, str) or not isinstance(wanted, list)
            or not all(isinstance(m, str) and m for m in wanted) or len(set(wanted)) < 2
            or not isinstance(metrics, list) or not metrics or not all(isinstance(m, str) and m for m in metrics)):
        raise ValueError("table check needs a method column, two distinct method IDs and metrics")
    path = within(checkout, spec["path"])
    observed = set()
    with path.open(encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh, delimiter="\t" if path.suffix.lower() == ".tsv" else ",")
        if not {column, *metrics}.issubset(reader.fieldnames or ()):
            raise ValueError(f"missing expected columns in {path.name}")
        for row in reader:
            if row[column] in wanted:
                if not all(row.get(key) and math.isfinite(float(row[key])) for key in metrics):
                    raise ValueError(f"non-finite metric in {path.name}: {row[column]}")
                observed.add(row[column])
    if observed != set(wanted):
        raise ValueError(f"missing method rows in {path.name}: {sorted(set(wanted) - observed)}")
    print(f"Verified {path.name}: {', '.join(wanted)}; metrics {', '.join(metrics)}")


def run(args):
    checkout = args.checkout.resolve(strict=True)
    if any(os.path.lexists(p / ".git") for p in [checkout, *checkout.parents]):
        raise ValueError("run requires an exported directory outside every Git worktree")
    recipe = json.loads(args.recipe.read_text(encoding="utf-8-sig"))
    if not isinstance(recipe, dict):
        raise ValueError("recipe must be a JSON object")
    package = recipe.get("package", "")
    extras = recipe.get("extras", [])
    if not isinstance(package, str) or not re.fullmatch(r"[A-Za-z_]\w*(\.[A-Za-z_]\w*)*", package):
        raise ValueError("invalid import package")
    if not isinstance(extras, list) or not all(isinstance(x, str) and re.fullmatch(r"[\w.-]+", x) for x in extras):
        raise ValueError("invalid extras")
    keys = ["quickstart", "data_check"]
    if "registry_check" in recipe:
        keys.append("registry_check")
    steps = {k: command(recipe, k, checkout) for k in [*keys, "smoke"]}
    outputs = recipe.get("outputs")
    if not isinstance(outputs, list) or not outputs:
        raise ValueError("outputs must list the new evaluation tables or other result files")
    for name in outputs:
        if within(checkout, name).exists():
            raise ValueError(f"expected a clean export; output already exists: {name}")
    wheels = args.wheelhouse.resolve(strict=True) if args.wheelhouse else None
    with tempfile.TemporaryDirectory(prefix="paper-venv-") as tmp:
        base = Path(tmp)
        envdir = base / "venv"
        venv.EnvBuilder(with_pip=True).create(envdir)
        python = envdir / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        allowed = {"PATH", "SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT", "LANG", "LC_ALL",
                   "SSL_CERT_FILE", "REQUESTS_CA_BUNDLE"}
        env = {k: v for k, v in os.environ.items() if k.upper() in allowed}
        for key in ("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "XDG_CACHE_HOME",
                    "HF_HOME", "TORCH_HOME", "TMP", "TEMP", "TMPDIR"):
            directory = base / key.lower()
            directory.mkdir(exist_ok=True)
            env[key] = str(directory)
        env.update(PATH=str(python.parent) + os.pathsep + env.get("PATH", ""),
                   VIRTUAL_ENV=str(envdir), PYTHONNOUSERSITE="1", PYTHONDONTWRITEBYTECODE="1",
                   PIP_CONFIG_FILE=os.devnull, PIP_DISABLE_PIP_VERSION_CHECK="1", PIP_NO_CACHE_DIR="1")
        if wheels:
            env.update(PIP_NO_INDEX="1", PIP_FIND_LINKS=wheels.as_uri())
        def invoke(*argv):
            subprocess.run([str(python), "-E", "-s", "-B", *argv], cwd=checkout, env=env, check=True)

        target = ".[" + ",".join(extras) + "]" if extras else "."
        invoke("-m", "pip", "install", target)
        # Import outside the checkout, without any ambient editable package.
        code = ("import importlib,pathlib,sys; m=importlib.import_module(sys.argv[1]); "
                "files=[m.__file__] if getattr(m,'__file__',None) else list(m.__path__); "
                "assert files and all(pathlib.Path(p).resolve().is_relative_to("
                "pathlib.Path(sys.prefix).resolve()) for p in files), files; print(files)")
        subprocess.run([str(python), "-I", "-B", "-c", code, package], cwd=base, env=env, check=True)
        for key, argv in steps.items():
            if key == "smoke" and any(within(checkout, n).exists() for n in outputs):
                raise ValueError("an expected smoke output was created by an earlier step")
            print(f"Running {key}: {argv[0]}", flush=True)
            invoke(*argv)
        for name in outputs:
            output = within(checkout, name)
            if not output.is_file() or output.stat().st_size == 0:
                raise ValueError(f"missing or empty smoke output: {name}")
            print(f"Produced {name} ({output.stat().st_size} bytes)")
        checks = recipe.get("table_checks", [])
        if not isinstance(checks, list):
            raise ValueError("table_checks must be a JSON array")
        for spec in checks:
            check_table(checkout, spec, outputs)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    exp = commands.add_parser("export", help="make a new temporary copy of public tracked files")
    exp.add_argument("--repo", type=Path, required=True)
    check = commands.add_parser("run", help="execute trusted public scripts inside the caller's clean OS environment")
    check.add_argument("--checkout", type=Path, required=True)
    check.add_argument("--recipe", type=Path, required=True)
    check.add_argument("--wheelhouse", type=Path, help="use only this prepared wheel directory for pip index lookup")
    args = parser.parse_args()
    try:
        if args.action == "export":
            export(args.repo)
        else:
            run(args)
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as exc:
        parser.exit(1, f"Cold start failed: {exc}\n")


if __name__ == "__main__":
    main()
