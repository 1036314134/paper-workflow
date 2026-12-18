"""Manage submissions and run local housekeeping. All mutations need --apply."""
import argparse
import json
from pathlib import Path
import sys

from init_workspace import s
import maintenance
from paper_rules import LABELS
from submissions import Plan, transfer, review, submit


def parser():
    p = argparse.ArgumentParser(description=__doc__, allow_abbrev=False, epilog=(
        "Also: workspace.py init --help, workspace.py migrate --help. "
        "Use audit_workspace_layout.py separately to verify the Git boundary and release readiness."))
    sub = p.add_subparsers(dest="action", required=True)
    def command(name, help_text):
        a = sub.add_parser(name, help=help_text, allow_abbrev=False)
        a.add_argument("--workspace", type=Path, required=True)
        if name != "audit":
            a.add_argument("--apply", action="store_true", help="Apply the reviewed local changes")
        return a

    a = command("transfer", "Copy only reusable sources into a new submission and make it current")
    a.add_argument("--venue", required=True, help="New venue ID, e.g. VenueC")
    a.add_argument("--prefix", required=True, help="Unique manuscript prefix")
    a.add_argument("--templates", type=Path, help="Directory of the new venue's cls, sty and bst files")
    a.add_argument("--previous-status", choices=LABELS)
    a = command("review", "File one round of reviews and the author's response")
    a.add_argument("--round", required=True, type=int)
    a.add_argument("--sent-version")
    a.add_argument("--revised-version")
    for name in ("reviews", "reviews-zh", "response", "response-zh", "decision"):
        a.add_argument("--" + name, type=Path)
    a = command("submit", "Record files actually submitted. Never contact a submission system")
    a.add_argument("--stage", required=True)
    a.add_argument("--version", required=True)
    a.add_argument("--date", required=True, help="Actual submission date YYYY-MM-DD")
    a.add_argument("--file", required=True, action="append", type=Path)
    a = command("select", "Explicitly select a registered paper and optionally update its status")
    a.add_argument("--paper", required=True)
    a.add_argument("--status", choices=LABELS)
    a = command("maintain", "Organize only the active submission and selected verified results")
    a.add_argument("--keep-word", help="Exact filename of the current Word manuscript")
    a.add_argument("--run", help="Existing ID under experiments/runs")
    a.add_argument("--derive", action="append", default=[], help="Verified small table relative to --run")
    a.add_argument("--experiments-only", action="store_true", help="Do not touch any paper or its index")
    a = command("audit", "Check all submissions and enumerate run states without changing files")
    a.add_argument("--require-originals", action="store_true", help="Also require the local submitted bytes")
    return p


def run(argv):
    args = parser().parse_args(argv)
    plan = Plan(args.workspace, experiments_only=getattr(args, "experiments_only", False))
    if args.action == "audit":
        return maintenance.inspect(plan, args.require_originals)
    if args.action == "maintain":
        result = maintenance.maintain(plan, args, args.apply)
    else:
        if args.action == "select":
            s.require(args.paper in plan.papers, "Unknown manuscript")
            plan.paper = args.paper
            if args.status:
                plan.papers[plan.paper]["status"] = args.status
        else:
            {"transfer": transfer, "review": review, "submit": submit}[args.action](plan, args)
        plan.metadata()
        result = plan.execute(args.apply)
    return dict(action=args.action, status="applied" if args.apply else "preview", **result)


def main():
    if sys.argv[1:2] in (["init"], ["migrate"]):
        mode = sys.argv.pop(1)
        if mode == "init":
            from init_workspace import main as dispatch
        else:
            from migrate_workspace import main as dispatch
        return dispatch()
    try:
        result = run(sys.argv[1:])
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return int(result["status"] == "fail")
    except (ValueError, OSError, TypeError, KeyError, RuntimeError) as exc:
        print(json.dumps(dict(status="blocked", reason=str(exc)), ensure_ascii=False))
        return 2


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="backslashreplace")
    raise SystemExit(main())
