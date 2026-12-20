import json
import os
import sys
import tempfile
import unittest

from tests.helpers import read, run_cli, write

PROJECT = '''"""Basic CLI target."""


def loop_sum(values):
    total = 0
    for value in values:
        if value > 0:
            total += value
    return total


def wrap(text):
    return "[" + text + "]"
'''


class CliBasicsTests(unittest.TestCase):
    def test_version(self):
        code, out, err = run_cli("--version")
        self.assertEqual(code, 0)
        self.assertIn("python-anything 0.1.0", out)

    def test_no_arguments_prints_help(self):
        code, out, err = run_cli()
        self.assertEqual(code, 0)
        self.assertIn("Port any project to Python", out)
        self.assertIn("port", out)

    def test_unknown_command_exits_2(self):
        code, out, err = run_cli("frobnicate")
        self.assertEqual(code, 2)
        self.assertIn("invalid choice", err)

    def test_doctor_json_and_text(self):
        code, out, err = run_cli("doctor", "--json")
        self.assertEqual(code, 0, err)
        data = json.loads(out)
        self.assertTrue(data["ok"])
        names = [c["name"] for c in data["checks"]]
        self.assertIn("Python", names)
        self.assertIn("Profiler", names)
        self.assertIn("Terminal", names)
        profiler = [c for c in data["checks"] if c["name"] == "Profiler"][0]
        self.assertTrue(profiler["ok"])
        code, out, err = run_cli("doctor", "--no-color")
        self.assertEqual(code, 0, err)
        self.assertIn("doctor", out)
        self.assertNotIn("\x1b[", out)

    def test_analyze_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            write(os.path.join(tmp, "mod.py"), PROJECT)
            code, out, err = run_cli("analyze", tmp, "--json", "--top", "1")
            self.assertEqual(code, 0, err)
            data = json.loads(out)
            self.assertEqual(data["total_files"], 1)
            self.assertEqual(data["total_units"], 2)
            self.assertEqual(len(data["units"]), 1)
            self.assertEqual(data["units"][0]["name"], "loop_sum")
            self.assertEqual(data["units"][0]["confidence"], "ast")
            self.assertTrue(data["risks"])
            code, out, err = run_cli("analyze", tmp, "--no-color")
            self.assertEqual(code, 0, err)
            self.assertIn("Migration plan", out)
            self.assertIn("mod.py:loop_sum", out)
            self.assertNotIn("\x1b[", out)

    def test_analyze_missing_repo(self):
        code, out, err = run_cli("analyze", "Z:/definitely/not/here")
        self.assertEqual(code, 2)
        self.assertIn("error:", err)

    def test_port_bad_function_spec(self):
        with tempfile.TemporaryDirectory() as tmp:
            write(os.path.join(tmp, "mod.py"), PROJECT)
            code, out, err = run_cli("port", tmp, "--function", "mod.py")
            self.assertEqual(code, 2)
            self.assertIn('path/to/file.py:function_name', err)
            code, out, err = run_cli("port", tmp, "--function", "mod.py:not_there")
            self.assertEqual(code, 2)
            self.assertIn("error:", err)

    def test_init_validation(self):
        with tempfile.TemporaryDirectory() as tmp:
            write(os.path.join(tmp, "mod.py"), PROJECT)
            code, out, err = run_cli("init", tmp)
            self.assertEqual(code, 2)
            self.assertIn("exactly one of --function, --module or --command", err)
            code, out, err = run_cli("init", tmp, "--function", "mod.py:wrap", "--params", "1bad:int", "--command", "x")
            self.assertEqual(code, 2)
            code, out, err = run_cli("init", tmp, "--function", "mod.py:wrap")
            self.assertEqual(code, 0, err)
            self.assertTrue(os.path.isfile(os.path.join(tmp, ".python-anything", "wrap", "port.py")))
            code, out, err = run_cli("init", tmp, "--function", "mod.py:wrap")
            self.assertEqual(code, 2)
            self.assertIn("already exists", err)
            code, out, err = run_cli("init", tmp, "--module", "mod:loop_sum")
            self.assertEqual(code, 0, err)
            stub = read(os.path.join(tmp, ".python-anything", "loop_sum", "port.py"))
            self.assertIn("def loop_sum(*args, **kwargs):", stub)
            self.assertIn("NotImplementedError", stub)
