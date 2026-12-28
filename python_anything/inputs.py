"""Input generation for recordings and fuzzing.

Inputs are derived from a Python callable's signature (annotations first, then
parameter names) or from an explicit parameter spec for command adapters.
Everything is deterministic for a given seed.
"""
from __future__ import annotations

import inspect
import json
import random
import re
import types
import typing

STR_POOL = [
    "", "a", "a@b", "abc", "hello world", "  padded  ", "12345", "AaBbCc",
    "user@example.com", "The quick brown fox jumps over the lazy dog",
    "racecar", "listen silent", "a" * 40, "ab" * 33, "Hello, World!", "中文 测试",
    "aB3!xY", "aeiouAEIOU", "The rain in Spain stays mainly in the plain.",
]

WORDS = [
    "the", "quick", "brown", "fox", "jumps", "over", "lazy", "dog", "hello", "world",
    "python", "port", "slow", "fast", "banana", "kiwi", "apple", "code", "test", "data",
    "alpha", "beta", "gamma", "delta", "river", "stone", "light", "sound", "north", "south",
]

_INT_POOL = [0, 1, 2, 3, 4, 5, 7, 10, 12, 16, 25, 50, 100, -1, -2, -5, -10, 1000]
_FLOAT_POOL = [0.0, 0.5, 1.0, -1.0, 2.5, 3.14, 10.0, -0.25]

_INT_NAME_RE = re.compile(
    r"^(n|m|k|x|y|i|j|num|count|size|length|len|lo|hi|low|high|steps|step|limit|index|idx|"
    r"width|height|total|start|end|base|exp|power|times|rounds|depth|seed|offset|pos|position|"
    r"value|val|a|b|c)$",
    re.I,
)
_STR_NAME_RE = re.compile(
    r"text|string|^str$|^s$|word|sentence|name|line$|line_|char|chars|message|msg|pattern|prefix|"
    r"suffix|input|content|body|title|label|query|source|target|path|file|url|email|sep|separator",
    re.I,
)
_LIST_NAME_RE = re.compile(
    r"items|values|nums|numbers|arr|array|list|seq|data|xs|rows|elems|elements|collection|records", re.I
)
_BOOL_NAME_RE = re.compile(
    r"^(flag|verbose|enabled|use_|is_|has_|debug|strict|asc|desc|reverse|sorted|case|unique|trim)", re.I
)
_FLOAT_NAME_RE = re.compile(r"ratio|rate|factor|weight|scale|prob|alpha|beta|threshold|tol|epsilon|price|avg", re.I)

KNOWN_KINDS = (
    "int", "float", "str", "bool", "list[int]", "list[str]", "list[list[int]]", "list[any]",
    "dict[str,int]", "dict[str,str]", "any",
)

_KIND_ALIASES = {
    "integer": "int", "number": "int", "int64": "int", "i": "int",
    "string": "str", "text": "str", "s": "str",
    "boolean": "bool", "flag": "bool",
    "list": "list[int]", "array": "list[int]", "ints": "list[int]", "nums": "list[int]",
    "strings": "list[str]", "words": "list[str]",
    "dict": "dict[str,int]", "map": "dict[str,int]", "object": "dict[str,int]",
}


def normalize_kind(text):
    if text is None:
        return "any"
    t = str(text).strip().lower()
    t = re.sub(r"\s+", "", t)
    t = t.replace("typing.", "").replace("builtins.", "")
    if t.endswith("?"):
        t = t[:-1]
    if t.startswith("optional[") and t.endswith("]"):
        t = t[len("optional[") : -1]
    if t in KNOWN_KINDS:
        return t
    if t in _KIND_ALIASES:
        return _KIND_ALIASES[t]
    return "any"


def kind_from_name(name):
    if not name:
        return None
    if _BOOL_NAME_RE.search(name):
        return "bool"
    if _FLOAT_NAME_RE.search(name):
        return "float"
    if _LIST_NAME_RE.search(name):
        return "list[int]"
    if _STR_NAME_RE.search(name):
        return "str"
    if _INT_NAME_RE.match(name):
        return "int"
    return None


