"""Recompute registered numerical statements from local CSV or JSON rows."""
import csv
from decimal import Decimal
from fractions import Fraction
import io
from pathlib import Path
from statistics import mean, median
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from audit_inputs import fields, indexed, parse, require, run, text


def number(value):
    require(type(value) in (int, Decimal, str), "expected a number")
    value = Decimal(str(value))
    require(value.is_finite() and abs(value.as_tuple().exponent) <= 1000, "invalid numeric value")
    return Fraction(value)


def rows(name, data):
    if name.lower().endswith(".csv"):
        reader = csv.DictReader(io.StringIO(data, newline=""), strict=True)
        header = reader.fieldnames
        require(header and all(k.strip() for k in header) and len(header) == len(set(header)),
                "missing or duplicate CSV header")
        result = list(reader)
        require(all(None not in r and None not in r.values() for r in result), "inconsistent CSV row width")
    else:
        require(name.lower().endswith(".json"), "source must be CSV or JSON")
        result = parse(data)
    require(isinstance(result, list) and result and all(isinstance(r, dict) for r in result),
            "expected nonempty array of rows")
    return result


def cell(row, name):
    value = row[name]
    require(type(value) in (str, int, Decimal) and str(value).strip(), f"empty or invalid cell: {name}")
    return str(value).strip()


def compute(op, x, b, better):
    if op in ("mean", "median", "sum"):
        require(not b, "unneeded baseline")
        return {"mean": mean, "median": median, "sum": sum}[op](x)
    require(b, "paired statistic requires a baseline column")
    if op == "difference":
        return mean(x) - mean(b)
    if op == "percentage_points":
        require(all(0 <= item <= 1 for item in x + b), "expected proportions in [0,1]")
        return 100 * (mean(x) - mean(b))
    if op in ("wins", "ties", "losses", "win_rate_pct"):
        require(better in ("lower", "higher"), "provide better as lower or higher")
        delta = [(u - v) * (1 if better == "higher" else -1) for u, v in zip(x, b)]
        wins = sum(v > 0 for v in delta)
        return {"wins": wins, "ties": delta.count(0), "losses": sum(v < 0 for v in delta),
                "win_rate_pct": Fraction(100 * wins, len(x))}[op]
    if op == "speedup":
        require(min(x) > 0 and min(b) > 0, "speedup requires positive durations")
        return mean(b) / mean(x)
    require(op in ("reduction_pct", "increase_pct", "mean_reduction_pct", "mean_increase_pct"),
            "unsupported statistic")
    sign = -1 if "reduction" in op else 1
    if op.startswith("mean_"):
        require(min(b) > 0, "every paired baseline must be positive")
        change = mean(u / v - 1 for u, v in zip(x, b))
    else:
        require(mean(b) > 0, "mean baseline must be positive")
        change = mean(x) / mean(b) - 1
    return 100 * sign * change


def check(row, inputs, cache):
    fields(row, ["id", "at", "source", "stat", "value", "n", "reported"],
           ["baseline", "where", "unit", "expected_units", "better", "atol", "manuscript", "quote"])
    text(row["at"], "at")
    op = text(row["stat"], "stat")
    name = text(row["source"], "source")
    if name not in cache:
        cache[name] = rows(name, inputs.read(name))
    where = row.get("where", {})
    require(isinstance(where, dict), "where must be an object")
    for key in where:
        cell(where, key)
    sample = [r for r in cache[name] if all(cell(r, key) == cell(where, key) for key in where)]
    n = row["n"]
    require(type(n) is int and n > 0 and len(sample) == n, f"expected n={n}, found {len(sample)}")
    if "unit" in row or "expected_units" in row:
        unit = text(row.get("unit"), "unit")
        keys = [cell(r, unit) for r in sample]
        require(len(set(keys)) == n, "duplicate sampling unit")
        if "expected_units" in row:
            expected = row["expected_units"]
            require(isinstance(expected, list) and len(expected) == n and set(keys) == set(map(str, expected)),
                    "sampling units differ from plan")
    if "better" in row:
        require(op in ("wins", "ties", "losses", "win_rate_pct"), "unexpected better field")
    if "manuscript" in row or "quote" in row:
        quote = text(row.get("quote"), "quote")
        require(inputs.read(row.get("manuscript")).count(quote) == 1, "manuscript quote missing or ambiguous")
    def values(field):
        column = text(row[field], field)
        return [number(cell(r, column)) for r in sample]
    value = compute(op, values("value"), values("baseline") if "baseline" in row else [], row.get("better"))
    reported, atol = number(row["reported"]), number(row.get("atol", 0))
    require(atol >= 0, "negative tolerance")
    if op in ("wins", "ties", "losses"):
        require(atol == 0, "counts must match exactly")
    return {"stat": op, "n": n, "computed": format(Decimal(value.numerator) / Decimal(value.denominator), "g"),
            "reported": str(row["reported"]), "match": abs(value - reported) <= atol}


def audit(inputs):
    """Check stated values, sample coverage and optional manuscript anchors."""
    plan = inputs.plan
    fields(plan, ["run_id", "stage", "claims"], ["evidence"])
    report = {"run_id": text(plan["run_id"], "run_id"), "stage": text(plan["stage"], "stage"),
              "checks": {}, "issues": []}
    claims = indexed(plan["claims"], "claim")
    require(claims, "no registered claims")
    require(isinstance(plan.get("evidence", []), list), "expected evidence file list")
    for name in plan.get("evidence", []):
        inputs.read(name)
    cache = {}
    for key, row in claims.items():
        try:
            result = check(row, inputs, cache)
            report["checks"][key] = result
            if not result["match"]:
                report["issues"].append({"id": key, "error": "reported value differs"})
        except (OSError, KeyError, ValueError, ArithmeticError, csv.Error) as exc:
            report["issues"].append({"id": key, "error": str(exc)})
    return report


if __name__ == "__main__":
    raise SystemExit(run("results", audit))
