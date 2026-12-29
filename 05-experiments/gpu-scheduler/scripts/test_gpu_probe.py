"""Synthetic GPU responses and a short-lived CPU-only helper."""
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch


spec = importlib.util.spec_from_file_location("gpu_probe", Path(__file__).with_name("gpu_probe.py"))
gp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gp)

DEVICES = ("GPU-a, 1, First, 8192, 6144, 1888, 15\n"
           "GPU-b, 0, Second, 4096, 2048, 1900, 22\n")
HEADER = "| Processes: |\n| GPU GI CI PID Type Process name GPU Memory |\n| ID ID Usage |\n|========|\n"


class Probe(unittest.TestCase):
    def test_process_identity_and_lineage(self):
        with subprocess.Popen([sys.executable, "-I", "-B", "-c", "input()"], stdin=subprocess.PIPE) as child:
            try:
                birth = gp.process_birth(child.pid)
                self.assertTrue(birth)
                self.assertEqual(gp.parent_pids()[child.pid], os.getpid())
                self.assertEqual(gp.process_birth(child.pid), birth)
            finally:
                child.communicate(b"\n", timeout=10)
            self.assertIsNone(gp.process_birth(child.pid))
        with self.assertRaises(ValueError):
            gp.process_birth(-1)

    def test_linux_mapping_by_uuid(self):
        apps = "GPU-b, 42, 500\nGPU-a, 52, [N/A]\n"
        with patch.object(gp, "_smi", side_effect=[DEVICES, apps]), patch.object(gp.os, "name", "posix"), \
                patch.object(gp, "_cpu_ticks", side_effect=[(200, 30), (300, 50)]), \
                patch.object(gp, "_free_ram", return_value=8000):
            first, second = gp.probe()
        self.assertEqual(first["processes"], {52: None})
        self.assertEqual(second["processes"], {42: 500})
        self.assertEqual(first["cpu"], 80)
        self.assertEqual(second["ram_free_mib"], 8000)

    def test_desktop_and_compute(self):
        table = HEADER + ("| 0 N/A N/A 42 C+G desktop N/A |\n| 0 N/A N/A 64 G drawing N/A |\n"
                          "| 1 N/A N/A 123 C python N/A |\n| 1 N/A N/A 124 C unknown N/A |\n+=======+\n")
        with patch.object(gp, "_smi", return_value=table), \
                patch.object(gp, "_dedicated", return_value={123: 251.5, 42: 200}):
            self.assertEqual(gp._windows_processes([dict(index=0), dict(index=1)]),
                             {0: {}, 1: {123: 251.5, 124: None}})

    def test_no_compute_and_unavailable_are_different(self):
        with patch.object(gp, "_smi", return_value=HEADER + "| No running processes found |\n+======+"):
            self.assertEqual(gp._windows_processes([dict(index=0)]), {0: {}})
        for invalid in ["", HEADER + "| unknown row |\n+======+", HEADER + "| 0 123 C app |\n"]:
            with patch.object(gp, "_smi", return_value=invalid), self.assertRaises(ValueError):
                gp._windows_processes([dict(index=0)])
        with patch.object(gp, "_smi", side_effect=[DEVICES, OSError("driver query failed")]):
            self.assertTrue(all(device["processes"] is None for device in gp.probe()))

    def test_unknown_capacity_or_identity(self):
        for invalid in ("", DEVICES * 2, DEVICES.replace("6144", "nan"), DEVICES.replace("15", "101")):
            with patch.object(gp, "_smi", return_value=invalid), self.assertRaises(ValueError):
                gp.probe()

    def test_timeout_is_failure(self):
        with patch.object(subprocess, "run", side_effect=subprocess.TimeoutExpired("nvidia-smi", 1)), \
                self.assertRaises(OSError):
            gp.probe()


if __name__ == "__main__":
    unittest.main()