def _kind_from_annotation(ann):
    """Return (kind, nullable) or (None, False) when the annotation is unusable."""
    if ann is inspect.Parameter.empty or ann is None:
        return None, False
    if isinstance(ann, str):
        s = re.sub(r"\s+", "", ann)
        nullable = False
        m = re.match(r"^(?:typing\.)?Optional\[(.*)\]$", s)
        if m:
            nullable = True
            s = m.group(1).strip()
        if "|" in s:
            parts = [p.strip() for p in s.split("|")]
            if "None" in parts:
                nullable = True
                parts = [p for p in parts if p != "None"]
            if len(parts) == 1:
                s = parts[0]
            else:
                return None, nullable
        s = s.replace("typing.", "")
        base = {
            "int": "int", "float": "float", "str": "str", "bool": "bool", "any": "any",
            "list[int]": "list[int]", "List[int]": "list[int]", "list[str]": "list[str]",
            "List[str]": "list[str]", "dict[str,int]": "dict[str,int]", "Dict[str,int]": "dict[str,int]",
            "dict[str,str]": "dict[str,str]", "Dict[str,str]": "dict[str,str]",
            "list[list[int]]": "list[list[int]]", "List[List[int]]": "list[list[int]]",
        }.get(s, None)
        if s in KNOWN_KINDS:
            return s, nullable
        return base, nullable
    nullable = False
    origin = typing.get_origin(ann)
    args = typing.get_args(ann)
    if origin is typing.Union or (hasattr(types, "UnionType") and origin is types.UnionType):
        non_none = [a for a in args if a is not type(None)]
        nullable = len(non_none) != len(args)
        if len(non_none) == 1:
            k, _ = _kind_from_annotation(non_none[0])
            return k, nullable
        return None, nullable
    if ann is int:
        return "int", False
    if ann is float:
        return "float", False
    if ann is str:
        return "str", False
    if ann is bool:
        return "bool", False
    if ann is typing.Any:
        return "any", False
    if origin is list or ann is list:
        inner = args[0] if args else None
        if inner is None:
            return "list[any]", False
        inner_kind, _ = _kind_from_annotation(inner)
        if inner_kind == "int":
            return "list[int]", False
        if inner_kind == "str":
            return "list[str]", False
        if inner_kind in ("list[int]", "list[any]"):
            return "list[list[int]]", False
        return "list[any]", False
    if origin is dict or ann is dict:
        if len(args) == 2:
            k, _ = _kind_from_annotation(args[1])
            if k == "str":
                return "dict[str,str]", False
            if k == "int":
                return "dict[str,int]", False
        return "dict[str,int]", False
    return None, False


def _rand_int(rng):
    if rng.random() < 0.75:
        return rng.choice(_INT_POOL)
    return rng.randint(0, 40)


def _rand_str(rng):
    r = rng.random()
    if r < 0.30:
        return rng.choice(STR_POOL)
    if r < 0.50:
        n = rng.choice([0, 1, 2, 3, 5, 8, 13, 21])
        return "".join(rng.choice("abcABC 019.,!?-_") for _ in range(n))
    if r < 0.82:
        n = rng.choice([16, 24, 32, 48, 64, 96, 128, 200])
        alphabet = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ ,.!?0123456789"
        return "".join(rng.choice(alphabet) for _ in range(n))
    words = [rng.choice(WORDS) for _ in range(rng.randint(1, 8))]
    sep = rng.choice([" ", "  ", "-", "\n", ", "])
    s = sep.join(words)
    if rng.random() < 0.35:
        s = s.upper()
    if rng.random() < 0.35:
        s = s + rng.choice(["!", "?", ".", " a@b.com", "  ", "中文", " ae "])
    return s


def _rand_float(rng):
    if rng.random() < 0.6:
        return rng.choice(_FLOAT_POOL)
    return round(rng.uniform(-10.0, 10.0), 4)


