import os
import tempfile
import time
import unittest

from python_anything import adapter, diffcmd, porter, record, workspace
from python_anything.values import encode_value
from tests.helpers import read, write

ORIGINAL = '''import re
from math import sqrt

VOWELS = "aeiouAEIOU"
FACTOR = 3
WORD_RE = re.compile(r"[A-Za-z']+")


def helper_scale(value):
    return value * FACTOR


def sum_squares(nums):
    return sum(n * n for n in nums if n > 0)


def classify(values, limit=5):
    if len(values) == 0:
        return "empty"
    biggest = max(values)
    smallest = min(values, default=0)
    ordered = sorted(values, reverse=True)
    labels = [str(v) for v in ordered[:limit]]
    return "|".join(labels) + ":" + str(biggest) + ":" + str(smallest)


def normalize(words):
    kept = [w.strip().lower() for w in words if w and len(w.strip()) > 1]
    return ", ".join(kept)


def stats(nums):
    if not nums:
        raise ValueError("no numbers")
    total = 0
    for n in nums:
        total += max(0, n)
    good = all(n > -100 for n in nums)
    any_huge = any(n > 1000 for n in nums)
    return total, good, any_huge


def word_counts(text):
    freq = {}
    for w in WORD_RE.findall(text.lower()):
        freq[w] = freq.get(w, 0) + 1
    return sorted(freq.items(), key=lambda kv: (-kv[1], kv[0]))


def scaled(nums):
    return sum(helper_scale(n) for n in nums)


def with_math(nums):
    return sum(sqrt(n) for n in nums)


def append_note(items):
    items.append("note")
    return len(items)


def shadow_builtin(list, sum):
    return list, sum


def first_item(items):
    if len(items) == 0:
        raise ValueError("empty")
    return items[0]


def deco(fn):
    return fn


@deco
def decorated_fn(x):
    return x


async def async_fn(x):
    return x


def uses_missing(x):
    return x + MISSING_CONSTANT


def crunch(nums):
    return sum(n * n for n in nums) + len(nums)
'''


def call(fn, args, kwargs=None):
    try:
        return {"ok": True, "result": encode_value(fn(*args, **(kwargs or {}))), "error": None}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "result": None, "error": {"type": type(exc).__name__, "message": str(exc)}}


class PorterEquivalenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.repo = cls.tmp.name
        cls.orig_path = write(os.path.join(cls.repo, "original_mod.py"), ORIGINAL)
        cls.cache = {}

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def _load_port(self, func_name, boundary=True, paranoid=False):
        key = (func_name, boundary, paranoid)
        if key in self.cache:
            return self.cache[key]
        source, stats = porter.generate_slow_port(ORIGINAL, "original_mod.py", func_name, boundary=boundary, paranoid=paranoid)
        path = write(os.path.join(self.repo, "port_%s_%s_%s.py" % (func_name, boundary, paranoid)), source)
        fn, _module, _src = adapter.load_callable_from_file(path, func_name)
        self.cache[key] = (fn, source, stats)
        return self.cache[key]

    def _assert_same(self, func_name, cases, boundary=True):
        orig, _mod, _src = adapter.load_callable_from_file(self.orig_path, func_name)
        port_fn, _source, _stats = self._load_port(func_name, boundary=boundary)
        for args, kwargs in cases:
            a = call(orig, list(args), dict(kwargs))
            b = call(port_fn, list(args), dict(kwargs))
            self.assertEqual(a["ok"], b["ok"], "ok flag differs for %s %r: %r vs %r" % (func_name, args, a, b))
            if a["ok"]:
                self.assertEqual(a["result"], b["result"], "result differs for %s %r" % (func_name, args))
            else:
                self.assertEqual(a["error"]["type"], b["error"]["type"], "error type differs for %s %r" % (func_name, args))

    def test_sum_squares_and_comprehensions(self):
        self._assert_same("sum_squares", [([], {}), ([1, 2, 3], {}), ([-1, 4, 5], {}), ([0], {}), ([2] * 10, {})])

    def test_builtins_len_min_max_sorted_join_and_bool_wrappers(self):
        cases = [
            (([],), {}),
            (([3, 1, 2],), {}),
            (([5],), {}),
            (([10, 9, 8, 7, 6, 5, 4],), {"limit": 3}),
            (([-1, -5],), {}),
            (([2, 2, 2],), {"limit": 1}),
            (([3, 3, 1, 3],), {}),
        ]
        self._assert_same("classify", cases)

    def test_join_on_literal(self):
        self._assert_same(
            "normalize",
            [([], {}), ([" Hello ", "WORLD", "a", "", "  two words  "], {}), (["Ab"], {})],
        )

    def test_any_all_max_and_raising(self):
        self._assert_same("stats", [([], {}), ([1, 2, 3], {}), ([-50, 2000], {}), ([-200], {}), ([1000, -100], {})])

    def test_regex_dependency_closure_and_sorted_key(self):
        orig_fn, _m, _s = adapter.load_callable_from_file(self.orig_path, "word_counts")
        port_fn, source, stats = self._load_port("word_counts")
        self.assertIn("import re", source)
        self.assertIn("WORD_RE", source)
        self.assertGreaterEqual(stats["dependencies_copied"], 2)
        for args in ([""], ["The cat and the hat."], ["a b a"], ["Don't stop, don't."]):
            a = call(orig_fn, args)
            b = call(port_fn, args)
            self.assertEqual(a["result"], b["result"])

    def test_helper_function_dependency(self):
        port_fn, source, stats = self._load_port("scaled")
        self.assertIn("def helper_scale", source)
        self.assertIn("FACTOR = 3", source)
        orig_fn, _m, _s = adapter.load_callable_from_file(self.orig_path, "scaled")
        self.assertEqual(call(orig_fn, [[1, 2, 3]])["result"], call(port_fn, [[1, 2, 3]])["result"])

    def test_imported_module_dependency(self):
        port_fn, source, stats = self._load_port("with_math")
        self.assertIn("from math import sqrt", source)
        orig_fn, _m, _s = adapter.load_callable_from_file(self.orig_path, "with_math")
        self.assertEqual(call(orig_fn, [[1, 4, 9]])["result"], call(port_fn, [[1, 4, 9]])["result"])

    def test_shadowed_builtin_is_left_alone(self):
        port_fn, source, _stats = self._load_port("shadow_builtin")
        impl = source.split("# ---- the ported implementation ----")[1].split("# ---- the public entry point ----")[0]
        self.assertNotIn("_pa_list(", impl)
        self.assertNotIn("_pa_sum(", impl)
        self.assertIn("def _pa_impl_shadow_builtin(list, sum)", impl)
        orig_fn, _m, _s = adapter.load_callable_from_file(self.orig_path, "shadow_builtin")
        self.assertEqual(call(orig_fn, [[1, 2], "x"])["result"], call(port_fn, [[1, 2], "x"])["result"])

    def test_exception_paths_match(self):
        self._assert_same("first_item", [([], {}), ([5], {}), (["a", "b"], {})])

    def test_tuple_results_keep_their_type(self):
        orig_fn, _m, _s = adapter.load_callable_from_file(self.orig_path, "stats")
        port_fn, _src, _stats = self._load_port("stats")
        a = call(orig_fn, [[1, 2]])
        b = call(port_fn, [[1, 2]])
        self.assertIn("$tuple", a["result"])
        self.assertEqual(a["result"], b["result"])

    def test_paranoid_mode_still_matches(self):
        self._assert_same("classify", [(([],), {}), (([3, 1, 2],), {"limit": 2})], boundary=True)
        orig_fn, _m, _s = adapter.load_callable_from_file(self.orig_path, "classify")
        port_fn, source, stats = self._load_port("classify", paranoid=True)
        self.assertTrue(stats["paranoid"])
        self.assertIn("_pa_check", source)
        a = call(orig_fn, [[3, 1, 2]])
        b = call(port_fn, [[3, 1, 2]])
        self.assertEqual(a["result"], b["result"])


