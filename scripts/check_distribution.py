"""Read-only checks on the staged public tree. Review text diffs separately."""
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT).decode("utf-8")


def main():
    if Path(git("rev-parse", "--show-toplevel").strip()).resolve() != ROOT:
        raise SystemExit("Run this check in the skill repository")
    names = set(git("ls-files", "-z").split("\0")) - {""}
    ignored = set(git("ls-files", "-ci", "--exclude-from=.gitignore", "-z").split("\0")) - {""}
    patterns = git("show", ":.gitignore").splitlines()
    if "/library/" not in patterns or "library/example.md" not in git(
            "check-ignore", "--no-index", "library/example.md"):
        raise SystemExit("The local library must be ignored in the working tree and the index")
    unreviewed = set(ignored)
    for name in names:
        path = Path(name)
        if (path.parts[0].casefold() in {"private", "library", ".paper-workflow"}
                or (path.suffix not in {".md", ".py", ".yaml", ".cjs"}
                    and name not in {".gitignore", "LICENSE", "02-figures/style-picker/picker.html"})):
            unreviewed.add(name)
    for record in git("ls-files", "--stage", "-z").split("\0"):
        if record and not record.startswith(("100644 ", "100755 ")):
            unreviewed.add(record.split("\t", 1)[-1])
    if unreviewed:
        raise SystemExit("Review these indexed paths before publication:\n" + "\n".join(sorted(unreviewed)))
    print(f"{len(names)} indexed files. No tracked library or unexpected file types. Review content separately.")


if __name__ == "__main__":
    main()