def _gen_value(rng, kind, nullable, name):
    if nullable and rng.random() < 0.15:
        return None
    if kind is None:
        kind = kind_from_name(name) or "any"
    if kind == "int":
        return _rand_int(rng)
    if kind == "float":
        return _rand_float(rng)
    if kind == "str":
        return _rand_str(rng)
    if kind == "bool":
        return rng.choice([True, False])
    if kind == "list[int]":
        n = rng.choice([0, 1, 2, 3, 4, 5, 6, 8, 10, 12])
        return [rng.choice([0, 1, 2, 3, 5, 8, 13, 21, 100, -1, -2, -5]) for _ in range(n)]
    if kind == "list[str]":
        n = rng.choice([0, 1, 2, 3, 4, 5, 6])
        return [_rand_str(rng) if rng.random() < 0.4 else rng.choice(STR_POOL[:12]) for _ in range(n)]
    if kind == "list[list[int]]":
        rows = rng.choice([0, 1, 2, 3, 4])
        return [[rng.choice([0, 1, 2, 3, 5, 10, -1, -3]) for _ in range(rng.choice([0, 1, 2, 3, 4, 5]))] for _ in range(rows)]
    if kind == "list[any]":
        n = rng.choice([0, 2, 3, 5, 8])
        return [_gen_value(rng, rng.choice(["int", "str", "float", "bool"]), False, None) for _ in range(n)]
    if kind == "dict[str,int]":
        n = rng.choice([0, 1, 2, 3, 5])
        return {rng.choice(WORDS) + str(i): _rand_int(rng) for i in range(n)}
    if kind == "dict[str,str]":
        n = rng.choice([0, 1, 2, 3])
        return {rng.choice(WORDS) + str(i): rng.choice(STR_POOL[:12]) for i in range(n)}
    # any
    r = rng.random()
    if r < 0.35:
        return _rand_int(rng)
    if r < 0.70:
        return _rand_str(rng)
    if r < 0.85:
        return _gen_value(rng, "list[int]", False, None)
    if r < 0.95:
        return _rand_float(rng)
    return rng.choice([True, False])


def gen_value(rng, kind, nullable=False, name=None):
    return _gen_value(rng, kind, nullable, name)


def describe_param(param):
    """(kind, nullable) for an inspect.Parameter.

    An unannotated parameter falls back to its name (count -> int, text -> str,
    ...); a default of None marks the parameter nullable so None gets generated
    some of the time.
    """
    kind, nullable = _kind_from_annotation(param.annotation)
    if param.default is None:
        nullable = True
    if kind is None:
        kind = kind_from_name(param.name) or "any"
    return kind, nullable


def safe_signature(fn):
    try:
        return inspect.signature(fn)
    except (TypeError, ValueError):
        return None


def _input_key(args, kwargs):
    return json.dumps([args, kwargs], sort_keys=True, ensure_ascii=False, default=repr)


def _unique_cases(build, count, exclude):
    seen = {_input_key(row.get("args", []), row.get("kwargs", {})) for row in exclude}
    cases = []
    # Allow the same seed to walk past a recording, even for a small fuzz count.
    # Bound retries for signatures with very few possible inputs.
    for _ in range(max((count + len(seen)) * 20, 50)):
        if len(cases) >= count:
            break
        args, kwargs = build()
        key = _input_key(args, kwargs)
        if key not in seen:
            seen.add(key)
            cases.append({"args": args, "kwargs": kwargs})
    return cases