class PorterTransformTests(unittest.TestCase):
    def test_rewrite_counts_and_markers(self):
        source, stats = porter.generate_slow_port(ORIGINAL, "original_mod.py", "classify")
        self.assertGreater(stats["builtin_calls"], 0)
        self.assertGreater(stats["iter_wraps"], 0)
        self.assertGreater(stats["bool_wraps"], 0)
        self.assertGreater(stats["join_rewrites"], 0)
        self.assertIn("def _pa_impl_classify", source)
        self.assertIn("_pa_bool(", source)
        self.assertIn("_pa_iter(", source)
        self.assertIn("_pa_join(", source)
        self.assertIn("def _pa_sorted", source)
        self.assertIn("def _pa_max", source)
        self.assertIn("def classify(*args, **kwargs):", source)
        self.assertIn("_pa_copy.deepcopy(args)", source)

    def test_no_boundary_option(self):
        source, stats = porter.generate_slow_port(ORIGINAL, "original_mod.py", "classify", boundary=False)
        self.assertFalse(stats["boundary"])
        self.assertNotIn("_pa_copy.deepcopy(args)", source)
        self.assertIn("_pa_args = args", source)

    def test_parse_function_spec(self):
        self.assertEqual(porter.parse_function_spec("pkg/text.py:count"), ("pkg/text.py", "count"))
        self.assertEqual(porter.parse_function_spec("D:/x/y.py:fn"), ("D:/x/y.py", "fn"))
        for bad in ("", "nofile", ":fn", "file.py:", "file.py:not valid"):
            with self.assertRaises(porter.PorterError):
                porter.parse_function_spec(bad)

    def test_refuses_decorated_async_and_missing(self):
        with self.assertRaises(porter.PorterError) as ctx:
            porter.generate_slow_port(ORIGINAL, "original_mod.py", "decorated_fn")
        self.assertIn("decorated", str(ctx.exception))
        with self.assertRaises(porter.PorterError) as ctx:
            porter.generate_slow_port(ORIGINAL, "original_mod.py", "async_fn")
        self.assertIn("async", str(ctx.exception))
        with self.assertRaises(porter.PorterError):
            porter.generate_slow_port(ORIGINAL, "original_mod.py", "no_such_function")

    def test_refuses_unresolved_global(self):
        with self.assertRaises(porter.PorterError) as ctx:
            porter.generate_slow_port(ORIGINAL, "original_mod.py", "uses_missing")
        self.assertIn("MISSING_CONSTANT", str(ctx.exception))

    def test_syntax_error_raises_porter_error(self):
        with self.assertRaises(porter.PorterError):
            porter.generate_slow_port("def broken(:\n", "broken.py", "broken")


class BoundaryMutationTests(unittest.TestCase):
    def test_boundary_copy_breaks_in_place_mutation_and_no_boundary_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = os.path.join(tmp, "repo")
            write(os.path.join(repo, "notes.py"), "def append_note(items):\n    items.append('note')\n    return len(items)\n")
            ws, stats, _src = porter.port_function(repo, "notes.py:append_note", target=1.0)
            record.record(ws, count=8, seed=3)
            d = diffcmd.run_diff(ws)
            self.assertGreater(len(d["mismatches"]), 0)
            joined = " ".join(d["mismatches"][0]["lines"])
            self.assertIn("arguments", joined)

            # regenerate without the boundary copy: the port mutates its inputs like the original
            source, _stats = porter.generate_slow_port(read(os.path.join(repo, "notes.py")), "notes.py", "append_note", boundary=False)
            write(os.path.join(ws["_dir"], "port.py"), source)
            d2 = diffcmd.run_diff(ws)
            self.assertEqual(d2["mismatches"], [])
            self.assertEqual(d2["matched"], d2["total"])


class PortTimingTests(unittest.TestCase):
    def test_auto_port_is_materially_slower(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = os.path.join(tmp, "repo")
            orig_path = write(os.path.join(repo, "crunch.py"), "def crunch(nums):\n    return sum(n * n for n in nums) + len(nums)\n")
            ws, _stats, _src = porter.port_function(repo, "crunch.py:crunch", target=1.5)
            orig, _m, _s = adapter.load_callable_from_file(orig_path, "crunch")
            port_fn, _m2, _s2 = adapter.load_callable_from_file(os.path.join(ws["_dir"], "port.py"), "crunch")
            data = list(range(300))

            def measure(fn, rounds=40):
                fn(data)  # warmup
                t0 = time.perf_counter()
                for _ in range(rounds):
                    fn(data)
                return time.perf_counter() - t0

            t_orig = measure(orig)
            t_port = measure(port_fn)
            self.assertGreater(t_port, t_orig * 3.0, "expected the auto-port to be much slower: %r vs %r" % (t_port, t_orig))

    def test_port_function_workspace_rules(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = os.path.join(tmp, "repo")
            write(os.path.join(repo, "calc.py"), "def add(a, b):\n    return a + b\n")
            ws, stats, source = porter.port_function(repo, "calc.py:add", name="adder", target=2.0)
            self.assertEqual(ws["name"], "adder")
            self.assertEqual(ws["target_slowdown"], 2.0)
            self.assertEqual(ws["generator"], "python-anything port")
            self.assertTrue(os.path.isfile(os.path.join(ws["_dir"], "port.py")))
            self.assertIn("def add(", source)
            with self.assertRaises(porter.PorterError):
                porter.port_function(repo, "calc.py:add", name="adder")
            ws2, _stats, _src = porter.port_function(repo, "calc.py:add", name="adder", force=True)
            self.assertEqual(ws2["name"], "adder")
            with self.assertRaises(porter.PorterError):
                porter.port_function(repo, "calc.py:missing_fn")
            with self.assertRaises(porter.PorterError):
                porter.port_function(repo, "nope.py:add")
