import os
import tempfile
import unittest

from python_anything import analyzer, scanner
from tests.helpers import write

PY_SOURCE = '''"""Scan target."""
import threading


def fib(n):
    if n <= 1:
        return n
    return fib(n - 1) + fib(n - 2)


def bubble(items):
    result = list(items)
    for i in range(len(result)):
        for j in range(len(result) - 1 - i):
            if result[j] > result[j + 1]:
                result[j], result[j + 1] = result[j + 1], result[j]
    return result


class Text:
    def words(self, text):
        return [w for w in text.split() if w]


def tiny(x):
    return x + 1


def uses_thread(lock):
    with lock:
        return 1
'''

JS_SOURCE = '''"use strict";
const lib = require("fs");
function sumSquares(values) {
  let total = 0;
  for (let i = 0; i < values.length; i++) {
    if (values[i] > 0) {
      total += values[i] * values[i];
    }
  }
  return total;
}
module.exports = { sumSquares };
'''


class PythonScanTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = os.path.join(self.tmp.name, "repo")
        write(os.path.join(self.repo, "algo.py"), PY_SOURCE)

    def tearDown(self):
        self.tmp.cleanup()

    def test_units_and_metrics(self):
        scan = scanner.scan_repo(self.repo)
        units = {u.name: u for u in scan.units}
        self.assertIn("fib", units)
        self.assertTrue(units["fib"].recursion)
        self.assertIn("recursive", units["fib"].flags)
        self.assertEqual(units["fib"].lineno, 5)

        bubble = units["bubble"]
        self.assertEqual(bubble.loops, 2)
        self.assertEqual(bubble.loop_depth, 2)
        self.assertGreaterEqual(bubble.branches, 1)
        self.assertGreater(bubble.spi, units["fib"].spi)
        self.assertEqual(bubble.confidence, "ast")

        words = [u for u in scan.units if u.name == "words"]
        self.assertEqual(len(words), 1)
        self.assertEqual(words[0].qual, "Text.words")
        self.assertGreaterEqual(words[0].loops, 1)  # list comprehension counts

        self.assertIn("tiny", units["tiny"].flags)
        self.assertIn("no-loops", units["tiny"].flags)
        self.assertEqual(scan.units[0].name, "bubble")
        self.assertEqual(scan.total_files, 1)
        self.assertEqual(scan.languages["Python"]["files"], 1)
        self.assertEqual(scan.languages["Python"]["loc"], len(PY_SOURCE.rstrip("\n").split("\n")))

    def test_risks_flag_threads_and_loops(self):
        scan = scanner.scan_repo(self.repo)
        risks = analyzer.collect_risks(scan)
        self.assertTrue(any("threads" in r for r in risks))
        self.assertTrue(any("no loops" in r for r in risks))

    def test_render_analysis_contains_table_and_next_steps(self):
        scan = scanner.scan_repo(self.repo)
        text = analyzer.render_analysis(scan, top=3)
        self.assertIn("Migration plan", text)
        self.assertIn("algo.py:bubble", text)
        self.assertIn("... ", text)  # truncated list note
        self.assertIn("python-anything port", text)
        self.assertIn("Risks and notes", text)

    def test_ignored_directories(self):
        write(os.path.join(self.repo, "node_modules", "pkg", "index.js"), JS_SOURCE)
        write(os.path.join(self.repo, ".venv", "lib", "x.py"), "def nope():\n    pass\n")
        scan = scanner.scan_repo(self.repo)
        self.assertEqual(scan.total_files, 1)
        self.assertNotIn("node_modules", " ".join(scan.files_scanned))

    def test_syntax_error_is_noted(self):
        write(os.path.join(self.repo, "broken.py"), "def broken(:\n    pass\n")
        scan = scanner.scan_repo(self.repo)
        self.assertTrue(any("broken.py" in note for note in scan.notes))

    def test_scan_missing_dir_raises(self):
        with self.assertRaises(FileNotFoundError):
            scanner.scan_repo(os.path.join(self.repo, "nope"))


class RegexScanTests(unittest.TestCase):
    def test_javascript_units(self):
        with tempfile.TemporaryDirectory() as tmp:
            write(os.path.join(tmp, "lib.js"), JS_SOURCE)
            scan = scanner.scan_repo(tmp)
            js_units = [u for u in scan.units if u.lang == "JavaScript"]
            self.assertEqual(len(js_units), 1)
            unit = js_units[0]
            self.assertEqual(unit.name, "sumSquares")
            self.assertEqual(unit.confidence, "regex")
            self.assertEqual(unit.loops, 1)
            self.assertEqual(unit.loop_depth, 1)
            self.assertGreaterEqual(unit.branches, 1)
            self.assertGreater(unit.spi, 0)
            self.assertIn("extracted with patterns", " ".join(analyzer.collect_risks(scan)))

    def test_control_flow_is_not_a_function(self):
        source = "function real() {\n  if (x) {\n    while (y) { z(); }\n  }\n}\n"
        with tempfile.TemporaryDirectory() as tmp:
            write(os.path.join(tmp, "a.js"), source)
            scan = scanner.scan_repo(tmp)
            names = [u.name for u in scan.units]
            self.assertEqual(names, ["real"])

    def test_languages_table(self):
        from python_anything import languages

        self.assertEqual(languages.language_for_path("a/b.tsx"), "TypeScript")
        self.assertEqual(languages.language_for_path("main.rs"), "Rust")
        self.assertIsNone(languages.language_for_path("README.md"))


class SpiTests(unittest.TestCase):
    def test_compute_spi_monotonic(self):
        low = scanner.compute_spi(0, 0, 0, 0, False, 2, 1)
        high = scanner.compute_spi(3, 3, 5, 10, True, 40, 20)
        self.assertGreater(high, low)
        self.assertEqual(low, 1.0)
