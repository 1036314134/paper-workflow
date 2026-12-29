"""Check history import and reservation estimates with synthetic receipts."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gpu_history import estimate, read_peaks


class History(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def write(self, name, contents):
        path = self.root / name
        path.write_text(contents, encoding="utf-8-sig")
        return path

    def test_match_same_object_across_formats(self):
        a = self.write("a.json", '{"n":2,"rows":[{"peak_bytes":9},{"n":2,"peak_bytes":1048576}]}')
        b = self.write("b.jsonl", '{"n":3,"peak_bytes":0}\n\n{"n":2,"peak_bytes":2097152}\n')
        c = self.write("c.csv", "n,peak_bytes\n2,524288\n4,1\n")
        self.assertEqual(read_peaks([a, b, c, a], "peak_bytes", {"n": "2"}), [1, 2, 0.5])
        with self.assertRaises(ValueError):
            read_peaks([a], "peak_bytes", {"n": "3"})

    def test_invalid_source_or_measurement(self):
        for value in ["0", "-2", "true", "null", "NaN", "Infinity", "1.5", '""', str(2**53)]:
            with self.subTest(value=value), self.assertRaises(ValueError):
                read_peaks([self.write("bad.json", '{"peak_bytes":' + value + '}')], "peak_bytes", {})
        for name, data in [("a.txt", '{"peak_bytes":2}'), ("b.json", '{"peak_bytes":1,"peak_bytes":2}'),
                           ("c.csv", "peak_bytes,peak_bytes\n1,2"), ("d.csv", "peak_bytes,x\n1")]:
            with self.subTest(name=name), self.assertRaises(ValueError):
                read_peaks([self.write(name, data)], "peak_bytes", {})
        with self.assertRaises(ValueError):
            read_peaks([self.write("e.csv", "peak_mib\n1")], "peak_mib", {})

    def test_import_limit(self):
        file = self.write("a.json", '{"peak_bytes":1}')
        with patch("gpu_history.MIB", 1), self.assertRaises(ValueError):
            read_peaks([file], "peak_bytes", {})


class Estimates(unittest.TestCase):
    def test_unknown_and_requested_floor(self):
        self.assertEqual(estimate([]), dict(samples=0, peak_mib=None, budget_mib=None, basis="unknown"))
        self.assertEqual(estimate([], 1600)["budget_mib"], 1600)
        record = dict(kind="process", samples=7, peak_mib=1024)
        self.assertEqual(estimate([record], 1600)["budget_mib"], 1600)
        self.assertEqual(estimate([record], 256)["budget_mib"], 1280)

    def test_largest_adjusted_bound_beats_largest_raw_value(self):
        records = [dict(kind="allocated", peak_mib=801, samples=2),
                   dict(kind="process", peak_mib=1200, samples=3),
                   dict(kind="reserved", peak_mib=1000, samples=4)]
        self.assertEqual(estimate(records), dict(samples=9, peak_mib=1200, budget_mib=1984, basis="allocated"))
        self.assertEqual(estimate(records[::-1]), estimate(records))
        self.assertEqual(estimate(records[1:])["budget_mib"], 1920)

    def test_corrupt_history_and_invalid_budget(self):
        for bad in [0, -1, float("nan"), float("inf"), True, "3", 2**62]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                estimate([], bad)
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                estimate([dict(kind="process", samples=1, peak_mib=bad)])
        for bad in [{"kind": "unknown"}, {"samples": 0}, {"samples": True}]:
            with self.assertRaises(ValueError):
                estimate([dict(kind="allocated", samples=1, peak_mib=7) | bad])


if __name__ == "__main__":
    unittest.main()
