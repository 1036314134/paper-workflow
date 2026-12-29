"""Read-only NVIDIA and host telemetry. No CUDA context or third-party imports."""
import csv
import ctypes as ct
import math
import os
from pathlib import Path
import re
import subprocess
import sys


def parent_pids() -> dict[int, int]:
    """Return child -> parent for the current process snapshot."""
    result = {}
    if os.name == "nt":
        class Entry(ct.Structure):  # PROCESSENTRY32W, including the pointer-sized heap ID
            _fields_ = [("size", ct.c_uint32), ("usage", ct.c_uint32), ("pid", ct.c_uint32),
                        ("heap", ct.c_size_t), ("module", ct.c_uint32), ("threads", ct.c_uint32),
                        ("parent", ct.c_uint32), ("priority", ct.c_int32), ("flags", ct.c_uint32),
                        ("exe", ct.c_wchar * 260)]

        kernel = ct.WinDLL("kernel32", use_last_error=True)
        kernel.CreateToolhelp32Snapshot.restype = ct.c_void_p
        handle = ct.c_void_p(kernel.CreateToolhelp32Snapshot(2, 0))
        if handle.value == ct.c_void_p(-1).value:
            raise ct.WinError(ct.get_last_error())
        try:
            entry = Entry(ct.sizeof(Entry))
            ok = kernel.Process32FirstW(handle, ct.byref(entry))
            while ok:
                result[entry.pid] = entry.parent
                ok = kernel.Process32NextW(handle, ct.byref(entry))
            if not result or ct.get_last_error() != 18:  # ERROR_NO_MORE_FILES
                raise ct.WinError(ct.get_last_error())
        finally:
            kernel.CloseHandle(handle)
    else:
        for path in Path("/proc").iterdir():
            if path.name.isdecimal():
                try:
                    stat = (path / "stat").read_bytes().rsplit(b") ", 1)[-1].split()
                    result[int(path.name)] = int(stat[1])
                except (FileNotFoundError, PermissionError, ProcessLookupError):
                    continue  # exited or hidden; no parent may be inferred
                except (IndexError, ValueError) as error:
                    raise OSError("invalid process stat") from error
    return result


def process_birth(pid: int) -> str | None:
    """A PID alone can be recycled. Only return None for a known dead process."""
    if type(pid) is not int or not 0 < pid <= 0xffffffff:
        raise ValueError("invalid PID")
    if os.name == "nt":
        kernel = ct.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.restype = ct.c_void_p
        handle = ct.c_void_p(kernel.OpenProcess(0x101000, False, pid))  # query limited + synchronize
        if not handle:
            if ct.get_last_error() == 87:  # ERROR_INVALID_PARAMETER
                return None
            raise ct.WinError(ct.get_last_error())
        try:
            result = kernel.WaitForSingleObject(handle, 0)
            if result == 0:
                return None
            times = [ct.c_uint64() for _ in range(4)]
            if result != 258 or not kernel.GetProcessTimes(handle, *(ct.byref(t) for t in times)):
                raise ct.WinError(ct.get_last_error())
            return str(times[0].value)
        finally:
            kernel.CloseHandle(handle)
    if sys.platform != "linux" or pid >= 2**31:
        raise OSError("cannot verify process identity on this platform")
    try:
        fields = Path(f"/proc/{pid}/stat").read_bytes().rsplit(b") ", 1)[-1].split()
    except FileNotFoundError:
        try:
            os.kill(pid, 0)  # distinguish hidden /proc entries from dead processes
        except ProcessLookupError:
            return None
        raise OSError("process identity unavailable")
    if len(fields) < 20 or not fields[19].isdigit():
        raise OSError("invalid process stat")
    if fields[0] in (b"Z", b"X"):
        return None
    boot = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    return f"{boot}:{int(fields[19])}"


def _cpu_ticks():
    """Total and idle counters, sampled on either side of the driver queries."""
    try:
        if os.name == "nt":
            idle, kernel, user = ct.c_uint64(), ct.c_uint64(), ct.c_uint64()
            if ct.windll.kernel32.GetSystemTimes(ct.byref(idle), ct.byref(kernel), ct.byref(user)):
                return kernel.value + user.value, idle.value
        else:
            times = list(map(int, Path("/proc/stat").read_text().splitlines()[0].split()[1:9]))
            return sum(times), times[3] + times[4]
    except (OSError, IndexError, ValueError):
        return None


def _free_ram():
    if os.name == "nt":
        class MemoryStatus(ct.Structure):
            _fields_ = [("size", ct.c_uint32), ("load", ct.c_uint32), ("bytes", ct.c_uint64 * 7)]
        status = MemoryStatus(ct.sizeof(MemoryStatus))
        if ct.windll.kernel32.GlobalMemoryStatusEx(ct.byref(status)):
            return status.bytes[1] / 2**20
    else:
        try:
            for line in Path("/proc/meminfo").read_text().splitlines():
                if line.startswith("MemAvailable:"):
                    return int(line.split()[1]) / 1024
        except (OSError, IndexError, ValueError):
            return None


