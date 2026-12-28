import inspect
import json
import os
import tempfile
import unittest

from python_anything import inputs


class KindTests(unittest.TestCase):
    def test_annotation_kinds(self):
        def fn(a: int, b: float, c: str, d: bool, e: list, f: list, g: dict, h: dict, i=None, z=None, j: int = 3):
            pass

        sig = inspect.signature(fn)
        kinds = {name: inputs.describe_param(p) for name, p in sig.parameters.items()}
        self.assertEqual(kinds["a"], ("int", False))
        self.assertEqual(kinds["b"], ("float", False))
        self.assertEqual(kinds["c"], ("str", False))
        self.assertEqual(kinds["d"], ("bool", False))
        self.assertEqual(kinds["e"][0], "list[any]")
        self.assertEqual(kinds["f"][0], "list[any]")
        self.assertEqual(kinds["g"][0], "dict[str,int]")
        self.assertEqual(kinds["i"], ("int", True))  # name hint "i" + default None -> nullable int
        self.assertEqual(kinds["z"], ("any", True))  # default None, no hint
        self.assertEqual(kinds["j"], ("int", False))

    def test_string_and_generic_annotations(self):
        from typing import Dict, List, Optional

        def fn(a: "str", b: Optional[int], c: List[int], d: Dict[str, int], e: "list[str]"):
            pass

        sig = inspect.signature(fn)
        self.assertEqual(inputs.describe_param(sig.parameters["a"]), ("str", False))
        self.assertEqual(inputs.describe_param(sig.parameters["b"]), ("int", True))
        self.assertEqual(inputs.describe_param(sig.parameters["c"]), ("list[int]", False))
        self.assertEqual(inputs.describe_param(sig.parameters["d"]), ("dict[str,int]", False))
        self.assertEqual(inputs.describe_param(sig.parameters["e"]), ("list[str]", False))

    def test_name_hints(self):
        self.assertEqual(inputs.kind_from_name("count"), "int")
        self.assertEqual(inputs.kind_from_name("text"), "str")
        self.assertEqual(inputs.kind_from_name("items"), "list[int]")
        self.assertEqual(inputs.kind_from_name("use_cache"), "bool")
        self.assertEqual(inputs.kind_from_name("ratio"), "float")
        self.assertIsNone(inputs.kind_from_name("zorp"))

    def test_params_spec(self):
        params = inputs.parse_params_spec("text:str, n:int,items:list[str], flag, ratio:float")
        self.assertEqual(
            params,
            [
                {"name": "text", "kind": "str"},
                {"name": "n", "kind": "int"},
                {"name": "items", "kind": "list[str]"},
                {"name": "flag", "kind": "any"},
                {"name": "ratio", "kind": "float"},
            ],
        )
        with self.assertRaises(ValueError):
            inputs.parse_params_spec("bad name:int")
        self.assertEqual(inputs.normalize_kind("integer"), "int")
        self.assertEqual(inputs.normalize_kind("List[int]"), "list[int]")
        self.assertEqual(inputs.normalize_kind("Optional[str]?"), "str")
        self.assertEqual(inputs.normalize_kind("weird"), "any")


class SignatureCaseTests(unittest.TestCase):
    def test_generates_requested_count_and_is_deterministic(self):
        def fn(text: str, n: int, items: list, flag: bool = False, *, limit: int = 5):
            pass

        sig = inspect.signature(fn)
        a = inputs.cases_from_signature(sig, count=20, seed=42)
        b = inputs.cases_from_signature(sig, count=20, seed=42)
        self.assertEqual(a, b)
        self.assertEqual(len(a), 20)
        keys = {json.dumps(c, sort_keys=True) for c in a}
        self.assertEqual(len(keys), 20)
        for case in a:
            self.assertIsInstance(case["args"][0], str)
            self.assertIsInstance(case["args"][1], int)
            self.assertIsInstance(case["args"][2], list)
            for k, v in case["kwargs"].items():
                self.assertEqual(k, "limit")
                self.assertIsInstance(v, int)

    def test_defaults_sometimes_omitted(self):
        def fn(a: int, b: int = 10, c: str = "x"):
            pass

        cases = inputs.cases_from_signature(inspect.signature(fn), count=30, seed=1)
        lengths = {len(c["args"]) for c in cases}
        self.assertIn(1, lengths)
        self.assertIn(3, lengths)

    def test_no_parameters_returns_single_empty_case(self):
        cases = inputs.cases_from_signature(inspect.signature(lambda: 1), count=10, seed=1)
        self.assertEqual(cases, [{"args": [], "kwargs": {}}])

    def test_varargs_ignored(self):
        def fn(*args, **kwargs):
            pass

        self.assertEqual(inputs.cases_from_signature(inspect.signature(fn), count=5), [{"args": [], "kwargs": {}}])


class ParamsCaseTests(unittest.TestCase):
    def test_cases_from_params(self):
        params = [{"name": "text", "kind": "str"}, {"name": "n", "kind": "int"}]
        cases = inputs.cases_from_params(params, count=15, seed=3)
        self.assertEqual(len(cases), 15)
        for case in cases:
            self.assertEqual(len(case["args"]), 2)
            self.assertIsInstance(case["args"][0], str)
            self.assertIsInstance(case["args"][1], int)
            self.assertEqual(case["kwargs"], {})

    def test_empty_params(self):
        self.assertEqual(inputs.cases_from_params([], count=5), [{"args": [], "kwargs": {}}])


class InputFileTests(unittest.TestCase):
    def test_load_inputs_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "in.jsonl")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(json.dumps({"args": [1, 2], "kwargs": {"k": "v"}}) + "\n")
                fh.write("\n")
                fh.write(json.dumps([3, 4]) + "\n")
            rows = inputs.load_inputs_file(path)
            self.assertEqual(rows, [{"args": [1, 2], "kwargs": {"k": "v"}}, {"args": [3, 4], "kwargs": {}}])

    def test_load_inputs_file_rejects_bad_rows(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "bad.jsonl")
            for content in ['{"nope": 1}', '{"args": 5}', '{"args": [], "kwargs": []}', "not json"]:
                with open(path, "w", encoding="utf-8") as fh:
                    fh.write(content + "\n")
                with self.assertRaises(ValueError):
                    inputs.load_inputs_file(path)


class AdapterInputTests(unittest.TestCase):
    def test_dict_parameters_and_exclusions(self):
        params = inputs.parse_params_spec("data:dict[str, int], labels:dict[str,str], n:int")
        self.assertEqual([p["kind"] for p in params], ["dict[str,int]", "dict[str,str]", "int"])
        recorded = inputs.cases_from_params(params, count=24, seed=2)
        fresh = inputs.cases_from_params(params, count=5, seed=2, exclude=recorded)
        self.assertEqual(len(fresh), 5)
        self.assertTrue(all(row not in recorded for row in fresh))
        self.assertEqual(fresh, inputs.cases_from_params(params, count=5, seed=2, exclude=recorded))
        for bad in ("data:dict[str,int", "data:str]"):
            with self.assertRaisesRegex(ValueError, "--params"):
                inputs.parse_params_spec(bad)

    def test_postponed_annotation_with_spaces(self):
        def fn(labels: "typing.Dict[str, str]"):
            pass

        param = inspect.signature(fn).parameters["labels"]
        self.assertEqual(inputs.describe_param(param), ("dict[str,str]", False))
