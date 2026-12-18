"""Exercise the command line with synthetic tables only."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


class Results(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.table = self.root / "table.csv"
        self.table.write_text("id,x,b,set\na,1,2,test\nb,6,8,test\nc,9,9,dev\n", encoding="utf-8-sig")
        self.claim = dict(id="C1", at="Table 1", source="table.csv", stat="reduction_pct",
                          value="x", baseline="b", reported=30, n=2, where={"set": "test"},
                          unit="id", expected_units=["a", "b"])
        self.plan = dict(run_id="sample", stage="evaluation", claims=[self.claim])

    def cli(self, expected, *flags):
        (self.root / "plan.json").write_text(json.dumps(self.plan), encoding="utf-8")
        script = Path(__file__).resolve().with_name("check_results.py")
        result = subprocess.run([sys.executable, "-I", "-B", script, "plan.json", *flags], cwd=self.root,
                                encoding="utf-8", capture_output=True, timeout=15)
        self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
        self.assertEqual(json.loads(result.stdout)["exit_code"], expected)
        return json.loads(result.stdout)

    def test_averaging_order_and_direction(self):
        for op, expected in (("mean_reduction_pct", 37.5), ("increase_pct", -30), ("difference", -1.5),
                             ("wins", 2), ("losses", 0), ("ties", 0), ("win_rate_pct", 100)):
            r = dict(self.claim, id=op, stat=op, reported=expected)
            if op in ("wins", "losses", "ties", "win_rate_pct"):
                r["better"] = "lower"
            self.plan["claims"].append(r)
        self.cli(0)
        self.claim.update(reported=37.5)
        report = self.cli(1, "--record", "bad.json")
        self.assertEqual(report["checks"]["C1"]["computed"], "30")
        self.assertFalse((self.root / "bad.json").exists())

    def test_json_and_rounding(self):
        (self.root / "r.json").write_text('[{"x":0.2,"b":0.5},{"x":0.31,"b":0.5}]', encoding="utf-8")
        r = dict(id="A", at="Fig 1", source="r.json", stat="mean", value="x", reported=0.26, n=2, atol=0.005)
        self.plan["claims"] = [r, dict(r, id="B", stat="percentage_points", baseline="b", reported=-24.5)]
        self.cli(0)
        r["atol"] = 0.004
        self.cli(1)

    def test_handoff_detects_even_unchanged_average_and_edited_claim(self):
        self.cli(0, "--record", "check.json")
        self.cli(0, "--verify", "check.json")
        self.cli(2, "--record", "check.json")
        self.table.write_text("id,x,b,set\na,2,2,test\nb,5,8,test\n", encoding="utf-8")
        self.assertTrue(self.cli(1, "--verify", "check.json")["checks"]["C1"]["match"])
        self.plan["stage"] = "other"
        self.assertIn("plan.json", self.cli(1, "--verify", "check.json")["issues"][0]["changed_inputs"])

    def test_denominator_missing_duplicate_filter_and_invalid_data(self):
        for bad in (dict(n=3), dict(where={"set": "no"}), dict(expected_units=["b", "c"]),
                    dict(value="missing"), dict(reported=True), dict(atol=-1), dict(source="../data.csv"),
                    dict(manuscript="table.csv", quote="no such sentence")):
            self.plan["claims"] = [{**self.claim, **bad}]
            self.cli(1)
        self.plan["claims"] = [self.claim]
        for value in ("NaN", "", "Inf"):
            self.table.write_text(f"id,x,b,set\na,{value},2,test\nb,6,8,test\n", encoding="utf-8")
            self.cli(1)
        self.table.write_text("id,x,b,set\na,1,0,test\nb,6,0,test\n", encoding="utf-8")
        self.cli(1)
        self.table.write_text("id,x,b,set\na,1,2,test\na,6,8,test\n", encoding="utf-8")
        self.cli(1)

    def test_duplicates_and_empty(self):
        self.plan["claims"] *= 2
        self.cli(2)
        self.plan["claims"] = []
        self.cli(2)


if __name__ == "__main__":
    unittest.main()
