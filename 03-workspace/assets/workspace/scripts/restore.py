"""Rebuild a paper, check research inputs or restore private snapshots. Never reset a checkout."""
from __future__ import annotations

import argparse
from datetime import datetime
from pathlib import Path
import re
import subprocess
import sys
import tarfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from recovery import snapshots as s
from recovery.github_release import check_code, downloads


def verify_code(cfg, restore_readme=False):
    pin = check_code(ROOT, cfg)
    code = ROOT / cfg["code"]
    s.require(not s.git(code, "status", "--porcelain", "--untracked-files=no"),
              "Tracked code has changed since checkout")
    if restore_readme:
        readme = s.local(ROOT, "archive/README.zh-CN.md")
        name = "README.zh-CN.md"
        s.require(readme.is_file() and s.git(code, "check-ignore", name) == name,
                  "Local translation must exist in the archive and be ignored by the code repository")
        with readme.open("rb") as src:
            s.install(s.local(code, name), src, s.sha(readme))
    print("Code at", pin, flush=True)
    return pin


def resolve_mode(mode, version):
    edition = bool(version and re.fullmatch(s.EDITION, version))
    if mode is None:
        mode = "paper" if edition else "assets" if version else "research"
    if version:
        s.require(mode != "research" and edition == (mode == "paper"),
                  "Use a paper date for paper mode or an archive tag for assets, archive, pdf or full")
    return mode


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--mode", choices=["paper", "research", "full", "assets", "archive", "pdf"],
                   help="Default: research. With a version: paper for dates or assets for release tags.")
    p.add_argument("--output", type=Path, help="New or empty build directory, default working/paper-build/<time>")
    p.add_argument("--cache", type=Path, default=ROOT / "working/downloads", help="Verified release download cache")
    p.add_argument("--offline", action="store_true", help="Refuse network access and read the cache only")
    p.add_argument("--target", type=Path, help="Separate data destination for assets, archive or pdf modes")
    p.add_argument("--version", help="YYYYMMDDvN Git edition or inclusive private archive tag")
    p.add_argument("--paper", help="Limit --mode pdf to one registered manuscript, e.g. papers/VenueA")
    p.add_argument("--restore-local-readme", action="store_true", help="Recover ignored README.zh-CN.md")
    args = p.parse_args()
    cfg = s.config(ROOT)
    mode = resolve_mode(args.mode, args.version)
    s.require(args.paper is None or mode == "pdf", "--paper filters --mode pdf only")
    s.require(not args.restore_local_readme or mode in ("research", "full"),
              "--restore-local-readme requires research or full mode")
    data_only = mode in {"archive", "pdf", "assets"}
    s.require(not args.target or data_only, "Use --target only for archive, pdf or assets")
    s.require(not args.output or not data_only, "Use --output only for builds")
    if not data_only:
        out = s.safe_output(ROOT, cfg, args.output or ROOT / "working/paper-build" /
                            datetime.now().strftime("%Y%m%d-%H%M%S-%f"))
        s.require(not out.exists() or (out.is_dir() and not any(out.iterdir())), "Use an empty build directory")
        for script in (["paper.py"] if mode == "paper" else ["paper.py", "evidence.py"]):
            s.require(s.local(ROOT, "scripts/recovery/" + script).is_file(),
                      f"This project needs a scripts/recovery/{script} adapter first")
    if mode in ("research", "full"):
        pin = verify_code(cfg, args.restore_local_readme)
    if data_only or mode == "full":
        chain = s.through(s.snapshots(ROOT, cfg), args.version)
        s.require(chain, "No archive manifests. Use --mode research for Git-only recovery.")
        if mode == "full" and args.version and not chain[-1].get("legacy"):
            edition = s.local(ROOT, "archive/paper/edition.json")
            s.require(chain[-1]["code_commit"] == pin and chain[-1].get("edition_sha256") ==
                      (s.sha(edition) if edition.is_file() else None),
                      "Use the matching private release checkout for full recovery or use --mode assets")
        cache = s.safe_output(ROOT, cfg, args.cache)
        destination = s.safe_output(ROOT, cfg, args.target) if args.target else ROOT
        if args.target:
            s.require(not destination.is_relative_to(cache) and not cache.is_relative_to(destination),
                      "Keep cache and target separate")
        count = s.restore(ROOT, cfg, chain, cache, downloads(ROOT, cfg, args.offline), mode, destination,
                          args.paper)
        print("Checked entries:", count, "through", chain[-1]["tag"], "in", destination, flush=True)
        if data_only:
            return

    def run(script, *flags):
        subprocess.run([sys.executable, "-I", "-B", str(ROOT / "scripts/recovery" / script), *flags],
                       cwd=ROOT, check=True)

    if mode != "paper":
        run("evidence.py", *(["--full"] if mode == "full" else []))
    flags = [] if mode == "paper" else ["--redraw"]
    if args.version and mode == "paper":
        flags.extend(["--version", s.edition_id(args.version)])
    run("paper.py", "--output", str(out), *flags)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError, KeyError, EOFError, tarfile.TarError,
            subprocess.SubprocessError) as exc:
        sys.exit(f"Recovery stopped: {exc}")
