import json
import os
import sys
import tempfile
import unittest

from python_anything import diffcmd, gate, record, workspace
from tests.helpers import BRIDGE_SCRIPT, read, run_cli, write

CALC = '''"""Tiny calculator module for pipeline tests."""


def add_all(nums):
    return sum(nums)


def has_at(text):
    return "@" in text


def safe_div(a, b):
    if b == 0:
        raise ZeroDivisionError("division by zero")
    return a / b
'''

WRONG_ADD_ALL = '''def add_all(nums):
    # drops the last element: a port that is almost right
    return sum(nums[:-1])
'''

SLOW_SAFE_DIV = '''def safe_div(a, b):
    if b == 0:
        raise ZeroDivisionError("division by zero")
    scale = 1
    spin = 0
    while spin < 3000:
        scale = scale * 1
        spin += 1
    return a / b
'''


def make_project(tmp):
    repo = os.path.join(tmp, "calcproj")
    write(os.path.join(repo, "calc.py"), CALC)
    write(os.path.join(repo, "bridge.py"), BRIDGE_SCRIPT)
    return repo


class AutoPortFlowTests(unittest.TestCase):
    def test_port_run_full_pipeline_and_list(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = make_project(tmp)
            code, out, err = run_cli(
                "port", repo, "--function", "calc.py:add_all", "--target", "1.2",
                "--count", "10", "--fuzz", "5", "--min-time", "0.05", "--trials", "3", "--seed", "5",
            )
            self.assertEqual(code, 0, out + err)
            self.assertIn("Gate PASSED", out)
            self.assertIn("Report written:", out)
            ws_dir = os.path.join(repo, ".python-anything", "add_all")
            self.assertTrue(os.path.isfile(os.path.join(ws_dir, "port.json")))
            self.assertTrue(os.path.isfile(os.path.join(ws_dir, "cases.jsonl")))
            report_text = read(os.path.join(ws_dir, "REPORT.md"))
            self.assertIn("GATE PASSED", report_text)
            self.assertIn("Benchmark", report_text)
            self.assertIn("Recorded cases (10)", report_text)

            code, out, err = run_cli("list", repo, "--json")
            self.assertEqual(code, 0, err)
            data = json.loads(out)
            self.assertEqual(len(data["workspaces"]), 1)
            row = data["workspaces"][0]
            self.assertEqual(row["name"], "add_all")
            self.assertEqual(row["gate"], "passed")
            self.assertGreater(row["slowdown"], 1.2)

            code, out, _err = run_cli("list", repo)
            self.assertEqual(code, 0)
            self.assertIn("add_all", out)
            self.assertIn("passed", out)

    def test_port_no_run_writes_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = make_project(tmp)
            code, out, err = run_cli("port", repo, "--function", "calc.py:has_at", "--no-run")
            self.assertEqual(code, 0, out + err)
            ws_dir = os.path.join(repo, ".python-anything", "has_at")
            self.assertTrue(os.path.isfile(os.path.join(ws_dir, "port.py")))
            self.assertFalse(os.path.isfile(os.path.join(ws_dir, "cases.jsonl")))
            self.assertIn("python-anything record", out)

    def test_error_recording_and_custom_port(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = make_project(tmp)
            code, out, err = run_cli("init", repo, "--function", "calc.py:safe_div", "--name", "safe-div", "--target", "1.2")
            self.assertEqual(code, 0, out + err)
            ws_dir = os.path.join(repo, ".python-anything", "safe-div")
            code, out, err = run_cli("record", ws_dir, "--count", "16", "--seed", "9", "--json")
            self.assertEqual(code, 0, out + err)
            rec = json.loads(out)
            self.assertEqual(rec["total"], 16)
            self.assertGreater(rec["raised"], 0)  # b == 0 happens in generated inputs
            code, out, err = run_cli("diff", ws_dir, "--json")
            self.assertEqual(code, 1, "expected diff to reject the NotImplementedError stub")
            self.assertEqual(json.loads(out)["total"], 16)

            # the real slow port passes the whole gate (errors compared by type)
            write(os.path.join(ws_dir, "port.py"), SLOW_SAFE_DIV)
            code, out, err = run_cli("diff", ws_dir)
            self.assertEqual(code, 0, out + err)
            code, out, err = run_cli("gate", ws_dir, "--fuzz", "6", "--seed", "4", "--min-time", "0.05", "--trials", "3", "--json")
            self.assertEqual(code, 0, out + err)
            data = json.loads(out)
            self.assertEqual(data["verdict"], "passed")
            names = [c["name"] for c in data["checks"]]
            self.assertEqual(names, ["port loads", "independent port", "behavior (recorded)", "behavior (fresh inputs)", "slowdown"])


class FailureFlowTests(unittest.TestCase):
    def test_wrong_port_diff_fuzz_save_and_gate_failures(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = make_project(tmp)
            code, out, err = run_cli("init", repo, "--function", "calc.py:add_all", "--name", "wrong", "--target", "1.2")
            self.assertEqual(code, 0, out + err)
            ws_dir = os.path.join(repo, ".python-anything", "wrong")
            write(os.path.join(ws_dir, "port.py"), WRONG_ADD_ALL)
            code, out, err = run_cli("record", ws_dir, "--count", "10", "--seed", "3")
            self.assertEqual(code, 0, out + err)
            code, out, err = run_cli("diff", ws_dir, "--json")
            self.assertEqual(code, 1)
            d = json.loads(out)
            self.assertGreater(len(d["mismatches"]), 0)
            self.assertLess(d["matched"], d["total"])

            code, out, err = run_cli("fuzz", ws_dir, "--count", "10", "--seed", "77", "--save", "--json")
            self.assertEqual(code, 1)
            fz = json.loads(out)
            self.assertGreater(len(fz["mismatches"]), 0)
            self.assertEqual(fz["saved"], len(fz["mismatches"]))
            with open(os.path.join(ws_dir, "cases.jsonl"), encoding="utf-8") as fh:
                lines = [json.loads(line) for line in fh if line.strip()]
            self.assertEqual(len(lines), 10 + fz["saved"])

            code, out, err = run_cli("gate", ws_dir, "--fuzz", "6", "--seed", "4", "--min-time", "0.05", "--trials", "3", "--json")
            self.assertEqual(code, 1)
            g = json.loads(out)
            self.assertEqual(g["verdict"], "failed")
            checks = {c["name"]: c for c in g["checks"]}
            self.assertFalse(checks["behavior (recorded)"]["ok"])
            self.assertFalse(checks["behavior (fresh inputs)"]["ok"])
            self.assertIn("appended", checks["behavior (fresh inputs)"]["detail"])

    def test_gate_without_fuzz_has_four_checks(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = make_project(tmp)
            run_cli("port", repo, "--function", "calc.py:add_all", "--target", "1.2", "--no-run")
            ws_dir = os.path.join(repo, ".python-anything", "add_all")
            write(
                os.path.join(ws_dir, "port.py"),
                "def add_all(nums):\n    total = 0\n    for n in nums:\n        for _ in range(3):\n            total += n\n    return total // 3\n",
            )
            record.record(workspace.load_ws(ws_dir), count=8, seed=2)
            g = gate.run_gate(workspace.load_ws(ws_dir), fuzz_count=0, min_time=0.05, trials=3, target=1.0)
            self.assertEqual([c["name"] for c in g["checks"]], ["port loads", "independent port", "behavior (recorded)", "slowdown"])
            self.assertEqual(g["verdict"], "passed")

    def test_inputs_file_drives_record(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = make_project(tmp)
            run_cli("port", repo, "--function", "calc.py:add_all", "--no-run")
            ws_dir = os.path.join(repo, ".python-anything", "add_all")
            inputs_file = write(os.path.join(tmp, "inputs.jsonl"), '{"args": [[1, 2, 3]]}\n[[10, 20]]\n')
            code, out, err = run_cli("record", ws_dir, "--inputs", inputs_file, "--json")
            self.assertEqual(code, 0, out + err)
            self.assertEqual(json.loads(out)["total"], 2)
            with open(os.path.join(ws_dir, "cases.jsonl"), encoding="utf-8") as fh:
                rows = [json.loads(line) for line in fh]
            self.assertEqual(rows[0]["result"], 6)
            self.assertEqual(rows[1]["args"], [[10, 20]])
            self.assertEqual(rows[1]["result"], 30)

    def test_errors_are_reported_clearly(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = make_project(tmp)
            code, out, err = run_cli("record", repo)
            self.assertEqual(code, 2)
            self.assertIn("error:", err)
            self.assertIn("no port workspace", err)
            code, out, err = run_cli("port", repo, "--function", "calc.py:missing")
            self.assertEqual(code, 2)
            self.assertIn("error:", err)
            code, out, err = run_cli("worth-it", repo, "--", "python", "bench.py")
            self.assertEqual(code, 2)
            self.assertIn("bench.py", err)


class CommandAdapterCliTests(unittest.TestCase):
    def test_bridge_workspace_flows_through_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = make_project(tmp)
            command = '"%s" bridge.py add_all' % sys.executable
            code, out, err = run_cli(
                "init", repo, "--name", "bridge-add", "--callable", "add_all", "--command", command,
                "--params", "nums:list[int]", "--target", "1.2",
            )
            self.assertEqual(code, 0, out + err)
            ws_dir = os.path.join(repo, ".python-anything", "bridge-add")
            write(
                os.path.join(ws_dir, "port.py"),
                "def add_all(values):\n    total = 0\n    for _ in range(12):\n        for v in values:\n            total = total + v\n    return total // 12\n",
            )
            code, out, err = run_cli("record", ws_dir, "--count", "12", "--seed", "1", "--json")
            self.assertEqual(code, 0, out + err)
            self.assertEqual(json.loads(out)["total"], 12)
            code, out, err = run_cli("gate", ws_dir, "--fuzz", "6", "--seed", "2", "--min-time", "0.05", "--trials", "3", "--json")
            self.assertEqual(code, 0, out + err)
            g = json.loads(out)
            self.assertEqual(g["verdict"], "passed")
            self.assertEqual(g["bench"]["original_timing"], "reported")
            self.assertGreater(g["slowdown"], 1.2)

    def test_bridge_errors_match_by_type(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = make_project(tmp)
            command = '"%s" bridge.py join_words' % sys.executable
            code, out, err = run_cli("init", repo, "--name", "bridge-join", "--callable", "join_words", "--command", command, "--params", "words:list[int],sep:str")
            self.assertEqual(code, 0, out + err)
            ws_dir = os.path.join(repo, ".python-anything", "bridge-join")
            # list[int] words make sep.join raise TypeError on both sides
            write(os.path.join(ws_dir, "port.py"), "def join_words(words, sep=' '):\n    out = ''\n    for w in words:\n        out = out + w + sep\n    return out\n")
            code, out, err = run_cli("record", ws_dir, "--count", "10", "--seed", "1", "--json")
            self.assertEqual(code, 0, out + err)
            rec = json.loads(out)
            self.assertGreater(rec["raised"], 0)  # sep.join(list[int]) raises TypeError in the bridge
            # both sides raise TypeError (different messages), which matches under the default error mode
            code, out, err = run_cli("diff", ws_dir)
            self.assertEqual(code, 0, out + err)
            self.assertIn("10/10 cases match", out)
            # asking for exact messages exposes the difference
            code, out, err = run_cli("diff", ws_dir, "--error-match", "exact")
            self.assertEqual(code, 1, out + err)
