"""Local single-GPU admission policy and serialized queue state."""
from contextlib import contextmanager
import errno
import json
import os
from pathlib import Path
import tempfile
import time

from gpu_history import estimate
from gpu_probe import parent_pids, process_birth

HOME = Path.home() / ".gpu-scheduler"
RESERVE = 2048
MAX_JOBS = 2
WARMUP = 8
BUSY = 85
MIN_SAMPLES = 3


def read():
    try:
        data = json.loads((HOME / "state.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        return dict(version=1, jobs=[], profiles={})
    if (data.get("version") != 1 or not isinstance(data.get("jobs"), list)
            or not isinstance(data.get("profiles"), dict)):
        raise ValueError("unrecognized scheduler state")
    return data


def save(state):
    fd, name = tempfile.mkstemp(dir=HOME)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(state, stream, allow_nan=False, indent=2)
            stream.flush()
            os.fsync(stream.fileno())
        for attempt in range(6):
            try:
                os.replace(name, HOME / "state.json")
                break
            except PermissionError:  # A concurrent Windows reader can briefly hold the file open.
                if attempt == 5:
                    raise
                time.sleep(.05)
    finally:
        Path(name).unlink(missing_ok=True)


@contextmanager
def locked():
    HOME.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (HOME / "queue.lock").open("a+b") as handle:
        if os.name == "nt":
            import msvcrt
            if handle.tell() == 0:
                handle.write(b"0")
                handle.flush()
            handle.seek(0)
        else:
            import fcntl
        deadline = time.monotonic() + 45
        while True:
            try:
                if os.name == "nt":
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError as exc:
                if exc.errno not in (errno.EAGAIN, errno.EACCES, errno.EDEADLK) or time.monotonic() >= deadline:
                    raise
                time.sleep(.1)
        yield read()  # Closing the handle also releases the lock after an unexpected exit.


def identity(pid):
    birth = process_birth(pid)
    return [pid, birth] if birth is not None else None


def alive(pair):
    return bool(pair and identity(pair[0]) == pair)


def live_jobs(state):
    # A vanished wrapper is insufficient evidence that a child has exited.
    jobs = []
    for job in state["jobs"]:
        if alive(job["owner"]):
            jobs.append(job)
        elif alive(job.get("worker")):
            jobs.append(dict(job, exclusive=True, orphaned=True))
    return jobs


def describe(state, profile, requested=None, reference=None):
    """Only exact measurements enable sharing. A related run is a planning hint."""
    record = state["profiles"].get(profile, {})
    history = list(record.get("imports", {}).values())
    if "measured" in record:
        history.append(record["measured"])
    result = dict(**estimate(history, requested),
                  solo_mib=estimate(history, requested, solo=True)["budget_mib"])
    lower_bound = max(record.get("recheck_mib", 0), record.get("observed_floor_mib", 0))
    if lower_bound:
        # An incomplete run establishes a lower bound, not a successful sample.
        bound = dict(kind="process", peak_mib=lower_bound, samples=1)
        padded = estimate(history + [bound], requested)["budget_mib"]
        if padded > (result["budget_mib"] or 0):
            result.update(basis="observed_floor", budget_mib=padded)
        result.update(observed_floor_mib=lower_bound,
                      solo_mib=estimate(history + [bound], requested, solo=True)["budget_mib"])
        if record.get("recheck_mib"):
            result["recheck_mib"] = record["recheck_mib"]
    elif not history and reference:
        prior = describe(state, reference)
        if not prior["samples"] or prior.get("recheck_mib"):
            raise ValueError("reference requires usable measurements")
        result.update(reference=reference, reference_samples=prior["samples"],
                      budget_mib=max(prior["budget_mib"], requested or 0),
                      solo_mib=max(prior["solo_mib"], requested or 0))
        if not requested or requested < prior["budget_mib"]:
            result["basis"] = "reference"
    return result


def eligible(gpus, selector):
    """Pin the child's one device by UUID without widening a caller's mask."""
    mask = os.environ.get("CUDA_VISIBLE_DEVICES")
    if mask is not None:
        parts = [v.strip() for v in mask.split(",")]
        visible = []
        for part in parts:
            candidates = [g for g in gpus if str(g["index"]) == part
                          or (part.startswith("GPU-") and g["uuid"].startswith(part))]
            if len(candidates) != 1 or candidates[0] in visible:
                raise ValueError("empty, unsupported or ambiguous CUDA_VISIBLE_DEVICES")
            visible.extend(candidates)
        gpus = visible
    allowed = [g["uuid"] for g in gpus if selector in ("auto", g["uuid"], str(g["index"]))]
    if not allowed:
        raise ValueError("no matching visible GPU")
    return allowed


def attribute(gpu, jobs):
    """Return compute PIDs belonging to each live worker, including venv launchers."""
    pids = gpu["processes"]
    if pids is None:
        return {}, None
    workers = {j["worker"][0]: j["job"] for j in jobs if alive(j.get("worker"))}
    owners, foreign = {}, []
    parents = parent_pids() if workers and pids else {}
    for pid, usage in pids.items():
        root, seen = pid, set()
        while root in parents and root not in workers and root not in seen:
            seen.add(root)
            root = parents[root]
        if root not in workers:
            foreign.append(pid)
        else:
            owners.setdefault(workers[root], []).append(usage)
    return owners, foreign


def charge(values):
    return sum(values) if values and None not in values else 0


def observed(values):
    """Lower bound even when another process on the same job is unmeasurable."""
    return sum(v for v in values if v is not None)


def decide(gpus, jobs, request, sizing):
    """FIFO among eligible cards. Only the holder of the lock can act on this snapshot."""
    budget = sizing["budget_mib"]
    cold = not sizing["samples"] or bool(sizing.get("recheck_mib"))
    exclusive = request["exclusive"] or cold
    # When no physical card can fit the sharing margin, try a dedicated slot.
    # Keep framework overhead, the caller's floor and the full device reserve.
    candidates = [g for g in gpus if g["uuid"] in request["eligible"]]
    if (budget and sizing.get("solo_mib") and sizing["solo_mib"] < budget
            and all(budget + RESERVE > g["total_mib"] for g in candidates)):
        sizing = dict(sizing, shared_budget_mib=budget, budget_mib=sizing["solo_mib"])
        budget, exclusive = sizing["budget_mib"], True
    before = []
    for j in jobs:
        if j["job"] == request.get("job"):
            break
        if "gpu" not in j:
            before.append(j)
    running = [j for j in jobs if "gpu" in j]
    results = []
    for g in candidates:
        uid = g["uuid"]
        active = [j for j in running if j["gpu"] == uid]
        owners, foreign = attribute(g, active)
        # Free VRAM already excludes the workers' resident memory. Reserve only their
        # remaining growth, or their full budgets if per-PID usage is unavailable.
        pending = sum(max(0, j["budget_mib"] - charge(owners.get(j["job"]))) for j in active)
        available = int(g["free_mib"] - RESERVE - pending)
        # Do not interpret an unknown footprint as a 1 MiB job. This is a
        # headroom check for the first run, not a prediction of its peak.
        floor = max(1, int((g["total_mib"] - RESERVE) / 2)) if cold else 1
        required = max(floor, budget or 0)
        reasons = []
        if required + RESERVE > g["total_mib"]:
            reasons.append("exceeds_capacity")
        if any(uid in j["eligible"] and (j.get("budget_mib") or 1) + RESERVE <= g["total_mib"]
               for j in before):
            reasons.append("earlier_job")
        if foreign is None:
            reasons.append("unknown_processes")
        elif foreign:
            reasons.append("outside_compute")
        if active and (exclusive or any(j["exclusive"] for j in active)):
            reasons.append("exclusive")
        # A worker can grow between the monitor tick and this admission. Even
        # incomplete per-PID counters can prove a budget has been exceeded.
        if any(observed(owners.get(j["job"], ())) > j["budget_mib"] for j in active):
            reasons.append("over_budget")
        if len(active) >= MAX_JOBS:
            reasons.append("slots")
        if any(time.time() - j["started"] < WARMUP or j.get("gpu_samples", 0) < MIN_SAMPLES
               for j in active):
            reasons.append("warming_up")
        if available < required:
            reasons.append("vram")
        if g["util"] >= BUSY or any(j.get("recent_util", 0) >= BUSY for j in active):
            reasons.append("gpu_busy")
        if g["cpu"] is not None and g["cpu"] >= 90:
            reasons.append("cpu_busy")
        if g["ram_free_mib"] is None or g["ram_free_mib"] < RESERVE + request["ram_mib"] + sum(
                j["ram_mib"] for j in running):
            reasons.append("host_ram")
        results.append(dict(gpu=uid, index=g["index"], available_mib=available, required_mib=required,
                            active=len(active), reasons=reasons, util=g["util"]))
    if not results:
        raise ValueError("eligible GPU disappeared")
    ready = [r for r in results if not r["reasons"]]
    if cold:
        target = max(ready, key=lambda r: (r["available_mib"], -r["util"]), default=None)
    else:
        target = min(ready, key=lambda r: (r["active"], r["util"], -r["available_mib"]), default=None)
    impossible = all("exceeds_capacity" in r["reasons"] for r in results)
    return dict(**sizing, needs_measurement=cold, exclusive=exclusive, gpu=target["gpu"] if target else None,
                decision="start" if target else "infeasible" if impossible else "queue", cards=results)
