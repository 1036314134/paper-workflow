"""Local manuscript transactions. No Git writes, remote actions or automatic deletions."""
from contextlib import ExitStack
from copy import deepcopy
from datetime import date
import json
import os
from pathlib import Path
import re
import tempfile

from init_workspace import s
from paper_rules import BEGIN, END, PAPER_DIRS, STAGE, index_block, paper_ignore, allowed_in_paper_repo
from audit_workspace_layout import paper_pdf_references

CONFIG = "archive/workspace.json"
INDEX = "papers/README.md"
TEMPLATES = {".cls", ".bst", ".sty"}
DELIVERIES = {".pdf", ".zip", ".docx", ".doc", ".txt"}


def encoded(obj):
    return (json.dumps(obj, ensure_ascii=False, indent=2) + "\n").encode()


def read_file(path):
    s.require(path.resolve(strict=True) == path and s.ordinary(path).is_file()
              and not path.name.startswith(("~$", ".")) and path.stat().st_size,
              f"Expected nonempty regular input: {path}")
    return path.read_bytes()


def update(path, expected, data):
    if expected is None:
        with path.open("xb") as out:
            out.write(data)
        return
    s.require(path.read_bytes() == expected, f"File changed during operation: {path}")
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temp = Path(stream.name)
        stream.write(data)
    try:
        s.require(path.read_bytes() == expected, f"File changed during operation: {path}")
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def undo(path, expected, data):
    # Only undo bytes installed by this transaction, never a subsequent user edit.
    if s.ordinary(path).is_file() and path.read_bytes() == data:
        if expected is None:
            path.unlink()
        else:
            update(path, data, expected)


class Plan:
    def __init__(self, root, *, experiments_only=False):
        self.root = Path(os.path.abspath(root))
        s.require(self.root.resolve(strict=True) == self.root, "Linked workspace")
        s.require(not os.path.lexists(self.root / "archive/.git"), "Nested repository at archive/")
        self.original = s.local(self.root, CONFIG).read_bytes()
        self.cfg = s.config(self.root)
        s.require(self.cfg == json.loads(self.original), "Configuration changed")
        self.paper = self.cfg["paper"]
        self.papers = deepcopy(s.paper_registry(self.cfg))
        self.changes = {}
        self.new_papers = set()
        self.inputs = {}
        self.folders = []
        if experiments_only:
            return
        for name in self.papers:
            s.require(name in ("paper", "manuscript") or
                      (name.startswith("papers/") and s.identifier(name.split("/", 1)[1])),
                      "Migrate nonstandard manuscript paths first")
            location = s.local(self.root, name)
            s.require(location.is_dir() and not os.path.lexists(location / ".git")
                      and (location.parent == self.root or not os.path.lexists(location.parent / ".git")),
                      f"Expected an ordinary manuscript directory: {name}")

    def add(self, rel, data, before=None):
        dest = s.local(self.root, rel)
        for folder in dest.parents:
            if folder == self.root:
                break
            s.require(not os.path.lexists(folder / ".git"), f"Nested repository: {folder}")
        s.require(all(s.key(other) != s.key(rel) for other in self.changes), f"Duplicate target: {rel}")
        if dest.exists():
            s.require(dest.is_file(), f"Target is not a regular file: {rel}")
            old = dest.read_bytes()
            if data == old:
                return
            s.require(before is not None and before == old and dest.stat().st_nlink == 1,
                      f"Destination differs, preserve both versions: {rel}")
        else:
            s.require(before is None, f"Target disappeared: {rel}")
        self.changes[rel] = (before, data)

    def copy(self, src, rel):
        path = Path(src).absolute()
        data = read_file(path)
        self.inputs[path] = s.digest(data)
        self.add(rel, data)
        return s.digest(data)

    def metadata(self):
        cfg = dict(self.cfg, paper=self.paper, pdf_prefix=self.papers[self.paper]["pdf_prefix"],
                   papers=self.papers)
        s.paper_registry(cfg)
        if cfg != self.cfg:
            self.add(CONFIG, encoded(cfg), self.original)
        if not any(path.startswith("papers/") for path in self.papers):
            return
        path = s.local(self.root, INDEX)
        original = path.read_bytes() if path.exists() else None
        text = original.decode("utf-8") if original is not None else "# 投稿索引\n\n"
        block = index_block(self.papers, self.paper)
        if BEGIN in text or END in text:
            s.require(text.count(BEGIN) == text.count(END) == 1 and text.index(BEGIN) < text.index(END),
                      "Malformed submission index markers")
            start, end = text.index(BEGIN), text.index(END) + len(END)
            old = index_block(s.paper_registry(self.cfg), self.cfg["paper"])
            s.require(text[start:end].replace("\r\n", "\n") in (old, block),
                      "Manually edited submission index. Reconcile it with workspace.json first")
            if text[start:end].replace("\r\n", "\n") != block:
                text = text[:start] + block + text[end:]
        else:
            text += ("" if text.endswith("\n\n") else "\n\n") + block + "\n"
        self.add(INDEX, text.encode(), original)

    def execute(self, apply, finalize=None):
        result = dict(paper=self.paper, files=list(self.changes), folders=self.folders)
        if not apply:
            return result
        with ExitStack() as rollback:
            s.require(s.local(self.root, CONFIG).read_bytes() == self.original, "Configuration changed")
            for path, digest in self.inputs.items():
                s.require(s.sha(s.ordinary(path)) == digest, f"Source changed: {path}")
            def ensure(folder):
                if folder.exists():
                    s.require(folder.is_dir(), f"Not a folder: {folder}")
                    return
                ensure(folder.parent)
                folder.mkdir()
                rollback.callback(folder.rmdir)

            for rel in self.new_papers:
                s.require(not s.local(self.root, rel).exists(), f"New venue already exists: {rel}")
            for folder in self.folders:
                ensure(s.local(self.root, folder))
            for rel, (before, data) in self.changes.items():
                dest = s.local(self.root, rel)
                ensure(dest.parent)
                update(dest, before, data)
                rollback.callback(undo, dest, before, data)
                s.require(s.sha(dest) == s.digest(data), f"Write verification failed: {rel}")
            if finalize:
                finalize()
            rollback.pop_all()
        return result