def cases_from_signature(sig, count=24, seed=1234, exclude=()):
    """Generate call cases {'args': [...], 'kwargs': {...}} for a Python signature."""
    rng = random.Random(seed)
    specs = []
    for p in sig.parameters.values():
        if p.kind in (inspect.Parameter.VAR_POSITIONAL, inspect.Parameter.VAR_KEYWORD):
            continue
        if p.kind == inspect.Parameter.POSITIONAL_ONLY:
            pos_kind = "posonly"
        elif p.kind == inspect.Parameter.KEYWORD_ONLY:
            pos_kind = "kwonly"
        else:
            pos_kind = "pos"
        kind, nullable = describe_param(p)
        specs.append({"param": p, "kind": kind, "nullable": nullable, "slot": pos_kind})
    positional = [s for s in specs if s["slot"] in ("pos", "posonly")]
    keyword_only = [s for s in specs if s["slot"] == "kwonly"]

    def build():
        args, kwargs = [], {}
        if positional:
            # How many trailing defaulted parameters to omit this time.
            optional_tail = 0
            for s in reversed(positional):
                if s["param"].default is not inspect.Parameter.empty:
                    optional_tail += 1
                else:
                    break
            omit = rng.randint(0, optional_tail) if optional_tail and rng.random() < 0.5 else 0
            for s in positional[: len(positional) - omit if omit else None]:
                if s["param"].default is not inspect.Parameter.empty and rng.random() < 0.15:
                    args.append(s["param"].default)
                else:
                    args.append(_gen_value(rng, s["kind"], s["nullable"], s["param"].name))
        for s in keyword_only:
            p = s["param"]
            if p.default is not inspect.Parameter.empty and rng.random() < 0.3:
                continue
            if p.default is not inspect.Parameter.empty and rng.random() < 0.3:
                kwargs[p.name] = p.default
            else:
                kwargs[p.name] = _gen_value(rng, s["kind"], s["nullable"], p.name)
        return args, kwargs

    return _unique_cases(build, count if specs else min(count, 1), exclude)


def cases_from_params(params, count=24, seed=1234, exclude=()):
    """Generate positional cases for a parameter spec [{'name','kind'}, ...]."""
    rng = random.Random(seed)
    specs = [(p.get("name") or ("arg%d" % i), normalize_kind(p.get("kind"))) for i, p in enumerate(params or [])]

    def build():
        return [_gen_value(rng, kind, False, name) for name, kind in specs], {}

    return _unique_cases(build, count if specs else min(count, 1), exclude)


def _split_params(spec):
    """Commas inside e.g. dict[str,int] belong to the type."""
    start = depth = 0
    for i, char in enumerate(spec):
        if char == "[":
            depth += 1
        elif char == "]":
            depth -= 1
            if depth < 0:
                raise ValueError("unmatched ']' in --params")
        elif char == "," and depth == 0:
            yield spec[start:i]
            start = i + 1
    if depth:
        raise ValueError("unclosed '[' in --params")
    yield spec[start:]


def parse_params_spec(spec):
    """Parse 'n:int,s:str,items:list[int]' into [{'name':..., 'kind':...}]."""
    params = []
    if not spec:
        return params
    for chunk in _split_params(str(spec)):
        chunk = chunk.strip()
        if not chunk:
            continue
        if ":" in chunk:
            name, kind = chunk.split(":", 1)
        else:
            name, kind = chunk, "any"
        name = name.strip()
        if not re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", name):
            raise ValueError("invalid parameter name %r in --params" % name)
        params.append({"name": name, "kind": normalize_kind(kind)})
    return params


def load_inputs_file(path):
    """Load cases from JSONL: each line {'args': [...], 'kwargs': {...}} or a bare list."""
    from .util import read_jsonl

    cases = []
    for idx, row in enumerate(read_jsonl(path), 1):
        if isinstance(row, list):
            cases.append({"args": row, "kwargs": {}})
        elif isinstance(row, dict) and "args" in row:
            args = row.get("args")
            if args is None:
                args = []
            if not isinstance(args, list):
                raise ValueError("%s line %d: 'args' must be a list" % (path, idx))
            kwargs = row.get("kwargs")
            if kwargs is None:
                kwargs = {}
            if not isinstance(kwargs, dict):
                raise ValueError("%s line %d: 'kwargs' must be an object" % (path, idx))
            cases.append({"args": args, "kwargs": kwargs})
        else:
            raise ValueError("%s line %d: expected a list or an object with 'args'" % (path, idx))
    return cases
