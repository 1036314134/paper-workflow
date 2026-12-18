"""Local-only audit inputs and optional handoff receipts. No commands in a plan are executed."""
import argparse
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import sys


def require(ok, message):
    if not ok:
        raise ValueError(message)


def text(value, field):
    require(isinstance(value, str) and value.strip(), f"missing text: {field}")
    return value.strip()


def fields(obj, required, optional=()):
    require(isinstance(obj, dict), "expected an object")
    missing = sorted(set(required) - obj.keys())
    extra = sorted(obj.keys() - set(required) - set(optional))
    require(not missing and not extra, f"missing={missing}, unknown={extra}")


def indexed(records, label):
    require(isinstance(records, list), f"{label} must be a list")
    result = {}
    for row in records:
        require(isinstance(row, dict), f"expected {label} object")
        key = text(row.get("id"), label + ".id")
        require(key not in result, f"duplicate {label} ID: {key}")
        result[key] = row
    return result


def _unique(pairs):
    obj = {}
    for key, value in pairs:
        require(key not in obj, f"duplicate JSON key: {key}")
        obj[key] = value
    return obj


def _invalid(value):
    raise ValueError(f"invalid JSON number: {value}")


def parse(data):
    return json.loads(data, object_pairs_hook=_unique, parse_constant=_invalid, parse_float=Decimal)


def digest(data):
    return hashlib.sha256(data).hexdigest()


class Inputs:
    def __init__(self, plan):
        self.root = plan.resolve(strict=True).parent
        self.hashes = {}
        self.cache = {}
        self.plan = parse(self.read(plan.resolve().name))

    def read(self, name):
        name = text(name, "file")
        if name not in self.cache:
            path = Path(name)
            require(not path.anchor and ":" not in name and "\\" not in name and ".." not in path.parts,
                    "use relative paths with / below the plan directory")
            path = (self.root / path).resolve(strict=True)
            require(path.is_relative_to(self.root) and path.is_file(), "expected a local file under the plan directory")
            raw = path.read_bytes()
            self.hashes[name] = digest(raw)
            self.cache[name] = raw.decode("utf-8-sig")
        return self.cache[name]


def run(kind, audit):
    parser = argparse.ArgumentParser(description=audit.__doc__, allow_abbrev=False)
    parser.add_argument("plan", type=Path, help="UTF-8 JSON manifest")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--record", type=Path, help="create a new receipt after all mechanical checks pass")
    mode.add_argument("--verify", type=Path, help="compare to a prior receipt without updating it")
    args = parser.parse_args()
    try:
        inputs = Inputs(args.plan)
        report = audit(inputs)
        receipt = dict(schema=1, audit=kind, files=inputs.hashes, checks=report["checks"])
        report["files"] = inputs.hashes
        report["scope"] = "mechanical checks only; inspect evidence and meaning manually"
        if args.verify:
            prior = parse(args.verify.read_text(encoding="utf-8-sig"))
            fields(prior, receipt)
            require(prior["schema"] == 1 and prior["audit"] == kind and isinstance(prior["files"], dict),
                    "wrong receipt type or schema")
            changed = sorted(k for k in inputs.hashes.keys() | prior["files"].keys()
                             if inputs.hashes.get(k) != prior["files"].get(k))
            if changed:
                report["issues"].append({"changed_inputs": changed})
            if prior["checks"] != report["checks"]:
                report["issues"].append("check results changed")
        if args.record and not report["issues"]:
            with args.record.open("x", encoding="utf-8") as out:
                json.dump(receipt, out, ensure_ascii=False, indent=2, allow_nan=False)
        code = int(bool(report["issues"]))
    except (OSError, ValueError, ArithmeticError, TypeError, KeyError, RecursionError) as exc:
        report, code = {"error": str(exc)}, 2
    report["exit_code"] = code
    sys.stdout.reconfigure(encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False))
    return code