def transfer(plan, args):
    old = plan.paper
    target = "papers/" + s.identifier(args.venue)
    s.require(target.casefold() != INDEX.casefold() and target not in plan.papers
              and not s.local(plan.root, target).exists(), "Use a new, empty venue name")
    base = s.local(plan.root, old)
    source = sorted(p.name for p in base.iterdir() if p.suffix.lower() == ".bib")
    source.append("main.tex")
    if os.path.lexists(base / "main_zh.tex"):
        source.append("main_zh.tex")
    for subtree in ("figures", "supplement"):
        for rel in s.walk(base, subtree):
            if allowed_in_paper_repo(rel):
                source.append(rel)
    figures = paper_pdf_references(base, source)
    for name in sorted(set(source) | figures):
        s.require(allowed_in_paper_repo(name, figures), f"Unexpected input: {name}")
        plan.copy(s.local(base, name), target + "/" + name)
    if args.templates:
        folder = args.templates.absolute()
        s.require(folder.resolve(strict=True) == folder and s.ordinary(folder).is_dir(), "Unsafe template folder")
        names = [p for p in folder.iterdir() if p.suffix.lower() in TEMPLATES]
        s.require(names, "No venue template files found")
        for path in names:
            s.require(allowed_in_paper_repo(path.name), f"Unexpected template: {path}")
            plan.copy(path, target + "/" + path.name)
    plan.new_papers.add(target)
    plan.folders += [target + "/" + d for d in PAPER_DIRS]
    if args.previous_status:
        plan.papers[old]["status"] = args.previous_status
    plan.papers[target] = dict(pdf_prefix=s.identifier(args.prefix), status="draft", source=old)
    plan.paper = target
    rules = s.local(plan.root, ".gitignore").read_bytes()
    existing = any(p.startswith("papers/") and p != target for p in plan.papers)
    more = "\n" if existing else "\n!/papers/\n/papers/*\n!/papers/README.md\n"
    more += paper_ignore(target)
    for name in sorted(figures):
        s.require(not re.search(r"[\[\]*?]", name), "PDF figure requires literal ignore rule")
        more += f"!/{target}/{name}\n"
    plan.add(".gitignore", rules + more.encode(), rules)


def round_name(number):
    s.require(1 <= number <= 99, "Expected round 1 through 99")
    return f"round-{number:02d}"


def version_key(version):
    s.edition_id(version)
    return version[:8], int(version[9:])


def validate_round(record, name):
    s.require(isinstance(record, dict) and record.get("round") == name, f"Round mismatch: {name}")
    sent = version_key(record["sent"])
    if record.get("revised"):
        s.require(version_key(record["revised"]) >= sent, f"Revision predates the reviewed edition: {name}")


