"""Regression tests for live comparisons, saved failures and gate reproduction."""
import json
import os
import shlex
import tempfile
import unittest

from python_anything import bench, diffcmd, fuzz, gate, record, report, workspace
from python_anything.util import write_json
from tests.helpers import read, run_cli, write


class FuzzTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = tmp.name
        self.ws = workspace.create_workspace(
            self.repo, "sample", {"file": "source.py", "callable": "sample"}, "sample"
        )
        self.path = self.ws["_dir"]

    def functions(self, original, port):
        write(os.path.join(self.repo, "source.py"), original)
        write(workspace.port_source_path(self.ws), port)

    def test_same_seed_catches_port_that_only_knows_recorded_inputs(self):
        original = "def sample(*, text: str):\n    return text\n"
        self.functions(original, original)
        record.record(self.ws, count=24, seed=42)
        known = {case["kwargs"]["text"] for case in record.load_cases(self.ws)}
        write(workspace.port_source_path(self.ws),
              "def sample(*, text):\n    return text if text in %r else None\n" % sorted(known))
        result = gate.run_gate(self.ws, seed=42, fuzz_count=16, min_time=0.001, trials=1)
        self.assertEqual(result["recorded"]["matched"], 24)
        self.assertEqual(result["fuzz"]["fresh"], 16)
        self.assertEqual(result["fuzz"]["saved"], 16)
        self.assertEqual(result["verdict"], "failed")
        self.assertEqual(len({c["kwargs"]["text"] for c in record.load_cases(self.ws)}), 40)
        self.assertEqual(len(diffcmd.run_diff(self.ws)["mismatches"]), 16)

    def test_text_output_without_recording_and_stable_saved_ids(self):
        self.functions("def sample(text: str): return text", "def sample(text): return None")
        args = ("fuzz", self.path, "--count", "3", "--seed", "0")
        code, out, err = run_cli(*args, "--save")
        self.assertEqual(code, 1, out + err)
        self.assertIn("0/3 fresh inputs match (seed 0)", out)
        self.assertIn("appended 3", out)
        code, out, err = run_cli(*args, "--save", "--json")
        self.assertEqual(code, 1, out + err)
        rows = record.load_cases(self.ws)
        self.assertEqual(len({row["id"] for row in rows}), 6)
        self.assertEqual(len({row["args"][0] for row in rows}), 6)
        self.assertEqual([mm["id"] for mm in json.loads(out)["mismatches"]], [r["id"] for r in rows[3:]])

    def test_small_domain_rechecks_without_duplicating_regressions(self):
        self.functions("def sample(flag: bool): return flag", "def sample(flag): return not flag")
        record.record(self.ws, count=1, seed=4)
        first = fuzz.run_fuzz(self.ws, count=10, seed=4, save_failures=True)
        self.assertEqual((first["fresh"], first["saved"]), (1, 1))
        second = fuzz.run_fuzz(self.ws, count=10, seed=4, save_failures=True)
        self.assertEqual((second["fresh"], second["count"], second["saved"]), (0, 2, 0))
        self.assertEqual(second["matched"], 0)
        self.assertIn("no new inputs", fuzz.render_fuzz(second))
        self.assertEqual(len(record.load_cases(self.ws)), 2)

    def test_no_arguments_and_success_output(self):
        self.functions("def sample(): return 1", "def sample(): return 1")
        record.record(self.ws)
        code, out, err = run_cli("fuzz", self.path)
        self.assertEqual(code, 0, out + err)
        self.assertIn("1/1 rechecked inputs", out)
        self.assertIn("No new mismatches", out)

    def test_comparison_options_and_report_exit_status(self):
        self.functions("def sample(x: int): return 1.0", "def sample(x): print(x); return 1.0000000001")
        record.record(self.ws, count=4)
        for cmd in ("diff", "fuzz"):
            code, out, err = run_cli(cmd, self.path, "--ignore-stdout")
            self.assertEqual(code, 0, out + err)
            code, out, err = run_cli(cmd, self.path, "--ignore-stdout", "--float-tol", "0")
            self.assertEqual(code, 1, out + err)
            self.assertIn("expected 1.0", out)
        code, out, err = run_cli("report", self.path, "--gate", "--fuzz", "2", "--seed", "0",
                                 "--min-time", "0.001", "--float-tol", "0", "--error-match", "exact",
                                 "--ignore-stdout")
        self.assertEqual(code, 1, out + err)
        data = json.loads(read(workspace.gate_path(self.ws)))
        self.assertEqual(data["recorded"]["matched"], 0)
        self.assertEqual(data["fuzz"]["matched"], 0)
        self.assertEqual(data["comparison"], {"float_tol": 0, "error_match": "exact", "ignore_stdout": True})
        md = read(workspace.report_path(self.ws))
        self.assertIn("GATE FAILED", md)
        self.assertNotIn("python-anything record ", md)
        self.assertIn("--float-tol 0.0 --error-match exact --ignore-stdout", md)
        self.assertIn("--seed 0", md)
        self.assertIn("--fuzz 2", md)
        diff = next(line for line in md.splitlines() if line.startswith("python-anything diff "))
        code, out, err = run_cli(*shlex.split(diff)[1:], cwd=self.repo)
        self.assertEqual(code, 1, out + err)
        self.assertIn("0/6 cases match", out)
        self.assertEqual(run_cli("report", self.path)[0], 0)

    def test_type_changing_mutation_requires_clean_benchmark_inputs(self):
        self.functions("def sample(items): items[0] = True", "def sample(items): items[0] = 1")
        path = write(os.path.join(self.repo, "inputs.jsonl"), "[[1]]\n")
        record.record(self.ws, inputs_path=path)
        self.assertEqual(diffcmd.run_diff(self.ws)["matched"], 0)
        result = bench.run_bench(self.ws, loops=2, trials=1)
        self.assertTrue(result["impure_inputs"])

    def test_legacy_gate_report(self):
        write_json(workspace.gate_path(self.ws), {"verdict": "failed", "checks": []})
        self.assertIn("GATE FAILED", report.build_report_md(self.ws))

    def test_invalid_options_fail_before_running(self):
        for opts in [("gate", "--fuzz", "-1"), ("fuzz", "--count", "0"), ("diff", "--float-tol", "nan"),
                     ("fuzz", "--float-tol", "-1"), ("port", "--float-tol", "inf")]:
            with self.subTest(opts=opts):
                code, _, err = run_cli(opts[0], self.path, *opts[1:])
                self.assertEqual(code, 2)
                self.assertNotIn("Traceback", err)
                self.assertRegex(err, "tolerance|count")
