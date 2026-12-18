"""Resolve the one active, local knowledge library without initializing it."""
import os
from pathlib import Path

SKILL = Path(__file__).resolve().parent
DEFAULT = SKILL / "library"


def home() -> Path:
    path = Path(os.getenv("PAPER_WORKFLOW_HOME") or DEFAULT).expanduser()
    if not path.is_absolute():
        raise ValueError("PAPER_WORKFLOW_HOME must be an absolute path")
    root = path.resolve()
    if path.is_symlink() or (root.exists() and not root.is_dir()):
        raise ValueError("Use a private directory without links")
    if path == DEFAULT:
        if root != DEFAULT:
            raise ValueError("The local library cannot be redirected")
    elif any(p == SKILL or (p / "SKILL.md").is_file() or (p / ".git").exists()
             for p in (root, *root.parents)):
        raise ValueError("Use the default library or a directory outside skills and repositories")
    return root


def local(relative: str) -> Path:
    """Use only plain library-relative paths, also when a parent is a junction."""
    base = home()
    path = Path(relative)
    target = base / path
    if (not path.parts or path.anchor or ".." in path.parts or ":" in relative
            or target.is_symlink() or target.resolve() != target):
        raise ValueError("Invalid path inside local library")
    return target


if __name__ == "__main__":
    print(home())
