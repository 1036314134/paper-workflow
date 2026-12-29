"""Admission, actual foreground launches and independent scheduler processes (CPU only)."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import gpu
import gpu_queue as q


def card(index=0, **overrides):
    return dict(uuid=f"GPU-{index}", index=index, total_mib=12288, used_mib=4096,
                free_mib=8192, processes={}, ram_free_mib=16384, cpu=20, util=45) | overrides


def request(**changes):
    return dict(job="next", eligible=["GPU-0"], exclusive=False, ram_mib=1024) | changes


def active(**changes):
    return request(job="first", gpu="GPU-0", started=0, budget_mib=3072, gpu_samples=3,
                   worker=q.identity(os.getpid())) | changes


def decision(g, running=(), mib=2048, **kwargs):
    measured = [dict(kind="process", peak_mib=512, samples=1)] if mib else []
    return q.decide([g], list(running), request(**kwargs), q.estimate(measured, mib))


class Admission(unittest.TestCase):
    def test_unmeasured_jobs_need_headroom_even_with_a_manual_number(self):
        for mib in (None, 512):
            sizing = q.estimate([], mib)
            d = q.decide([card(free_mib=q.RESERVE+1)], [], request(), sizing)
            self.assertEqual(d["decision"], "queue")
            self.assertTrue(d["needs_measurement"])
            self.assertTrue(d["exclusive"])
            self.assertEqual(d["cards"][0]["required_mib"], 5120)
            self.assertEqual(q.decide([card()], [active()], request(), sizing)["decision"], "queue")
            cards = [card(util=4), card(1, free_mib=10000, util=15)]
            d = q.decide(cards, [], request(eligible=["GPU-0", "GPU-1"]), sizing)
            self.assertEqual(d["gpu"], "GPU-1")

    def test_reference_is_distinct_from_a_matching_measurement(self):
        history = dict(profiles={"other": dict(measured=dict(kind="process", samples=4, peak_mib=1024))})
        sizing = q.describe(history, "new", reference="other")
        self.assertEqual((sizing["budget_mib"], sizing["samples"], sizing["reference_samples"]), (1280, 0, 4))
        self.assertTrue(q.decide([card()], [], request(), sizing)["exclusive"])
        self.assertEqual(q.describe(history, "new", 2000, "other")["budget_mib"], 2000)
        self.assertNotIn("new", history["profiles"])
        with self.assertRaises(ValueError):
            q.describe(history, "new", reference="missing")
        history["profiles"]["new"] = dict(measured=dict(kind="process", samples=1, peak_mib=2048))
        exact = q.describe(history, "new", reference="other")
        self.assertEqual((exact["budget_mib"], exact["samples"]), (2560, 1))
        self.assertFalse(q.decide([card()], [active()], request(), exact)["exclusive"])

    def test_unknown_and_timing_are_exclusive(self):
        for kwargs in [dict(mib=None), dict(exclusive=True)]:
            self.assertEqual(decision(card(), **kwargs)["decision"], "start")
            self.assertTrue(decision(card(), **kwargs)["exclusive"])
            self.assertEqual(decision(card(), [active()], **kwargs)["decision"], "queue")
        self.assertEqual(decision(card(), [active(exclusive=True)])["decision"], "queue")

    def test_large_estimate_can_only_use_idle_device_without_sharing_margin(self):
        history = dict(profiles={"model": dict(imports={"v1": dict(kind="allocated", samples=1, peak_mib=8038)})})
        sizing = q.describe(history, "model")
        device = card(free_mib=11000)
        d = q.decide([device], [], request(), sizing)
        self.assertEqual((d["budget_mib"], d["shared_budget_mib"]), (8832, 11008))
        self.assertTrue(d["exclusive"])
        self.assertEqual(d["decision"], "start")
        self.assertEqual(q.decide([card()], [], request(), sizing)["decision"], "queue")
        self.assertEqual(q.decide([device], [active()], request(), sizing)["decision"], "queue")
        pinned = q.describe(history, "model", 10400)
        self.assertEqual(q.decide([device], [], request(), pinned)["decision"], "infeasible")

    def test_reserve_remaining_growth_once(self):
        # 8192 free - 2048 reserve - (3072 promised - 2048 resident) = 5120.
        g = card(processes={os.getpid(): 2048})
        self.assertEqual(decision(g, [active()], 5120)["decision"], "start")
        self.assertEqual(decision(g, [active()], 5121)["decision"], "queue")
        self.assertEqual(decision(card(processes={os.getpid(): None}), [active()], 5120)["decision"], "queue")
        with patch.object(q, "parent_pids", return_value={70001: 70002, 70002: os.getpid()}):
            self.assertEqual(decision(card(processes={70001: 2048}), [active()], 5120)["decision"], "start")

    def test_busy_unknown_excess_and_outsiders(self):
        for change in (dict(processes={4242: 16}), dict(processes=None), dict(util=86), dict(cpu=91),
                       dict(ram_free_mib=2048), dict(ram_free_mib=None), dict(free_mib=3900)):
            with self.subTest(change=change):
                self.assertEqual(decision(card(**change))["decision"], "queue")
        self.assertEqual(decision(card(), mib=11000)["decision"], "infeasible")
        for jobs in ([active(), active(job="second")], [active(started=time.time())], [active(recent_util=96)]):
            self.assertEqual(decision(card(), jobs)["decision"], "queue")
        self.assertEqual(decision(card(), [active(gpu_samples=1)])["decision"], "queue")

    def test_over_budget_before_next_monitor_sample(self):
        with patch.object(q, "parent_pids", return_value={70001: os.getpid()}):
            for pids in ({os.getpid(): 2000}, {os.getpid(): 2000, 70001: None}):
                d = decision(card(processes=pids), [active(budget_mib=1000)], 1200)
                self.assertIn("over_budget", d["cards"][0]["reasons"])
                self.assertEqual(d["decision"], "queue")

    def test_fifo_per_card_and_idle_preference(self):
        for jobs in ([request(job="earlier")], [active()]):
            d = q.decide([card(), card(1, util=70)], jobs,
                         request(eligible=["GPU-0", "GPU-1"]),
                         q.estimate([dict(kind="process", peak_mib=512, samples=1)], 1024))
            self.assertEqual(d["gpu"], "GPU-1")
        self.assertEqual(decision(card(), [request(job="earlier")])["decision"], "queue")
        earlier = request(job="large", eligible=["GPU-0", "GPU-1"], budget_mib=12000)
        self.assertEqual(decision(card(), [earlier])["decision"], "start")

    def test_visible_device_restriction(self):
        gpus = [card(), card(1)]
        with patch.dict(os.environ, CUDA_VISIBLE_DEVICES="GPU-1"):
            self.assertEqual(q.eligible(gpus, "auto"), ["GPU-1"])
            with self.assertRaises(ValueError):
                q.eligible(gpus, "0")
        for value in ("", "-1", "0,9", "GPU-", "GPU-0,0"):
            with patch.dict(os.environ, CUDA_VISIBLE_DEVICES=value), self.assertRaises(ValueError):
                q.eligible(gpus, "auto")

    def test_pid_reuse_or_surviving_worker(self):
        dead = [os.getpid(), "wrong-birth"]
        jobs = [dict(owner=dead), active(owner=dead)]
        remaining = q.live_jobs(dict(jobs=jobs))
        self.assertEqual(remaining, [dict(jobs[1], exclusive=True, orphaned=True)])
        self.assertEqual(decision(card(), remaining)["decision"], "queue")


class Launch(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        for manager in (patch.object(q, "HOME", self.root / "queue"),
                        patch.object(gpu, "probe", return_value=[card()]),
                        patch.dict(os.environ, CUDA_VISIBLE_DEVICES="0"),
                        redirect_stderr(StringIO()), redirect_stdout(StringIO())):
            manager.__enter__()
            self.addCleanup(manager.__exit__, None, None, None)
        self.args = ["run", "--job", "test", "--profile", "demo", "--", sys.executable, "-B", "-c"]

    def test_inspection_does_not_write_or_launch(self):
        with patch.object(subprocess, "Popen", side_effect=AssertionError):
            for argv in [["status"], ["history"], ["plan", "--profile", "demo"]]:
                self.assertEqual(gpu.main(argv), 0)
        self.assertFalse(q.HOME.exists())

    def test_import_idempotence_and_conflict(self):
        path = self.root / "receipt.json"
        argv = ["import", "--profile", "demo", "--kind", "reserved", "--source", "one",
                "--where", "model=a", "--field", "peak_bytes", str(path)]
        path.write_text('{"model":"a","peak_bytes":1048576}', encoding="utf-8")
        for _ in range(2):
            self.assertEqual(gpu.main(argv), 0)
        path.write_text('{"model":"a","peak_bytes":2097152}', encoding="utf-8")
        self.assertEqual(gpu.main(argv), 2)
        self.assertEqual(q.describe(q.read(), "demo")["samples"], 1)
        self.assertNotIn(str(path), str(q.read()))

    def test_param_change_cannot_reuse_old_profile(self):
        cfg = self.root / "params.json"
        cfg.write_text('{"batch":4}', encoding="utf-8")
        path = self.root / "peak.json"
        path.write_text('{"peak_bytes":1048576}', encoding="utf-8")
        args = ["--profile", "example", "--config", str(cfg)]
        self.assertEqual(gpu.main(["import", *args, "--source", "trial", "--kind", "reserved",
                                   "--field", "peak_bytes", str(path)]), 0)
        for batch, cold in [(4, False), (8, True)]:
            cfg.write_text('{"batch":%d}' % batch, encoding="utf-8")
            with redirect_stdout(StringIO()) as out:
                self.assertEqual(gpu.main(["plan", *args]), 0)
            self.assertEqual(json.loads(out.getvalue())["needs_measurement"], cold)
        self.assertNotIn(str(cfg), str(q.read()))
        self.assertNotIn("batch", str(q.read()))

    def test_changed_config_in_queue_never_launches(self):
        cfg = self.root / "params"
        cfg.write_text("first", encoding="utf-8")
        def change_config(_):
            cfg.write_text("second", encoding="utf-8")
        with patch.object(gpu, "probe", return_value=[card(util=98)]), \
                patch.object(time, "sleep", side_effect=change_config), \
                patch.object(subprocess, "Popen", side_effect=AssertionError):
            self.assertEqual(gpu.main(["run", "--config", str(cfg), "--timeout", "2",
                                       *self.args[1:], "pass"]), 2)
        self.assertEqual(q.read()["jobs"], [])

    def test_failed_or_incomplete_overrun_requires_a_successful_solo_run(self):
        job = active(owner=q.identity(os.getpid()), profile="demo", budget_mib=1280)
        with q.locked() as state:
            state["profiles"]["demo"] = dict(measured=dict(kind="process", samples=1, peak_mib=1024))
            q.save(state)
        def record(code, peak, samples, **changes):
            with q.locked() as state:
                state["jobs"].append(dict(job, **changes))
                q.save(state)
            gpu.finish(job, dict(exit_code=code, peak_mib=peak, memory_samples=samples))
            return q.decide([card()], [], request(), q.describe(q.read(), "demo"))
        self.assertFalse(record(7, 100, 3)["exclusive"])
        for d in (record(7, 4096, 8), record(0, 2400, 2), record(0, 1050, 6)):
            self.assertTrue(d["exclusive"])
            self.assertEqual(d["budget_mib"], 5120)
        self.assertTrue(record(0, 1024, 3, exclusive=True, rechecking=2048)["exclusive"])
        clear = record(0, 1024, 5, exclusive=True, rechecking=4096)
        self.assertFalse(clear["exclusive"])
        self.assertEqual(clear["budget_mib"], 5120)

    def test_changed_config_never_poisons_prior_profile(self):
        job = active(owner=q.identity(os.getpid()), profile="demo", budget_mib=1000)
        with q.locked() as state:
            state["jobs"].append(job)
            q.save(state)
        gpu.finish(job, dict(exit_code=0, memory_samples=9, peak_mib=7000, config_changed=True))
        self.assertEqual(q.read()["profiles"], {})
        self.assertEqual(q.read()["jobs"], [])

    def test_partial_process_reading_is_only_a_lower_bound(self):
        with patch.object(q, "attribute", return_value=({"test": [4000, None]}, [])), \
                patch.object(gpu, "SAMPLE", .02):
            self.assertEqual(gpu.main(["run", "--mib", "1280", *self.args[1:], "import time; time.sleep(.3)"]), 0)
        sizing = q.describe(q.read(), "demo")
        self.assertEqual((sizing["samples"], sizing["recheck_mib"]), (0, 4000))
        self.assertTrue(q.decide([card()], [], request(), sizing)["exclusive"])

    def test_short_unknown_run_can_use_a_verified_receipt(self):
        job = active(owner=q.identity(os.getpid()), profile="demo", budget_mib=0)
        with q.locked() as state:
            state["jobs"].append(job)
            q.save(state)
        gpu.finish(job, dict(exit_code=0, memory_samples=1, peak_mib=1024))
        first = q.describe(q.read(), "demo")
        self.assertEqual(first["samples"], 0)
        self.assertNotIn("recheck_mib", first)
        path = self.root / "receipt.json"
        path.write_text('{"peak_bytes":1610612736}', encoding="utf-8")
        self.assertEqual(gpu.main(["import", "--profile", "demo", "--source", "verified",
                                   "--kind", "process", "--field", "peak_bytes", str(path)]), 0)
        second = q.decide([card()], [active()], request(), q.describe(q.read(), "demo"))
        self.assertFalse(second["needs_measurement"])
        self.assertEqual(second["decision"], "start")


    def test_exit_code_mask_and_no_persisted_argv(self):
        code = "import os,sys; assert os.environ['CUDA_VISIBLE_DEVICES']=='GPU-0';sys.exit(7)"
        self.assertEqual(gpu.main(self.args + [code, "not-a-log-field"]), 7)
        self.assertEqual(os.environ["CUDA_VISIBLE_DEVICES"], "0")
        self.assertNotIn("not-a-log-field", str(q.read()))
        self.assertEqual(q.read()["jobs"], [])
        self.assertNotIn("measured", q.read()["profiles"]["demo"])

    def test_missing_command_duplicate_and_timeout(self):
        self.assertEqual(gpu.main(self.args[:6] + [str(self.root / "no-such-program")]), 2)
        self.assertEqual(q.read()["jobs"], [])
        with q.locked() as state:
            state["jobs"].append(request(job="test", owner=q.identity(os.getpid())))
            q.save(state)
        with patch.object(subprocess, "Popen", side_effect=AssertionError):
            self.assertEqual(gpu.main(self.args + ["pass"]), 2)
            self.assertEqual(gpu.main(["run", "--job", "other", "--timeout", "1", *self.args[3:], "pass"]), 2)
        self.assertEqual([r["job"] for r in q.read()["jobs"]], ["test"])

    def test_peak_feedback_on_success(self):
        def fake_probe():
            workers = [j["worker"][0] for j in q.read()["jobs"] if j.get("worker")]
            return [card(processes={pid: 1536 for pid in workers})]

        with patch.object(gpu, "probe", side_effect=fake_probe), patch.object(gpu, "SAMPLE", .02):
            self.assertEqual(gpu.main(self.args + ["import time; time.sleep(.5)"]), 0)
        self.assertEqual(q.describe(q.read(), "demo")["budget_mib"], 1920)
        self.assertEqual(q.describe(q.read(), "demo")["samples"], 1)
        self.assertEqual(q.decide([card()], [active()], request(), q.describe(q.read(), "demo"))["decision"], "start")

    def test_separate_wrappers_overlap_and_wait(self):
        # Simulate a device in separate interpreters. The queue, locks and children are real.
        with q.locked() as state:
            state["profiles"]["demo"] = dict(measured=dict(kind="process", samples=1, peak_mib=1024))
            q.save(state)
        bootstrap = """
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import gpu, gpu_queue as q
q.HOME = Path(sys.argv[2])
gpu.POLL = .05
gpu.SAMPLE = .03
q.WARMUP = 0
def fake_probe():
    g = """ + repr(card()) + """
    g["processes"] = {j["worker"][0]:128 for j in q.read()["jobs"] if j.get("worker")}
    return [g]
