"""Check the supplied question inventory against a reply and optional revisions."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "05-experiments" / "scripts"))
from audit_inputs import fields, indexed, require, run, text


def locate(document, quote, label):
    quote = text(quote, label)
    count = document.count(quote)
    require(count == 1, f"{label} matches {count} times; give a unique excerpt")
    return document.count("\n", 0, document.index(quote)) + 1


def revision(inputs, change):
    fields(change, ["original", "revision"], ["before", "after"])
    old = inputs.read(change["original"])
    new = inputs.read(change["revision"])
    require(old != new, "original and revision are identical")
    require("before" in change or "after" in change, "no before or after text")
    result = {}
    if "before" in change:
        before = text(change["before"], "before")
        result["original_line"] = locate(old, before, "before")
        require(before not in new, "old passage remains in the revision")
    if "after" in change:
        after = text(change["after"], "after")
        result["revision_line"] = locate(new, after, "after")
        require(after not in old, "claimed addition already occurs in the original")
    return result


def audit(inputs):
    """Check registered comments, response excerpts and claimed manuscript changes."""
    plan = inputs.plan
    fields(plan, ["round", "comments", "response", "questions", "replies"])
    review = inputs.read(plan["comments"])
    response = inputs.read(plan["response"])
    require(review.strip() and response.strip() and review != response, "need distinct review and reply texts")
    questions = indexed(plan["questions"], "question")
    replies = indexed(plan["replies"], "reply")
    require(questions, "empty question inventory")
    report = {"round": text(plan["round"], "round"), "checks": {}, "issues": []}
    for key in replies.keys() - questions.keys():
        report["issues"].append({"id": key, "error": "unregistered reply"})
    seen = {}
    for key, question in questions.items():
        try:
            fields(question, ["id", "quote"])
            qline = locate(review, question["quote"], "question")
            require(key in replies, "missing reply")
            reply = replies[key]
            fields(reply, ["id", "answer", "status"], ["changes"])
            line = locate(response, reply["answer"], "answer")
            for field, quote in (("question", question["quote"]), ("answer", reply["answer"])):
                other = seen.setdefault((field, quote), key)
                if other != key:
                    report["issues"].append({"id": key, "error": f"same {field} as {other}; review coverage"})
            status = reply["status"]
            require(status in ("revised", "clarified", "declined", "planned"), "unknown reply status")
            updates = reply.get("changes", [])
            require(isinstance(updates, list) and bool(updates) == (status == "revised"),
                    "only revised replies must include manuscript changes")
            changes = [revision(inputs, item) for item in updates]
            report["checks"][key] = {"question_line": qline, "answer_line": line,
                                     "status": status, "changes": changes}
            if status == "planned":
                report["issues"].append({"id": key, "error": "pending commitment"})
        except (ValueError, OSError) as exc:
            report["issues"].append({"id": key, "error": str(exc)})
    report["registered"] = len(questions)
    return report


if __name__ == "__main__":
    raise SystemExit(run("rebuttal", audit))