def _smi(*args):
    try:
        return subprocess.run(["nvidia-smi", *args], capture_output=True, check=True, timeout=8,
                              encoding="utf-8", errors="replace",
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
    except subprocess.SubprocessError as error:
        raise OSError(f"NVIDIA telemetry failed: {error}") from error


def _dedicated():
    """WDDM reports N/A in nvidia-smi. Read dedicated bytes from Windows PDH."""
    class Value(ct.Structure):
        _fields_ = [("status", ct.c_uint32), ("value", ct.c_double)]

    class Item(ct.Structure):
        _anonymous_ = ("counter",)
        _fields_ = [("name", ct.c_wchar_p), ("counter", Value)]

    pdh = ct.windll.pdh
    query, counter = ct.c_void_p(), ct.c_void_p()
    if pdh.PdhOpenQueryW(None, 0, ct.byref(query)):
        return {}
    try:
        path = r"\GPU Process Memory(*)\Dedicated Usage"
        if pdh.PdhAddEnglishCounterW(query, path, 0, ct.byref(counter)) or pdh.PdhCollectQueryData(query):
            return {}
        size, count = ct.c_uint32(), ct.c_uint32()
        args = (counter, 0x200, ct.byref(size), ct.byref(count))  # PDH_FMT_DOUBLE
        get = pdh.PdhGetFormattedCounterArrayW
        if get(*args, None) & 0xffffffff != 0x800007d2:  # PDH_MORE_DATA
            return {}
        buf = ct.create_string_buffer(size.value)
        if get(*args, buf):
            return {}
        memory = {}
        for item in (Item * count.value).from_buffer(buf):
            match = re.match(r"pid_(\d+)_", item.name)
            if match and item.status in (0, 1):
                pid = int(match[1])
                # Multiple adapter instances cannot be attributed by PID alone.
                memory[pid] = None if pid in memory else item.value / 2**20
        return memory
    finally:
        pdh.PdhCloseQuery(query)


def _windows_processes(gpus):
    # --query-compute-apps includes C+G desktop applications under WDDM.
    table = _smi().partition("Processes:")[2]
    divider = re.search(r"^\|=+\|$", table, re.MULTILINE)
    if not divider or "PID" not in table or "Type" not in table or not table.rstrip().endswith("+"):
        raise ValueError("unknown process table")
    active = {g["index"]: {} for g in gpus}
    rows = table[divider.end():].strip().splitlines()[:-1]
    if len(rows) == 1 and rows[0].strip("| ") == "No running processes found":
        return active
    if not rows:
        raise ValueError("missing process rows")
    for line in rows:
        row = re.match(r"\|\s*(\d+)\s+(?:(?:N/A|\d+)\s+(?:N/A|\d+)\s+)?(\d+)\s+(\S+)\s+", line)
        if not row or row[3] not in ("G", "C", "C+G"):
            raise ValueError("unknown process row")
        if row[3] == "C":
            active[int(row[1])][int(row[2])] = None
    if any(active.values()):
        try:
            memory = _dedicated()
        except (OSError, AttributeError):
            memory = {}
        for processes in active.values():
            for pid in processes:
                processes[pid] = memory.get(pid)
    return active


def _compute_processes(gpus):
    if os.name == "nt":
        return _windows_processes(gpus)
    indices = {g["uuid"]: g["index"] for g in gpus}
    active = {i: {} for i in indices.values()}
    data = _smi("--query-compute-apps=gpu_uuid,pid,used_gpu_memory", "--format=csv,noheader,nounits")
    for uuid, pid, used in csv.reader(data.splitlines(), skipinitialspace=True):
        value = None if used in ("[N/A]", "N/A", "[Not Supported]") else float(used)
        if value is not None and not (0 <= value < math.inf):
            raise ValueError("invalid process memory")
        active[indices[uuid]][int(pid)] = value
    return active


def probe() -> list[dict]:
    """None means unknown, including when the process table is unavailable."""
    start = _cpu_ticks()
    fields = "uuid,index,name,memory.total,memory.free,memory.used,utilization.gpu"
    data = _smi("--query-gpu=" + fields, "--format=csv,noheader,nounits")
    gpus = []
    try:
        rows = list(csv.reader(data.splitlines(), skipinitialspace=True, strict=True))
    except csv.Error as error:
        raise ValueError("invalid NVIDIA telemetry") from error
    for uuid, index, name, total, free, used, util in rows:
        total, free, used, util = map(float, (total, free, used, util))
        if not (uuid.startswith("GPU-") and int(index) >= 0 and 0 < total < math.inf
                and free >= 0 and used >= 0 and free + used <= total + 1 and 0 <= util <= 100):
            raise ValueError("invalid GPU telemetry")
        if any(g["index"] == int(index) or g["uuid"] == uuid for g in gpus):
            raise ValueError("duplicate GPU")
        gpus.append(dict(uuid=uuid, index=int(index), name=name, total_mib=total, free_mib=free,
                         used_mib=used, util=util))
    if not gpus:
        raise ValueError("no NVIDIA GPU found")
    try:
        processes = _compute_processes(gpus)
    except (OSError, ValueError, KeyError, csv.Error):
        processes = {}
    end = _cpu_ticks()
    cpu = None
    if start and end and end[0] > start[0]:
        cpu = max(0, min(100, 100 * (1 - (end[1] - start[1]) / (end[0] - start[0]))))
    ram = _free_ram()
    for gpu in gpus:
        gpu.update(processes=processes.get(gpu["index"]), ram_free_mib=ram, cpu=cpu)
    return gpus
