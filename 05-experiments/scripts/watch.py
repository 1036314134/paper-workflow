"""Quiet experiment supervision via a verified read-only project probe.

watch.py wait CONFIG | status CONFIG | ack CONFIG EVENT_ID
CONFIG: run_id, cwd, state_dir, probe_argv, optional interval_minutes (30)
and probe_timeout_seconds (30). Use absolute paths, a dedicated state directory
per run/protocol and a native executable or interpreter as probe_argv[0].
Probe stdout: one UTF-8 JSON object with matching run_id and state
(running, interrupted, complete, paused, unknown). Optional counts, stage and
detail must be compact. Terminal/restart evidence is the probe's responsibility.
"""

import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import errno
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from uuid import uuid4


def positive_number(value, name):
    if type(value) not in (int, float) or not math.isfinite(value) or value <= 0:
        raise ValueError(f"{name} must be a positive finite number")
    return value


def config_from(path):
    config = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(config["run_id"], str) or not config["run_id"].strip():
        raise ValueError("run_id must identify the run and its protocol revision")
    for key in ("cwd", "state_dir"):
        if not Path(config[key]).is_absolute():
            raise ValueError(f"{key} must be an absolute path")
    argv = config["probe_argv"]
    if (not isinstance(argv, list) or not argv or not all(isinstance(s, str) for s in argv)
            or not Path(argv[0]).is_absolute()):
        raise ValueError("probe_argv must start with an absolute executable path")
    if os.name == "nt" and Path(argv[0]).suffix.lower() in {".cmd", ".bat"}:
        raise ValueError("use a native executable or interpreter for the probe")
    for key, default in (("interval_minutes", 30), ("probe_timeout_seconds", 30)):
        config[key] = positive_number(config.get(key, default), key)
    return config


def probe(config):
    try:
        # Keep stdout bounded in memory, even if a faulty probe produces a full log.
        with tempfile.TemporaryFile() as output:
            result = subprocess.run(
                config["probe_argv"], cwd=config["cwd"], stdin=subprocess.DEVNULL,
                stdout=output, stderr=subprocess.DEVNULL, timeout=config["probe_timeout_seconds"])
            if result.returncode:
                raise ValueError(f"probe exited with code {result.returncode}")
            if output.tell() > 16384:
                raise ValueError("probe output exceeded 16 KiB")
            output.seek(0)
            data = json.loads(output.read().decode("utf-8-sig"))
        if not isinstance(data, dict) or data.get("run_id") != config["run_id"]:
            raise ValueError("probe returned an invalid or mismatched run_id")
        if data.get("state") not in ("running", "unknown", "interrupted", "complete", "paused"):
            raise ValueError("probe returned an unknown state label")
        snapshot = {k: data[k] for k in ("state", "counts", "stage", "detail") if k in data}
        json.dumps(snapshot, allow_nan=False)
    except subprocess.TimeoutExpired:
        snapshot = {"state": "unknown", "detail": "probe timed out"}
    except (ValueError, OSError, RecursionError) as exc:
        snapshot = {"state": "unknown", "detail": str(exc)[:240]}
    snapshot.update(run_id=config["run_id"], checked_at=datetime.now(timezone.utc).isoformat())
    return snapshot


def read_state(path, run_id):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    if not isinstance(data, dict) or data.get("run_id") != run_id:
        raise ValueError(f"invalid state or a different run in {path.name}")
    return data


def save(path, data):
    fd, temporary = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False, allow_nan=False)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


class WatcherBusy(Exception):
    pass


@contextmanager
def writer_lock(directory):
    directory.mkdir(parents=True, exist_ok=True)
    with (directory / "watch.lock").open("a+b") as handle:
        try:
            if os.name == "nt":
                import msvcrt
                if handle.tell() == 0:
                    handle.write(b"0")
                    handle.flush()
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            if exc.errno in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
                raise WatcherBusy("another watcher owns this run") from exc
            raise
        yield
        # The OS also releases this lock when the owner exits unexpectedly.


def watch(config, directory):
    run_id = config["run_id"]
    event_path = directory / "event.json"
    latest_path = directory / "latest.json"
    event = read_state(event_path, run_id)
    if event and not event.get("acknowledged"):
        return event
    latest = read_state(latest_path, run_id)
    while True:
        snapshot = probe(config)
        state = snapshot["state"]
        unknowns = latest.get("unknown_streak", 0) + 1 if state == "unknown" else 0
        latest = {"run_id": run_id, "snapshot": snapshot, "unknown_streak": unknowns,
                  "last_reliable": latest.get("last_reliable") if state == "unknown" else snapshot}
        save(latest_path, latest)
        if state in ("interrupted", "complete", "paused") or unknowns >= 3:
            event = {"run_id": run_id, "event_id": uuid4().hex, "state": state, "snapshot": snapshot}
            save(event_path, event)
            return event
        time.sleep(config["interval_minutes"] * 60)


def acknowledge(config, directory, event_id):
    path = directory / "event.json"
    event = read_state(path, config["run_id"])
    if event.get("event_id") != event_id:
        raise ValueError("the pending event ID differs")
    if event["state"] == "complete":
        raise ValueError("retain the completion event as the final receipt")
    if not event.get("acknowledged"):
        snapshot = probe(config)
        if snapshot["state"] not in ("running", "complete"):
            raise ValueError("the probe has not yet confirmed recovery or completion")
        save(directory / "latest.json", {"run_id": config["run_id"], "snapshot": snapshot,
                                       "last_reliable": snapshot, "unknown_streak": 0})
        event["acknowledged"] = True
        save(path, event)
    return {"run_id": config["run_id"], "acknowledged": event_id}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("wait", "status", "ack"))
    parser.add_argument("config", type=Path)
    parser.add_argument("event_id", nargs="?")
    args = parser.parse_args()
    if (args.operation == "ack") != bool(args.event_id):
        parser.error("supply an event ID only for ack")
    config = config_from(args.config)
    directory = Path(config["state_dir"])
    if args.operation == "status":
        result = probe(config)
        if result["state"] == "unknown":
            latest = read_state(directory / "latest.json", config["run_id"])
            if latest.get("last_reliable"):
                result["last_reliable"] = latest["last_reliable"]
    else:
        with writer_lock(directory):
            if args.operation == "wait":
                result = watch(config, directory)
            else:
                result = acknowledge(config, directory, args.event_id)
    print(json.dumps(result, ensure_ascii=True, allow_nan=False), flush=True)


if __name__ == "__main__":
    try:
        main()
    except WatcherBusy as exc:
        print(str(exc), file=sys.stderr)
        sys.exit(3)
    except (OSError, ValueError, KeyError, TypeError, OverflowError) as exc:
        print(f"watcher: {exc}", file=sys.stderr)
        sys.exit(2)
