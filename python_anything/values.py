"""JSON-safe value encoding and structural comparison.

Recorded behaviour has to travel through JSON. Python values that JSON does
not know (tuples, sets, bytes, NaN/Infinity, dicts with non-string keys,
arbitrary objects) are wrapped in small tagged objects so that a port that
returns a different *type* (a list where the original returned a tuple) is
reported as a mismatch instead of silently comparing equal.
"""
from __future__ import annotations

import base64
import json
import math

_MAX_DEPTH = 80


def encode_value(value, _depth=0):
    if _depth > _MAX_DEPTH:
        return {"$object": {"type": type(value).__name__, "repr": repr(value)}}
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if math.isnan(value):
            return {"$float": "nan"}
        if math.isinf(value):
            return {"$float": "inf" if value > 0 else "-inf"}
        return value
    if isinstance(value, str):
        return value
    if isinstance(value, (bytes, bytearray, memoryview)):
        return {"$bytes": base64.b64encode(bytes(value)).decode("ascii")}
    if isinstance(value, list):
        return [encode_value(v, _depth + 1) for v in value]
    if isinstance(value, tuple):
        return {"$tuple": [encode_value(v, _depth + 1) for v in value]}
    if isinstance(value, (set, frozenset)):
        items = [encode_value(v, _depth + 1) for v in value]
        items.sort(key=lambda x: json.dumps(x, sort_keys=True, ensure_ascii=False))
        return {"$set": items}
    if isinstance(value, dict):
        if all(isinstance(k, str) for k in value):
            return {k: encode_value(v, _depth + 1) for k, v in value.items()}
        pairs = [[encode_value(k, _depth + 1), encode_value(v, _depth + 1)] for k, v in value.items()]
        pairs.sort(key=lambda kv: json.dumps(kv[0], sort_keys=True, ensure_ascii=False))
        return {"$dict": pairs}
    if isinstance(value, complex):
        return {"$complex": [encode_value(value.real, _depth + 1), encode_value(value.imag, _depth + 1)]}
    if isinstance(value, range):
        return {"$range": [value.start, value.stop, value.step]}
    return {"$object": {"type": type(value).__name__, "repr": repr(value)}}


def decode_value(value):
    """Rebuild a Python value from an encoded one (best effort, for display/tools)."""
    if isinstance(value, list):
        return [decode_value(v) for v in value]
    if isinstance(value, dict):
        if "$tuple" in value and len(value) == 1:
            return tuple(decode_value(v) for v in value["$tuple"])
        if "$set" in value and len(value) == 1:
            return {decode_value(v) for v in value["$set"]}
        if "$bytes" in value and len(value) == 1:
            return base64.b64decode(value["$bytes"])
        if "$float" in value and len(value) == 1:
            return float(value["$float"])
        if "$range" in value and len(value) == 1 and len(value["$range"]) == 3:
            return range(*value["$range"])
        if "$dict" in value and len(value) == 1:
            return {_hashable(decode_value(k)): decode_value(v) for k, v in value["$dict"]}
        if "$complex" in value and len(value) == 1:
            re_, im_ = (decode_value(v) for v in value["$complex"])
            return complex(re_, im_)
        return {k: decode_value(v) for k, v in value.items()}
    return value


def _hashable(v):
    if isinstance(v, list):
        return tuple(_hashable(x) for x in v)
    return v


def short_type(v) -> str:
    if v is None:
        return "None"
    if isinstance(v, dict) and len(v) == 1:
        key = next(iter(v))
        if key in ("$tuple", "$set", "$bytes", "$float", "$dict", "$object", "$complex", "$range"):
            return key[1:]
    return type(v).__name__


def fmt_value(v, maxlen: int = 72) -> str:
    try:
        text = json.dumps(v, ensure_ascii=False, separators=(",", ":"))
    except (TypeError, ValueError):
        text = repr(v)
    if len(text) > maxlen:
        text = text[: maxlen - 3] + "..."
    return text


def nums_close(a, b, tol: float) -> bool:
    if a == b:
        return True
    try:
        if math.isnan(a) and math.isnan(b):
            return True
        if tol == 0:
            return False  # Keep exact int/float equality beyond float precision.
        return math.isclose(a, b, rel_tol=tol, abs_tol=tol)
    except OverflowError:
        # A Python integer may exceed the range of a double.
        return False


def compare_encoded(expected, actual, path: str = "$", float_tol: float = 1e-9, max_diffs: int = 20):
    """Compare two encoded values; return human readable difference lines."""
    diffs = []

    def add(p, msg):
        if len(diffs) < max_diffs:
            diffs.append("at %s: %s" % (p, msg))

    def walk(e, a, p):
        if len(diffs) >= max_diffs:
            return
        if isinstance(e, bool) or isinstance(a, bool):
            if type(e) is not type(a) or e != a:
                add(p, "expected %s, got %s" % (fmt_value(e), fmt_value(a)))
            return
        if isinstance(e, (int, float)) and isinstance(a, (int, float)):
            if isinstance(e, int) and isinstance(a, int):
                if e != a:
                    add(p, "expected %s, got %s" % (fmt_value(e), fmt_value(a)))
            else:
                if not nums_close(e, a, float_tol):
                    add(p, "expected %s, got %s" % (fmt_value(e), fmt_value(a)))
            return
        if type(e) is not type(a):
            add(p, "expected %s (%s), got %s (%s)" % (fmt_value(e), short_type(e), fmt_value(a), short_type(a)))
            return
        if isinstance(e, str) or e is None:
            if e != a:
                add(p, "expected %s, got %s" % (fmt_value(e), fmt_value(a)))
            return
        if isinstance(e, list):
            if len(e) != len(a):
                add(p, "length differs: expected %d, got %d" % (len(e), len(a)))
            for i in range(min(len(e), len(a))):
                walk(e[i], a[i], "%s[%d]" % (p, i))
            return
        if isinstance(e, dict):
            ek, ak = set(e.keys()), set(a.keys())
            if ek != ak:
                parts = []
                missing = sorted(ek - ak)
                extra = sorted(ak - ek)
                if missing:
                    parts.append("missing keys %s" % fmt_value(missing[:6], 100))
                if extra:
                    parts.append("unexpected keys %s" % fmt_value(extra[:6], 100))
                add(p, "; ".join(parts))
            for k in sorted(ek & ak):
                walk(e[k], a[k], "%s.%s" % (p, k))
            return
        if e != a:
            add(p, "expected %s, got %s" % (fmt_value(e), fmt_value(a)))

    walk(expected, actual, path)
    return diffs


def _normalize_error_message(msg: str) -> str:
    import re

    return re.sub(r"0x[0-9a-fA-F]+", "0xADDR", msg or "").strip()


def errors_match(expected_err, actual_err, mode: str = "type"):
    """Compare recorded error dicts {type, message}."""
    if not expected_err or not actual_err:
        return False
    if expected_err.get("type") != actual_err.get("type"):
        return False
    if mode == "exact":
        return _normalize_error_message(expected_err.get("message", "")) == _normalize_error_message(
            actual_err.get("message", "")
        )
    return True