gpu.probe = fake_probe
raise SystemExit(gpu.main(sys.argv[3:]))
"""
        work = ("import sys,time;from pathlib import Path;"
                "p=Path(sys.argv[1]);p.write_text(str(time.time()));"
                "time.sleep(.9);p.with_suffix('.done').write_text(str(time.time()))")
        for budget, overlap in [(2048, True), (4096, False)]:
            with self.subTest(budget=budget):
                markers = [self.root / f"{budget}-{j}" for j in range(2)]
                processes = []
                for marker in markers:
                    cmd = [sys.executable, "-B", "-c", bootstrap, str(HERE), str(q.HOME),
                           "run", "--job", marker.name, "--profile", "demo", "--mib", str(budget),
                           "--timeout", "8", "--", sys.executable, "-B", "-c", work, str(marker)]
                    processes.append(subprocess.Popen(cmd, stderr=subprocess.PIPE, text=True))
                for child in processes:
                    err = child.communicate(timeout=15)[1]
                    self.assertEqual(child.returncode, 0, err)
                latest_start = max(float(p.read_text()) for p in markers)
                earliest_end = min(float(p.with_suffix(".done").read_text()) for p in markers)
                self.assertEqual(latest_start < earliest_end, overlap)
                self.assertEqual(q.read()["jobs"], [])


if __name__ == "__main__":
    unittest.main()
