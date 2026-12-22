"""Run the non-publishing regression suite, including the installed project tools."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import audit_workspace_layout as audit
import init_workspace as init

# Historical commit round trips use a separate, explicitly authorized test suite.
MODULES = ("test_init_workspace", "test_paper_commit.PaperSources", "test_push_checked", "test_private_layout",
           "test_paper_pdfs", "test_workspace", "test_migrate_workspace", "test_submission_flow")


def main():
    for key in list(os.environ):
        if key.upper().startswith("GIT_") or key.upper() in ("GH_TOKEN", "GITHUB_TOKEN"):
            os.environ.pop(key)
    os.environ.update(GIT_ALLOW_PROTOCOL="", GIT_TERMINAL_PROMPT="0", PYTHONDONTWRITEBYTECODE="1")
    suite = unittest.defaultTestLoader.loadTestsFromNames(MODULES)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    with tempfile.TemporaryDirectory(prefix="paper-installed-") as tmp:
        root = Path(tmp).resolve() / "临时 项目"
        cfg = init.configuration("example/study", "Demo", "https://github.com/example/Demo.git",
                                 "papers/VenueB", "Demo_VenueB")
        init.seed(root, cfg, True)
        audit.stdout(audit.git(root, "init", "-q"))
        for args in (("scripts/archive.py", "status", "--quick", "--json"),
                     ("-m", "unittest", "discover", "-s", "tests", "-v")):
            subprocess.run([sys.executable, "-X", "utf8", "-I", "-B", *args], cwd=root, check=True)
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(main())
