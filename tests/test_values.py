import math
import unittest

from python_anything import values


class EncodeTests(unittest.TestCase):
    def test_json_native_roundtrip(self):
        for value in [None, True, False, 0, 7, -3, 1.5, "text", [1, "a", None], {"k": [1, 2]}]:
            encoded = values.encode_value(value)
            self.assertEqual(encoded, value)
            self.assertEqual(values.decode_value(encoded), value)

    def test_tuple_is_distinct_from_list(self):
        encoded = values.encode_value((1, 2))
        self.assertEqual(encoded, {"$tuple": [1, 2]})
        diffs = values.compare_encoded(encoded, values.encode_value([1, 2]))
        self.assertTrue(diffs)
        self.assertIn("tuple", diffs[0])

    def test_special_floats(self):
        self.assertEqual(values.encode_value(float("nan")), {"$float": "nan"})
        self.assertEqual(values.encode_value(float("inf")), {"$float": "inf"})
        self.assertEqual(values.encode_value(float("-inf")), {"$float": "-inf"})
        self.assertEqual(values.compare_encoded(values.encode_value(float("nan")), values.encode_value(float("nan"))), [])
        self.assertTrue(values.compare_encoded(values.encode_value(float("inf")), values.encode_value(float("-inf"))))

    def test_set_and_bytes_and_complex(self):
        a = values.encode_value({3, 1, 2})
        b = values.encode_value({2, 3, 1})
        self.assertEqual(a, b)
        self.assertEqual(values.compare_encoded(a, b), [])
        self.assertEqual(values.decode_value(values.encode_value(b"abc")), b"abc")
        self.assertEqual(values.decode_value(values.encode_value(2 + 3j)), 2 + 3j)

    def test_dict_with_non_string_keys(self):
        encoded = values.encode_value({1: "a", (2, 3): "b"})
        self.assertIn("$dict", encoded)
        decoded = values.decode_value(encoded)
        self.assertEqual(decoded[1], "a")
        self.assertEqual(decoded[(2, 3)], "b")

    def test_object_fallback_is_stable(self):
        class Thing:
            def __repr__(self):
                return "<thing>"

        encoded = values.encode_value(Thing())
        self.assertEqual(encoded["$object"]["type"], "Thing")
        self.assertEqual(encoded["$object"]["repr"], "<thing>")

    def test_deep_nesting_is_cut_off(self):
        value = []
        cur = value
        for _ in range(200):
            nxt = []
            cur.append(nxt)
            cur = nxt
        encoded = values.encode_value(value)
        self.assertIsInstance(encoded, list)


class CompareTests(unittest.TestCase):
    def test_equal(self):
        self.assertEqual(values.compare_encoded({"a": [1, 2.0, "x"]}, {"a": [1, 2, "x"]}), [])

    def test_bool_is_not_int(self):
        diffs = values.compare_encoded(True, 1)
        self.assertTrue(diffs)

    def test_float_tolerance(self):
        self.assertEqual(values.compare_encoded([0.1 + 0.2], [0.3], float_tol=1e-9), [])
        self.assertTrue(values.compare_encoded([1.0], [1.1], float_tol=1e-9))

    def test_int_precision(self):
        big = 2 ** 60
        diffs = values.compare_encoded(big, big + 1)
        self.assertTrue(diffs)

    def test_nested_path_reported(self):
        diffs = values.compare_encoded({"items": [1, {"name": "a"}]}, {"items": [1, {"name": "b"}]})
        self.assertEqual(len(diffs), 1)
        self.assertIn("$.items[1].name", diffs[0])
        self.assertIn('expected "a"', diffs[0])
        self.assertIn('got "b"', diffs[0])

    def test_length_and_keys(self):
        diffs = values.compare_encoded([1, 2, 3], [1, 2])
        self.assertTrue(any("length differs" in d for d in diffs))
        diffs = values.compare_encoded({"a": 1, "b": 2}, {"a": 1, "c": 3})
        self.assertTrue(any("missing keys" in d and "unexpected keys" in d for d in diffs))

    def test_type_mismatch(self):
        diffs = values.compare_encoded("5", 5)
        self.assertTrue(diffs)
        self.assertIn("expected", diffs[0])
        self.assertIn("got", diffs[0])

    def test_max_diffs_cap(self):
        diffs = values.compare_encoded(list(range(100)), [x + 1 for x in range(100)], max_diffs=5)
        self.assertEqual(len(diffs), 5)


class ErrorMatchTests(unittest.TestCase):
    def test_type_mode(self):
        e = {"type": "ValueError", "message": "a"}
        a = {"type": "ValueError", "message": "b"}
        self.assertTrue(values.errors_match(e, a, "type"))
        self.assertFalse(values.errors_match(e, a, "exact"))
        self.assertFalse(values.errors_match(e, {"type": "TypeError", "message": "a"}, "type"))
        self.assertFalse(values.errors_match(None, a, "type"))

    def test_exact_ignores_addresses(self):
        e = {"type": "TypeError", "message": "bad object at 0x1234abcd"}
        a = {"type": "TypeError", "message": "bad object at 0x7ff00"}
        self.assertTrue(values.errors_match(e, a, "exact"))

    def test_fmt_value_truncates(self):
        text = values.fmt_value(list(range(100)), maxlen=20)
        self.assertEqual(len(text), 20)
        self.assertTrue(text.endswith("..."))


class ComparisonEdgeTests(unittest.TestCase):
    def test_mixed_numeric_precision_and_infinity(self):
        self.assertTrue(values.compare_encoded(2**60 + 1, float(2**60), float_tol=0))
        self.assertTrue(values.compare_encoded(10**400, 1.0))
        self.assertTrue(values.compare_encoded(math.inf, 1.0))
        self.assertTrue(values.compare_encoded(math.inf, -math.inf))

    def test_mutated_boolean_differs_from_integer(self):
        from python_anything.diffcmd import compare_outcome

        expected = {"ok": True, "args_after": [[True]], "kwargs_after": {"items": [False]}}
        actual = {"ok": True, "args_after": [[1]], "kwargs_after": {"items": [0]}}
        diffs = compare_outcome(expected, actual)
        self.assertEqual(len(diffs), 2)
        self.assertIn("expected true, got 1", diffs[0])
        self.assertIn("expected false, got 0", diffs[1])
