"""GitHub Releases transport. Publication is explicit, resumable and never deletes assets."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import subprocess
import tempfile
import time

from .snapshots import (asset, check_asset, check_deliveries, git, identifier, install, io_root,
                        local, manifest_path, paper_registry, require, sha, snapshots, stage_path, verify_stage)


def check_code(root, cfg, clean=False):
    code = local(root, cfg["code"])
    require(Path(git(root, "rev-parse", "--show-toplevel")).resolve() == root and
            Path(git(code, "rev-parse", "--show-toplevel")).resolve() == code,
            "Initialize the code submodule with git submodule update --init --recursive")
    entry = git(root, "ls-tree", "HEAD", "--", cfg["code"]).split()
    require(len(entry) == 4 and entry[:2] == ["160000", "commit"] and
            entry[2] == git(code, "rev-parse", "HEAD"), "Submodule does not match its committed pin")
    require(git(code, "remote", "get-url", "origin") == cfg["code_url"] and
            git(root, "config", "-f", ".gitmodules", "submodule." + cfg["code"] + ".url") == cfg["code_url"],
            "Code repository remote differs from workspace configuration")
    if clean:
        require(not git(root, "status", "--porcelain=v1", "--untracked-files=all") and
                not git(code, "status", "--porcelain=v1", "--untracked-files=all"),
                "Resolve edits, commit the intended manifest and push the private branch first")
    return entry[2]


class GitHub:
    def __init__(self, root, cfg):
        try:
            import requests
        except ImportError:
            raise RuntimeError("Remote operations need requests. Install scripts/recovery/requirements.txt.") from None
        self.requests = requests
        self.root, self.cfg = root, cfg
        self.api = "https://api.github.com/repos/" + cfg["repository"]
        token = os.getenv("GH_TOKEN") or os.getenv("GITHUB_TOKEN")
        if not token:
            result = subprocess.run(["git", "credential", "fill"], cwd=root,
                                    input="protocol=https\nhost=github.com\npath=" + cfg["repository"] + ".git\n\n",
                                    text=True, capture_output=True, timeout=45,
                                    env={**os.environ, "GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "never"})
            token = dict(x.split("=", 1) for x in result.stdout.splitlines() if "=" in x).get("password")
        require(token, "Configure Git HTTPS credentials, GH_TOKEN or GITHUB_TOKEN")
        self.headers = {"Authorization": "Bearer " + token, "Accept": "application/vnd.github+json"}
        self.repo = self.private()
        self.checked = {}

    def request(self, method, path, *, missing=False, upload=False, **kwargs):
        host = "https://uploads.github.com/repos/" + self.cfg["repository"] if upload else self.api
        headers = {**self.headers, **kwargs.pop("headers", {})}
        # Retry reads only. A write may have reached GitHub despite a lost response.
        attempts = 4 if method == "GET" else 1
        for attempt in range(attempts):
            try:
                with self.requests.request(method, host + path, headers=headers, timeout=(20, 180),
                                           allow_redirects=False, **kwargs) as r:
                    if r.status_code == 404 and missing:
                        return None
                    if r.status_code in (200, 201):
                        return r.json()
                    if r.status_code not in (502, 503, 504) or attempt + 1 == attempts:
                        raise ValueError(f"GitHub {method} failed (HTTP {r.status_code})")
            except self.requests.RequestException:
                if attempt + 1 == attempts:
                    raise RuntimeError(f"GitHub {method} failed. Check connectivity and retry the same tag.") from None
            time.sleep(2 ** attempt)

    def private(self):
        repo = self.request("GET", "")
        require(repo["private"] is True and repo["full_name"] == self.cfg["repository"] and
                repo["id"] == self.cfg.get("repository_id", repo["id"]),
                "Refusing a public or different research repository")
        return repo

    def pages(self, path):
        page = 1
        while True:
            batch = self.request("GET", f"{path}?per_page=100&page={page}")
            yield from batch
            if len(batch) < 100:
                return
            page += 1

    def release(self, tag):
        release = self.request("GET", "/releases/tags/" + identifier(tag), missing=True)
        if release is not None:
            require(not release["draft"] and release["tag_name"] == tag, "Unexpected release")
        return release

    def assets(self, release):
        return {f["name"]: f for f in self.pages(f'/releases/{int(release["id"])}/assets')}

    @staticmethod
    def match(info, item):
        check_asset(item)
        require(info and info["state"] == "uploaded" and info["name"] == item["name"] and
                info["size"] == item["bytes"] and info.get("digest") == "sha256:" + item["sha256"],
                "Missing, unfinished or changed GitHub asset: " + item["name"])

    def verify(self, tag, items):
        if tag not in self.checked:
            release = self.release(tag)
            require(release, f"Release {tag} is not published")
            self.checked[tag] = self.assets(release)
        listing = self.checked[tag]
        for item in items:
            self.match(listing.get(item["name"]), item)
        return listing

    def verify_branch(self, root, cfg):
        require(git(root, "remote", "get-url", "origin") ==
                "https://github.com/" + cfg["repository"] + ".git", "Unexpected private origin")
        branch = self.private()["default_branch"]
        remote = self.request("GET", "/git/ref/heads/" + branch)
        head = git(root, "rev-parse", "HEAD")
        require(remote["object"]["sha"] == head, "Private default branch does not point at HEAD")
        pin = check_code(root, cfg, clean=True)
        # Do not pass private API credentials to a different repository's upstream.
        result = subprocess.run(["git", "-C", str(root / cfg["code"]), "ls-remote", "origin"],
                                capture_output=True, timeout=90, env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
        advertised = {line.split(b"\t")[0].decode("ascii") for line in result.stdout.splitlines()
                      if b"\trefs/heads/" in line or b"\trefs/tags/" in line}
        reachable = pin in advertised
        if not result.returncode and not reachable:
            # A branch can advance after the pinned version. Only accept locally provable ancestry.
            reachable = any(subprocess.run(["git", "-C", str(root / cfg["code"]),
                                             "merge-base", "--is-ancestor", pin, tip],
                                            capture_output=True).returncode == 0 for tip in advertised)
        require(not result.returncode and reachable,
                "Cannot verify the code pin on its remote. Check connectivity and fetch current refs.")
        return head, pin

    def verify_history(self, records):
        """An ignored or local-only inventory cannot establish remote recovery."""
        paths = ["archive/workspace.json"]
        for r in records:
            if r.get("legacy"):
                paths.extend(("archive/manifest.json", "archive/history.json.gz", "archive/pdf.json"))
            else:
                paths.append(manifest_path(self.root, r["tag"]).relative_to(self.root).as_posix())
        for name in paths:
            require(git(self.root, "ls-files", "--error-unmatch", "--", name) == name,
                    f"Manifest is not in Git: {name}")
            require(local(self.root, name).read_bytes() == subprocess.check_output(
                    ["git", "-C", str(self.root), "show", "HEAD:" + name]), f"Uncommitted manifest: {name}")
        require(snapshots(self.root, self.cfg) == records, "Archive history has changed")

    def fetch_one(self, listing, item, cache):
        info = listing.get(item["name"])
        self.match(info, item)
        path = local(cache, item["name"])
        if path.exists():
            require(asset(path) == item, f"Corrupt cache entry: {path.name}. Choose a fresh --cache.")
            return path
        url = self.api + "/releases/assets/" + str(int(info["id"]))
        for attempt in range(4):
            try:
                # requests strips Bearer authentication on cross-host redirects.
                with self.requests.get(url, headers={**self.headers, "Accept": "application/octet-stream"},
                                       stream=True, timeout=(30, 180)) as response:
                    response.raise_for_status()
                    require(response.status_code == 200, "Expected complete asset data")
                    response.raw.decode_content = True
                    install(path, response.raw, item["sha256"], item["bytes"])
                    return path
            except (OSError, self.requests.RequestException, ValueError,
                    self.requests.packages.urllib3.exceptions.HTTPError) as exc:
                # Do not include signed redirect URLs, response bodies or access tokens in errors.
                failure = type(exc).__name__
                if getattr(exc, "response", None) is not None:
                    failure += f" (HTTP {exc.response.status_code})"
                if attempt != 3:
                    time.sleep(2 ** attempt)
        raise RuntimeError(f"Could not download or verify {path.name}: {failure}. Reuse the verified cache on retry.")

    def fetch(self, listing, items, cache):
        cache.mkdir(exist_ok=True, parents=True)
        with ThreadPoolExecutor(3) as pool:
            return list(pool.map(lambda item: self.fetch_one(listing, item, cache), items))

    def publish(self, records, apply):
        record = records[-1]
        tag = record["tag"]
        require(not record.get("legacy"), "Never republish a historical base")
        head, pin = self.verify_branch(self.root, self.cfg)
        self.verify_history(records)
        require(record["code_commit"] == pin, "Snapshot and code pin differ")
        edition = local(self.root, "archive/paper/edition.json")
        require(record.get("edition_sha256") == (sha(edition) if edition.is_file() else None),
                "Edition changed since preparation")
        for parent in records[:-1]:
            self.verify(parent["tag"], parent["parts"] + parent["pdfs"])
        items = record["parts"] + record["pdfs"]
        expected = {item["name"]: item for item in items}
        release = self.release(tag)
        tag_ref = self.request("GET", "/git/ref/tags/" + tag, missing=True)
        if release:
            self.checked.pop(tag, None)
            require(self.verify(tag, items).keys() == expected.keys(), "Unexpected published assets")
            require(tag_ref and tag_ref["object"]["sha"] == head, "Existing tag targets another commit")
            return "already published"
        require(not tag_ref, "Refusing to reuse an existing Git tag")
        drafts = [x for x in self.pages("/releases") if x["tag_name"] == tag]
        require(len(drafts) <= 1 and all(x["draft"] and x["target_commitish"] == head for x in drafts),
                "A different draft owns this tag")
        verify_stage(self.root, record)
        check_deliveries(io_root(self.root), paper_registry(self.cfg), record["files"], check_sources=False)
        present = self.assets(drafts[0]) if drafts else {}
        require(present.keys() <= expected.keys(), "Unrecognized files in the draft")
        for name, info in present.items():
            self.match(info, expected[name])
        if not apply:
            return "preview only"
        # Recheck private visibility and identity after the potentially long local verification.
        require(self.private()["id"] == self.repo["id"], "Research repository changed during verification")
        release = drafts[0] if drafts else self.request("POST", "/releases", json={
            "tag_name": tag, "target_commitish": head, "name": tag, "draft": True,
            "body": f"Private research snapshot. Parent: {record['parent'] or 'none'}. "
                    f"Code: {pin}. Restore with scripts/restore.py --version {tag}."})
        require(release["draft"] and release["tag_name"] == tag, "Expected a private draft")
        rid = int(release["id"])
        stage = stage_path(self.root, tag)
        for item in items:
            name = item["name"]
            if name not in present:
                path = local(stage, name)
                require(asset(path) == item, "Staged file changed")
                with path.open("rb") as src:
                    present[name] = self.request("POST", f"/releases/{rid}/assets", upload=True,
                        params={"name": name}, data=src, headers={"Content-Type": "application/octet-stream"})
            self.match(present[name], item)
        # Verify the uploaded bytes independently of the staging directory.
        with tempfile.TemporaryDirectory() as tmp:
            listing = self.assets(release)
            require(listing.keys() == expected.keys(), "Draft contents changed during upload")
            self.fetch(listing, items, Path(tmp))
        require(self.verify_branch(self.root, self.cfg) == (head, pin), "Branch changed during upload")
        self.verify_history(records)
        self.request("PATCH", f"/releases/{rid}", json={"draft": False})
        require(self.verify(tag, items).keys() == expected.keys(), "Unexpected published assets")
        require(self.request("GET", "/git/ref/tags/" + tag)["object"]["sha"] == head,
                "Verify the new tag before relying on this snapshot")
        return "published and downloaded"


def downloads(root, cfg, offline=False, remote=None):
    """A previously downloaded asset is usable only after checking its own manifest."""
    def fetch(tag, items, cache):
        nonlocal remote
        paths = [local(cache, check_asset(f)["name"]) for f in items]
        if all(p.is_file() and sha(p) == i["sha256"] for p, i in zip(paths, items)):
            return paths
        require(not offline, f"Missing or corrupt local cache for {tag}")
        remote = remote or GitHub(root, cfg)
        return remote.fetch(remote.verify(tag, items), items, cache)
    return fetch
