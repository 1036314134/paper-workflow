"""Read explicit peak-memory receipts and size a single GPU workload."""
import csv
import io
import json
import math
from pathlib import Path


MIB = 1 << 20
MAX_BYTES = (1 << 53) - 1  # Preserve integer byte counts through JSON and float MiB.
OVERHEAD_MIB = {"allocated": 768, "reserved": 512, "process": 0}


def _unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("duplicate JSON key")
    return obj


def _objects(value):
    if isinstance(value, dict):
        yield value
        value = value.values()
    elif not isinstance(value, list):
        return
    for child in value:
        yield from _objects(child)


def _rows(data, suffix):
    if suffix == ".csv":
        reader = csv.DictReader(io.StringIO(data, newline=""), strict=True)
        keys = reader.fieldnames
        if not keys or len(set(keys)) != len(keys) or not all(k.strip() for k in keys):
            raise ValueError("missing or duplicate CSV header")
        for row in reader:
            if None in row or None in row.values():
                raise ValueError("inconsistent CSV row width")
            yield row
    else:
        for part in ([data] if suffix == ".json" else io.StringIO(data)):
            if part.strip():
                yield from _objects(json.loads(part, object_pairs_hook=_unique))


def read_peaks(paths: list[Path], field: str, where: dict[str, str]) -> list[float]:
    """Match only fields on the same row/object. No implicit scans or inherited filters."""
    if not field.endswith("_bytes") or not field[:-6].strip():
        raise ValueError("expected a field ending in _bytes")
    peaks = []
    remaining = 64 * MIB
    seen = set()
    for path in paths:
        suffix = path.suffix.lower()
        if suffix not in {".csv", ".json", ".jsonl"} or path.as_posix().startswith("//"):
            raise ValueError("expected a local CSV, JSON or JSONL file")
        path = path.resolve(strict=True)
        if path in seen:
            continue
        seen.add(path)
        limit = min(remaining, 16 * MIB)
        if not path.is_file() or path.stat().st_size > limit:
            raise ValueError(f"expected a regular file within the import size limit: {path.name}")
        with path.open("rb") as handle:
            raw = handle.read(limit + 1)
        if len(raw) > limit:
            raise ValueError("receipt grew beyond the import size limit")
        remaining -= len(raw)
        try:
            for row in _rows(raw.decode("utf-8-sig"), suffix):
                if field not in row or not all(k in row and str(row[k]) == v for k, v in where.items()):
                    continue
                value = row[field]
                if isinstance(value, str) and value.strip().isascii() and value.strip().isdecimal():
                    value = int(value)
                if type(value) is not int or not 0 < value <= MAX_BYTES:
                    raise ValueError(f"expected positive integer bytes in {field}")
                peaks.append(value / MIB)
        except (csv.Error, RecursionError, ValueError) as exc:
            raise ValueError(f"{path.name}: {exc}") from exc
    if not peaks:
        raise ValueError("no matching peak measurements")
    return peaks


def estimate(records: list[dict], requested_mib: int | None = None, *, solo=False) -> dict:
    """Use the largest padded history bound from an already matched profile."""
    if requested_mib is not None and (type(requested_mib) is not int
                                      or not 0 < requested_mib <= MAX_BYTES / MIB):
        raise ValueError("expected a positive integer MiB budget")
    budget = requested_mib
    basis = "requested" if budget else "unknown"
    maximum = None
    samples = 0
    for record in records:
        if not isinstance(record, dict):
            raise ValueError("expected a measurement object")
        kind, peak, count = (record.get(k) for k in ("kind", "peak_mib", "samples"))
        if (not isinstance(kind, str) or kind not in OVERHEAD_MIB or type(count) is not int or count <= 0
                or type(peak) not in (int, float) or not 0 < peak <= MAX_BYTES / MIB):
            raise ValueError("invalid historical peak, kind or sample count")
        maximum = max(maximum or 0, float(peak))
        samples += count
        # Framework counters omit context memory. Allocated tensors also omit cached blocks.
        padded = math.ceil((peak + OVERHEAD_MIB[kind]) * (1 if solo else 1.25) / 64) * 64
        if padded > (budget or 0):
            budget, basis = padded, kind
    return dict(budget_mib=budget, basis=basis, peak_mib=maximum, samples=samples)
