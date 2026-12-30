import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from python_anything import adapter, diffcmd, fuzz, gate, record, report, workspace
from python_anything.gate_state import saved_gate
from tests.helpers import run_cli


class GateStateTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = Path(tmp.name)
        self.source = self.repo / "source.py"
        self.source.write_text("def fn(x: int): return 1\n")
        self.ws = workspace.create_workspace(self.repo, "fn", {"file": "source.py", "callable": "fn"}, "fn")
        self.port = Path(workspace.port_source_path(self.ws))
        self.cases = Path(workspace.cases_path(self.ws))
        self.result = Path(workspace.gate_path(self.ws))
        self.edit(1)
        record.record(self.ws, count=6, seed=42)

    def edit(self, value):
        self.port.write_text(f"def fn(x):\n    sum(range(5000))\n    return {value}\n")
        os.utime(self.port, (1700000000, 1700000000))

    def check(self):
        return gate.run_gate(self.ws, fuzz_count=3, seed=42, trials=2, min_time=0.005)

    def test_same_second_edit_with_cached_bytecode(self):
        import py_compile

        py_compile.compile(str(self.port), doraise=True, invalidation_mode=py_compile.PycInvalidationMode.TIMESTAMP)
        self.assertEqual(self.check()["verdict"], "passed")
        self.edit(2)
        self.assertEqual(diffcmd.run_diff(self.ws)["matched"], 0)
        self.assertEqual(saved_gate(self.ws)[0], "stale")
        code, out, err = run_cli("list", self.repo, "--json")
        self.assertEqual(code, 0, err)
        row = json.loads(out)["workspaces"][0]
        self.assertEqual(row["gate"], "stale")
        self.assertEqual(row["last_verdict"], "passed")
        self.assertEqual(row["changed_files"], ["port source"])
        self.assertIsNone(row["slowdown"])
        code, out, err = run_cli("report", self.repo)
        self.assertEqual(code, 0, err)
        self.assertIn("STALE", out)
        md = Path(workspace.report_path(self.ws)).read_text(encoding="utf-8")
        self.assertNotIn("GATE PASSED", md)
        self.assertNotIn("## Benchmark", md)
        self.assertIn("port source", md)
        self.assertEqual(self.check()["verdict"], "failed")
        self.assertEqual(saved_gate(self.ws)[0], "failed")  # saved failures belong to this gate
        self.edit(1)
        self.assertEqual(self.check()["verdict"], "passed")

    def test_content_restoration_and_missing_files(self):
        self.check()
        for path, label in [(self.port, "port source"), (self.source, "original source"),
                            (self.cases, "cases.jsonl"), (Path(self.ws["_file"]), "port.json")]:
            with self.subTest(label=label):
                data = path.read_bytes()
                path.write_bytes(data + b"\n")
                self.assertEqual(saved_gate(self.ws)[2], [label])
                path.unlink()
                self.assertEqual(saved_gate(self.ws)[0], "stale")
                path.write_bytes(data)
                self.assertEqual(saved_gate(self.ws)[0], "passed")

    def test_read_only_inspection_does_not_execute_code(self):
        self.check()
        self.port.write_text("raise SystemExit(9)\n")
        for cmd in ("list", "report"):
            code, out, err = run_cli(cmd, self.repo)
            self.assertEqual(code, 0, err)
            self.assertIn("stale", out.lower())

    def test_list_uses_effective_gate_target(self):
        gate.run_gate(self.ws, target=2.75, fuzz_count=0, trials=1, min_time=0.005)
        code, out, err = run_cli("list", self.repo, "--json")
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["workspaces"][0]["target_slowdown"], 2.75)

    def test_config_change_does_not_replay_old_target(self):
        self.check()
        self.ws["target_slowdown"] = 3.0
        workspace.save_ws(self.ws)
        md = report.build_report_md(self.ws)
        self.assertIn("| target slowdown | 3.00x |", md)
        self.assertNotIn("--target-slowdown", md)

    def test_edit_during_check_prevents_pass(self):
        original = gate.run_bench

        def edit_then_return(*args, **kwargs):
            result = original(*args, **kwargs)
            self.edit(2)
            return result

        with patch.object(gate, "run_bench", edit_then_return):
            result = self.check()
        self.assertEqual(result["verdict"], "failed")
        self.assertIn("changed during gate", result["checks"][-1]["detail"])

    def test_missing_legacy_and_corrupt_gate(self):
        self.assertEqual(saved_gate(self.ws)[0], "not gated")
        self.result.write_text('{"verdict":"passed"}')
        self.assertEqual(saved_gate(self.ws)[0], "unverified")
        self.assertIn("UNVERIFIED", report.build_report_md(self.ws))
        for data in ("[", "[]", "null", "{}", '{"verdict":"passed","files":42}'):
            self.result.write_text(data)
            self.assertEqual(saved_gate(self.ws)[0], "unreadable gate.json")
            self.assertIn("UNREADABLE", report.build_report_md(self.ws))

    def test_bad_recording_is_never_treated_as_expected_none(self):
        self.port.write_text("def fn(*args): return None\n")
        for row in [{}, [], {"args": [], "ok": True}, {"args": [], "ok": False},
                    {"args": [], "ok": 1, "result": None}, {"args": [], "kwargs": [], "ok": True, "result": None}]:
            data = json.dumps(row) + "\n"
            self.cases.write_text(data)
            with self.assertRaisesRegex(ValueError, "case 1"):
                diffcmd.run_diff(self.ws)
            with self.assertRaisesRegex(ValueError, "case 1"):
                fuzz.run_fuzz(self.ws, save_failures=True)
            self.assertEqual(self.cases.read_text(), data)
            self.assertIn("Invalid recording", report.build_report_md(self.ws))
        self.assertEqual(self.check()["verdict"], "failed")

    def test_source_loader_respects_encoding_and_future_flags(self):
        self.port.write_bytes(b"# coding: latin-1\ndef fn(x: int): return 'caf\\xe9'\n")
        fn, _, _ = adapter.load_callable_from_file(self.port, "fn")
        self.assertEqual(fn(1), "café")
        self.assertIs(fn.__annotations__["x"], int)
