"""Exercise push decisions without contacting a remote or mutating a repository."""
import os
from pathlib import Path
import unittest
from unittest.mock import patch

import push_checked as checked


class CheckedPush(unittest.TestCase):
    def setUp(self):
        self.repo = Path(__file__).resolve().parent
        self.base, self.head = "a" * 40, "b" * 40
        self.url = "https://example.invalid/repo.git"
        self.ref = "refs/heads/paper"
        self.tips = [self.base, self.head]
        self.pushes = []
        self.values = {
            ("rev-parse", "--show-toplevel"): str(self.repo),
            ("rev-parse", "HEAD"): self.head,
            ("merge-base", "--is-ancestor", self.base, self.head): "",
            ("rev-list", "--merges", f"{self.base}..{self.head}"): "",
            ("remote",): "origin",
            ("check-ref-format", self.ref): "",
            ("symbolic-ref", "HEAD"): "refs/heads/local",
            ("remote", "get-url", "--all", "origin"): self.url,
            ("remote", "get-url", "--push", "--all", "origin"): self.url,
            ("config", "--bool", "--default=false", "remote.origin.mirror"): "false",
        }
        self.upstream = "origin\t" + self.ref
        self.enterContext(patch.dict(os.environ, {}, clear=True))
        self.enterContext(patch.object(checked, "git", self.git))

    def git(self, repo, *args):
        self.assertEqual(repo, self.repo)
        if args[0] == "for-each-ref":
            return self.upstream
        if args[0] == "ls-remote":
            self.assertEqual(args[1:], ("--refs", "origin", self.ref))
            tip = self.tips.pop(0)
            return f"{tip}\t{self.ref}" if tip else ""
        if args[0] == "push":
            self.pushes.append(args[1:])
            return ""
        return self.values[args]

    def finish(self, apply=True):
        return checked.push_checked(self.repo, self.base, self.head, "origin", "paper", apply=apply)

    def test_preview_and_already_pushed(self):
        self.assertEqual(self.finish(False)["status"], "ready")
        self.assertEqual(self.finish()["status"], "already_pushed")
        self.assertEqual(self.pushes, [])

    def test_pins_one_commit_and_checks_remote(self):
        self.assertEqual(self.finish()["status"], "pushed")
        self.assertEqual(self.pushes, [("--no-follow-tags", "--recurse-submodules=no",
                                        "origin", f"{self.head}:{self.ref}")])
        self.assertEqual(self.tips, [])

    def test_missing_or_changed_upstream(self):
        for tip in ("", "c" * 40):
            self.tips = [tip]
            with self.assertRaises(ValueError):
                self.finish()
        self.upstream = "origin\trefs/heads/other"
        with self.assertRaises(ValueError):
            self.finish()
        self.assertEqual(self.pushes, [])

    def test_unreviewed_target_or_history(self):
        for key, value in [(("rev-parse", "HEAD"), self.base),
                           (("remote", "get-url", "--push", "--all", "origin"), self.url + "\nother"),
                           (("config", "--bool", "--default=false", "remote.origin.mirror"), "true"),
                           (("rev-list", "--merges", f"{self.base}..{self.head}"), "c" * 40)]:
            with self.subTest(key=key), patch.dict(self.values, {key: value}), self.assertRaises(ValueError):
                self.finish()
        self.assertEqual(self.pushes, [])
        self.assertEqual(self.tips, [self.base, self.head])

    def test_unconfirmed_push_is_not_repeated(self):
        self.tips = [self.base, self.base]
        with self.assertRaisesRegex(ValueError, "could not be confirmed"):
            self.finish()
        self.assertEqual(len(self.pushes), 1)


if __name__ == "__main__":
    unittest.main()