def submission_version(record):
    versions = re.findall(r"^稿件版号 (\S+)$", record.read_text(encoding="utf-8-sig"), re.M)
    s.require(len(versions) == 1, f"Missing submitted version: {record}")
    return s.edition_id(versions[0])


def check_review_files(files):
    s.require(not {"response.tex", "response.md"} <= files,
              "Choose one editable response format. Keep the exact system text in submissions/")
    for role in ("reviews", "response"):
        for ext in (".md", ".tex"):
            s.require(role + "_zh" + ext not in files or role + ext in files,
                      f"Missing original for {role}_zh{ext}")


def review(plan, args):
    name = round_name(args.round)
    base = plan.paper + "/review/" + name + "/"
    if args.round > 1:
        prior = plan.paper + "/review/" + round_name(args.round - 1)
        s.require(s.local(plan.root, prior).is_dir(), f"Missing preceding round: {prior}")
    meta = s.local(plan.root, base + "round.json")
    before = meta.read_bytes() if meta.is_file() else None
    record = json.loads(before) if before else dict(round=name, sent=args.sent_version)
    s.require(record.get("sent") and (not args.sent_version or args.sent_version == record["sent"]),
              "Specify --sent-version once. The reviewed edition cannot be replaced")
    if args.revised_version:
        s.require(not record.get("revised") or record["revised"] == args.revised_version,
                  "A different revised edition is already recorded")
        record["revised"] = args.revised_version
    validate_round(record, name)
    filed = s.local(plan.root, plan.paper + "/submissions/" + name + "/submission.md")
    if filed.exists():
        s.require(submission_version(filed) == (record.get("revised") or record["sent"]),
                  f"Edition conflicts with the filed response for {name}")
    if before is None or record != json.loads(before):
        plan.add(base + "round.json", encoded(record), before)
    for role in ("reviews", "reviews_zh", "response", "response_zh", "decision"):
        src = getattr(args, role, None)
        if not src:
            continue
        dest = role + src.suffix.lower()
        s.require(allowed_in_paper_repo("review/" + name + "/" + dest),
                  "Use Markdown for reviews/decision, Markdown or TeX for the response")
        plan.copy(src, base + dest)
    files = {p.name for p in meta.parent.iterdir()} if meta.parent.exists() else set()
    files.update(Path(rel).name for rel in plan.changes if rel.startswith(base))
    check_review_files(files)
    if plan.papers[plan.paper]["status"] in ("draft", "submitted"):
        plan.papers[plan.paper]["status"] = "revision"


def receipt(paper, stage, version, date_string, hashes):
    s.require(re.fullmatch(STAGE, stage) and hashes, "Invalid or empty delivery")
    s.edition_id(version)
    rows = [f"# {paper.split('/')[-1]} · {stage}", "", f"稿件版号 {version}", "",
            f"投稿日期 {date.fromisoformat(date_string).isoformat()}", "",
            "| 文件 | SHA-256 |", "| --- | --- |"]
    for name, digest in sorted(hashes.items()):
        s.require("/" not in s.relative(name) and Path(name).suffix.lower() in DELIVERIES and
                  not re.search(r"[|<>]", name) and re.fullmatch(s.SHA, digest),
                  f"Invalid submission attachment: {name}")
        rows.append(f"| {name} | {digest} |")
    return ("\n".join(rows) + "\n").encode()


def submit(plan, args):
    stage = args.stage
    s.require(re.fullmatch(STAGE, stage), "Expected initial, round-NN or camera-ready")
    version = s.edition_id(args.version)
    if stage.startswith("round-"):
        meta = s.local(plan.root, f"{plan.paper}/review/{stage}/round.json")
        record = json.loads(meta.read_bytes())
        validate_round(record, stage)
        s.require(version == (record.get("revised") or record["sent"]),
                  "Record the corresponding review edition before filing this delivery")
    base = f"{plan.paper}/submissions/{stage}/"
    folder = s.local(plan.root, base[:-1])
    s.require(not folder.exists() or not any(folder.iterdir()), f"Already filed: {stage}")
    hashes = {}
    for src in args.file:
        s.require(src.suffix.lower() in DELIVERIES, "Only exact submitted PDF, ZIP, Word or TXT originals")
        hashes[src.name] = plan.copy(src, base + src.name)
    plan.add(base + "submission.md", receipt(plan.paper, stage, version, args.date, hashes))
    if stage == "initial" and plan.papers[plan.paper]["status"] == "draft":
        plan.papers[plan.paper]["status"] = "submitted"
