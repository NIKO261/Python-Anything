import json
import os
import shutil
import sys
import tempfile
import unittest

from python_anything import go, profiling, worthit
from tests.helpers import REPO_ROOT, read, run_cli, write

HOT = '''"""Hot module for profiling tests."""
import math


def hot_sum(values):
    total = 0.0
    for v in values:
        total += math.sqrt(v) + v * v
    return total


def cold_helper(x):
    return x + 1
'''

BENCH = '''import hot


def main():
    total = 0.0
    for _ in range(2000):
        total += hot.hot_sum(list(range(1, 60)))
    print("checksum", round(total, 3))


if __name__ == "__main__":
    main()
'''

AGENT = '''import os
import sys

with open("agent_ran.txt", "w", encoding="utf-8") as fh:
    fh.write(os.environ.get("PYTHON_ANYTHING_TASK", "") + "|" + " ".join(sys.argv[1:]))
'''


class WorkloadTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = os.path.join(self.tmp.name, "hotproj")
        write(os.path.join(self.repo, "hot.py"), HOT)
        write(os.path.join(self.repo, "bench.py"), BENCH)
        write(os.path.join(self.repo, "agent.py"), AGENT)

    def tearDown(self):
        self.tmp.cleanup()

    def test_detect_workload_kind(self):
        self.assertEqual(profiling.detect_workload_kind([sys.executable, "bench.py"]), "python")
        self.assertEqual(profiling.detect_workload_kind(["python3.12", "x.py"]), "python")
        self.assertEqual(profiling.detect_workload_kind(["node", "bench.js"]), "node")
        self.assertIsNone(profiling.detect_workload_kind(["make", "test"]))
        self.assertIsNone(profiling.detect_workload_kind([]))

    def test_analyze_workload_python(self):
        result = worthit.analyze_workload(self.repo, [sys.executable, "bench.py"], target=1.5)
        self.assertEqual(result["profiler"], "Python cProfile")
        self.assertEqual(result["workload_entry_file"], "bench.py")
        best = result["best"]
        self.assertIsNotNone(best)
        self.assertEqual(best["name"], "hot_sum")
        self.assertEqual(best["file"], "hot.py")
        self.assertFalse(best["workload_entry"])
        self.assertGreater(best["share"], 0.5)
        self.assertEqual(result["candidates"][0]["name"], "hot_sum")
        self.assertTrue(all(c["name"] != "main" for c in result["candidates"]))
        p = best["share"]
        for row in result["table"]:
            self.assertAlmostEqual(row["whole_run"], 1 + p * (row["s"] - 1), places=9)
        self.assertAlmostEqual(result["min_port_slowdown"], 1 + (1.5 - 1) / p, places=9)
        self.assertIn(result["verdict"], ("worth a closer look", "possible, but the port has to be much slower", "keep the original"))
        text = worthit.render_worthit(result)
        self.assertIn("Best candidate: hot_sum (hot.py:", text)
        self.assertIn("whole-run slowdown = 1 + p * (s - 1)", text)
        self.assertIn("python-anything port . --function \"hot.py:hot_sum\"", text)
        json.dumps(result)  # must be JSON serialisable

    def test_math_helpers(self):
        self.assertAlmostEqual(worthit.whole_run_slowdown(0.5, 3), 2.0)
        self.assertAlmostEqual(worthit.whole_run_slowdown(0.0, 100), 1.0)
        self.assertAlmostEqual(worthit.min_port_slowdown(0.5, 1.5), 2.0)
        self.assertEqual(worthit.min_port_slowdown(0.0, 1.5), float("inf"))

    def test_worthit_cli_json_and_text(self):
        code, out, err = run_cli("worth-it", self.repo, "--target", "1.5", "--json", "--", sys.executable, "bench.py")
        self.assertEqual(code, 0, err)
        data = json.loads(out)
        self.assertEqual(data["profiler"], "Python cProfile")
        self.assertEqual(data["best"]["name"], "hot_sum")
        self.assertEqual(data["workload"][1], "bench.py")
        code, out, err = run_cli("worth-it", self.repo, "--", sys.executable, "bench.py")
        self.assertEqual(code, 0, err)
        self.assertIn("Best candidate: hot_sum", out)
        self.assertIn("Verdict:", out)

    def test_worthit_options_with_dash_c_and_no_profile(self):
        result = worthit.analyze_workload(self.repo, [sys.executable, "-c", "print(1)"])
        self.assertIsNone(result["profiler"])
        self.assertIn("-c", result["profile_note"])
        self.assertEqual(result["verdict"], "inconclusive")
        text = worthit.render_worthit(result)
        self.assertIn("inconclusive", text)

        code, out, err = run_cli("worth-it", self.repo, "--no-profile", "--json", "--", sys.executable, "bench.py")
        self.assertEqual(code, 0, err)
        data = json.loads(out)
        self.assertIsNone(data["profiler"])
        self.assertEqual(data["profile_note"], "profiling disabled")

    def test_worthit_failing_workload(self):
        with self.assertRaises(profiling.WorkloadError) as ctx:
            worthit.analyze_workload(self.repo, [sys.executable, "-c", "import sys; sys.exit(3)"])
        self.assertIn("exited with code 3", str(ctx.exception))
        code, out, err = run_cli("worth-it", self.repo, "--", sys.executable, "-c", "import sys; sys.exit(3)")
        self.assertEqual(code, 2)
        self.assertIn("error:", err)
        self.assertIn("exited with code 3", err)

    def test_worthit_requires_workload(self):
        code, out, err = run_cli("worth-it", self.repo)
        self.assertEqual(code, 2)
        self.assertIn("no workload command given", err)

    def test_go_writes_task_and_detects_candidate(self):
        result = go.run_go(self.repo, [sys.executable, "bench.py"], slowness_target=2.0)
        self.assertTrue(os.path.isfile(result["task_path"]))
        text = read(result["task_path"])
        for needle in [
            "Port task",
            "hot_sum",
            "hot.py",
            "Command adapter protocol",
            "call_ns",
            "Gate PASSED",
            "2.00x",
            'python-anything port . --function "hot.py:hot_sum" --target 2.00',
            "| hot_sum | hot.py:",
            "PYTHON_ANYTHING_TASK",
        ]:
            self.assertIn(needle, text)
        self.assertIn("Port task ready:", go.render_go(result))

    def test_go_agent_command_runs_with_env(self):
        code, out, err = run_cli(
            "go", self.repo, "--agent-cmd", '"%s" agent.py --flag' % sys.executable, "--", sys.executable, "bench.py"
        )
        self.assertEqual(code, 0, out + err)
        self.assertIn("Port task ready:", out)
        marker = read(os.path.join(self.repo, "agent_ran.txt"))
        task_path, args = marker.split("|", 1)
        self.assertTrue(task_path.endswith(os.path.join(".python-anything", "TASK.md")))
        self.assertTrue(os.path.isfile(task_path))
        self.assertEqual(args, "--flag")


@unittest.skipUnless(shutil.which("node") or shutil.which("nodejs"), "Node.js is not installed")
class NodeProfileTests(unittest.TestCase):
    def test_worth_it_on_node_example(self):
        repo = os.path.join(REPO_ROOT, "examples", "js-textkit")
        result = worthit.analyze_workload(repo, ["node", "bench.js"], target=1.3)
        self.assertIn("Node.js", result["profiler"] or "")
        best = result["best"]
        self.assertIsNotNone(best)
        self.assertEqual(best["name"], "countVowels")
        self.assertEqual(best["file"], "src/textkit.js")
        self.assertEqual(result["workload_entry_file"], "bench.js")
        self.assertTrue(any("node" in n.lower() or "internal" in n for n in [e["file"] for e in result["other_top"]]))
