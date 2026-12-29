"""Inspect or schedule one foreground GPU command. All storage is user-local."""
import argparse
from collections import deque
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

import gpu_queue as queue
from gpu_history import read_peaks
from gpu_probe import probe

POLL = 8
SAMPLE = 2


def report(**data):
    print(json.dumps(data, allow_nan=False), file=sys.stderr, flush=True)


def profile_key(name, config):
    if config is None:
        return name
    if not name or config.as_posix().startswith("//") or not config.is_file():
        raise ValueError("--config requires a profile and a local configuration file")
    with config.open("rb") as stream:
        data = stream.read(4 * 1024 * 1024 + 1)
    if not data or len(data) > 4 * 1024 * 1024:
        raise ValueError("expected a nonempty configuration of at most 4 MiB")
    return name + ":cfg-" + sha256(data).hexdigest()[:24]


def size_for(args, state):
    return queue.describe(state, args.profile, args.mib, args.reference)


def import_history(args):
    filters = {}
    for item in args.where:
        key, sep, value = item.partition("=")
        if not (key and sep and value) or key in filters:
            raise ValueError("expected distinct key=value filters")
        filters[key] = value
    peaks = read_peaks(args.files, args.field, filters)
    entry = dict(kind=args.kind, peak_mib=max(peaks), samples=len(peaks))
    with queue.locked() as state:
        sources = state["profiles"].setdefault(args.profile, {}).setdefault("imports", {})
        if args.source in sources and sources[args.source] != entry:
            raise ValueError("source already exists with different measurements")
        sources[args.source] = entry
        result = queue.describe(state, args.profile)
        queue.save(state)
    return result


def request_for(args, gpus):
    return dict(profile=args.profile, eligible=queue.eligible(gpus, args.gpu),
                exclusive=args.exclusive, ram_mib=args.ram_mib, requested_mib=args.mib)


def inspect(args):
    state = queue.read()
    if args.action == "history":
        profiles = state["profiles"]
        names = [args.profile] if args.profile else sorted(profiles)
        return {name: dict(**profiles.get(name, {}), **queue.describe(state, name)) for name in names}
    gpus, jobs = probe(), queue.live_jobs(state)
    if args.action == "status":
        return dict(gpus=gpus, jobs=jobs, reserve_mib=queue.RESERVE, max_jobs=queue.MAX_JOBS)
    return dict(profile=args.profile, **queue.decide(gpus, jobs, request_for(args, gpus), size_for(args, state)))


def current(state, job):
    return next((j for j in state["jobs"] if j["owner"] == job["owner"] and j["job"] == job["job"]), None)


def finish(job, result=None):
    with queue.locked() as state:
        row = current(state, job)
        if not row:
            return
        state["jobs"].remove(row)
        if result is not None and not result.get("config_changed"):
            profile = state["profiles"].setdefault(row["profile"], {})
            profile["last"] = result
            peak = result["peak_mib"] or 0
            if (result["exit_code"] == 0 and result["memory_samples"] >= queue.MIN_SAMPLES
                    and peak > 0 and not result.get("missed")):
                old = profile.get("measured", {})
                profile["measured"] = dict(kind="process", samples=old.get("samples", 0) + 1,
                                           peak_mib=max(peak, old.get("peak_mib", 0)))
                if (row["exclusive"] and row.get("rechecking")
                        and row["rechecking"] == profile.get("recheck_mib")):
                    profile.pop("recheck_mib", None)
            elif row["budget_mib"] and peak > row["budget_mib"]:
                profile["recheck_mib"] = max(peak, profile.get("recheck_mib", 0))
                profile["observed_floor_mib"] = max(peak, profile.get("observed_floor_mib", 0))
        queue.save(state)


def monitor(job, child, args):
    recent = deque(maxlen=3)
    util_sum = util_count = peak = samples = gpu_samples = missed = 0
    while child.poll() is None:
        try:
            child.wait(timeout=SAMPLE)
            break
        except subprocess.TimeoutExpired:
            pass
        try:
            gpu = next((g for g in probe() if g["uuid"] == job["gpu"]), None)
            if gpu is None:
                raise ValueError("device disappeared")
            owners, _ = queue.attribute(gpu, [job])
            values = owners.get(job["job"], [])
            if values:
                gpu_samples += 1
            observed = queue.observed(values)
            peak = max(peak, observed)
            if gpu["processes"] is None or None in values:
                missed += 1
            elif observed > 0:
                samples += 1
            recent.append(gpu["util"])
            util_sum += gpu["util"]
            util_count += 1
            with queue.locked() as state:
                row = current(state, job)
                if row:
                    row.update(peak_mib=peak, gpu_samples=gpu_samples,
                               recent_util=round(sum(recent) / len(recent), 1))
                    # A budget overrun prevents another admission on this card.
                    if peak > row["budget_mib"]:
                        row["exclusive"] = True
                    queue.save(state)
        except (OSError, ValueError) as exc:
            missed += 1
            if missed == 1:
                report(job=job["job"], warning="monitor unavailable", error=str(exc))
    result = dict(exit_code=child.returncode, seconds=round(time.time() - job["started"], 2),
                  peak_mib=peak or None, memory_samples=samples, missed=missed,
                  mean_device_util=round(util_sum / util_count, 1) if util_count else None)
    if args.config:
        try:
            result["config_changed"] = profile_key(args.base_profile, args.config) != job["profile"]
        except (OSError, ValueError):
            result["config_changed"] = True
    finish(job, result)
    report(job=job["job"], state="exited", **result)
    return child.returncode


def run(args):
    command = args.command
    if len(command) < 2 or command[0] != "--":
        raise ValueError("expected -- followed by a foreground command")
    if os.name == "nt" and Path(command[1]).suffix.lower() in (".cmd", ".bat"):
        raise ValueError("use a native executable or interpreter")
    owner = queue.identity(os.getpid())
    if not owner:
        raise ValueError("cannot identify queue owner")
    deadline = time.monotonic() + args.timeout if args.timeout else None
    job = child = None
    previous = None
    try:
        while child is None:
            with queue.locked() as state:
                jobs = state["jobs"] = queue.live_jobs(state)
                if job is not None and not current(state, job):
                    raise ValueError("queue entry no longer present")
                if job is None and any(j["job"] == args.job for j in jobs):
                    raise ValueError("duplicate live job")
                gpus = probe()
                if job is None:
                    job = dict(job=args.job, owner=owner, queued=time.time(), **request_for(args, gpus))
                    jobs.append(job)
                else:
                    job = current(state, job)
                if profile_key(args.base_profile, args.config) != job["profile"]:
                    raise ValueError("configuration changed while waiting; reassess before launch")
                sizing = size_for(args, state)
                plan = queue.decide(gpus, jobs, job, sizing)
                if plan["decision"] == "infeasible":
                    raise ValueError("GPU budget plus safety reserve exceeds all eligible devices")
                if deadline and time.monotonic() >= deadline:
                    raise TimeoutError("GPU queue timeout")
                if plan["gpu"]:
                    # Reserve before spawn, keeping check, launch and PID registration serialized.
                    job.update(gpu=plan["gpu"], started=time.time(), exclusive=plan["exclusive"],
                               rechecking=sizing.get("recheck_mib"), gpu_samples=0,
                               budget_mib=plan["budget_mib"] or 0)
                    queue.save(state)
                    env = dict(os.environ, CUDA_VISIBLE_DEVICES=job["gpu"])
                    child = subprocess.Popen(command[1:], env=env, shell=False)
                    job["worker"] = queue.identity(child.pid)
                    queue.save(state)
                else:
                    reasons = [c["reasons"] for c in plan["cards"]]
                    if job.get("reasons") != reasons or job.get("budget_mib") != plan["budget_mib"]:
                        job.update(reasons=reasons, budget_mib=plan["budget_mib"])
                        queue.save(state)
            if child is None:
                if previous != job["reasons"]:
                    previous = job["reasons"]
                    report(job=job["job"], state="queued", **plan)
                time.sleep(POLL if deadline is None else max(0, min(POLL, deadline - time.monotonic())))
    finally:
        if child is None and job is not None:
            finish(job)
    report(job=job["job"], state="running", pid=child.pid, **plan)
    return monitor(job, child, args)


def label(value):
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._+/:-]{0,159}", value):
        raise argparse.ArgumentTypeError("use a short non-sensitive identifier")
    return value


def positive(value):
    number = int(value)
    if number <= 0:
        raise argparse.ArgumentTypeError("expected a positive integer")
    return number


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    modes = parser.add_subparsers(dest="action", required=True)
    modes.add_parser("status", help="inspect cards and live jobs")
    history = modes.add_parser("history", allow_abbrev=False)
    history.add_argument("--profile", type=label)
    history.add_argument("--config", type=Path)
    ingest = modes.add_parser("import", allow_abbrev=False, help="aggregate local peak receipts")
    ingest.add_argument("--profile", type=label, required=True)
    ingest.add_argument("--config", type=Path)
    ingest.add_argument("--source", type=label, required=True)
    ingest.add_argument("--kind", choices=("allocated", "reserved", "process"), required=True)
    ingest.add_argument("--field", required=True)
    ingest.add_argument("--where", action="append", default=[])
    ingest.add_argument("files", type=Path, nargs="+")
    for name in ("plan", "run"):
        mode = modes.add_parser(name, allow_abbrev=False)
        mode.add_argument("--profile", type=label, required=True)
        mode.add_argument("--config", type=Path, help="include a local config fingerprint in the profile")
        mode.add_argument("--reference", type=label, help="related profile for exclusive first-run sizing only")
        mode.add_argument("--mib", type=positive, help="minimum GPU memory budget")
        mode.add_argument("--ram-mib", type=positive, default=1024, help="host RAM budget")
        mode.add_argument("--gpu", default="auto", help="physical index, GPU UUID or auto")
        mode.add_argument("--exclusive", action="store_true")
        if name == "run":
            mode.add_argument("--job", type=label, required=True)
            mode.add_argument("--timeout", type=positive, help="queue deadline in seconds")
            mode.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args(argv)
    try:
        if args.action != "status":
            args.base_profile = args.profile
            args.profile = profile_key(args.base_profile, args.config)
        if args.action == "run":
            return run(args)
        data = import_history(args) if args.action == "import" else inspect(args)
        print(json.dumps(data, allow_nan=False, indent=2))
        return 0
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        report(error=str(exc))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
