"""Static scan: find the functions where a slow Python port pays off most.

For Python we use the real AST. For every other supported language we use
line-oriented patterns and brace matching, so those numbers are estimates and
are marked as such (confidence = "regex").
"""
from __future__ import annotations

import ast
import os
import re
from dataclasses import dataclass, field, asdict
from typing import List, Optional

from .languages import (
    NOT_FUNCTIONS,
    extractor_for,
    is_brace_language,
    language_for_path,
)
from .util import relpath_posix

MAX_FILE_BYTES = 2 * 1024 * 1024
MAX_LINE_LENGTH = 4000

IGNORE_DIRS = {
    ".git", ".hg", ".svn", "node_modules", "target", "dist", "build", "out", "vendor",
    "__pycache__", ".venv", "venv", "env", ".tox", ".mypy_cache", ".pytest_cache",
    ".ruff_cache", ".idea", ".vs", ".next", ".nuxt", "coverage", "htmlcov", ".python-anything",
    "bower_components", "Pods", ".gradle", "obj", ".terraform", "site-packages",
}

_IO_RE = re.compile(
    r"\b(open\s*\(|readFile|writeFile|File\.|fs\.|std::fs|os\.Open|os\.ReadFile|ioutil\.|File\.open|fopen|ifstream|ofstream)\b"
)
_THREAD_RE = re.compile(
    r"\b(threading|Thread\b|multiprocessing|concurrent\.futures|tokio::spawn|std::thread|pthread|goroutine|\bgo\s+func|synchronized|std::async|async\s+fn)\b"
)
_FFI_RE = re.compile(
    r"\b(ctypes|unsafe\s*\{|extern\s+\"C\"|pointer|__asm__|asm\s*\(|JNI|napi_|pyo3|libc::)\b"
)

_SPI_WEIGHTS = {
    "loop": 3.0,
    "extra_loop_depth": 2.0,
    "branch": 1.0,
    "call": 0.5,
    "call_cap": 20,
    "recursion": 4.0,
    "line": 0.25,
    "line_cap": 80,
    "stmt": 0.5,
    "stmt_cap": 40,
}


def compute_spi(loops, loop_depth, branches, calls, recursion, lines, stmts) -> float:
    """Slowness Potential Index: a transparent heuristic, bigger = hotter candidate."""
    w = _SPI_WEIGHTS
    score = (
        w["loop"] * loops
        + w["extra_loop_depth"] * max(0, loop_depth - 1)
        + w["branch"] * branches
        + w["call"] * min(calls, w["call_cap"])
        + w["recursion"] * (1 if recursion else 0)
        + w["line"] * min(lines, w["line_cap"])
        + w["stmt"] * min(stmts, w["stmt_cap"])
    )
    return round(score, 1)


@dataclass
class Unit:
    name: str
    qual: str
    path: str
    abs_path: str
    lang: str
    lineno: int
    end_line: int
    lines: int
    stmts: int
    loops: int
    loop_depth: int
    branches: int
    calls: int
    recursion: bool
    spi: float
    flags: List[str] = field(default_factory=list)
    confidence: str = "ast"

    def to_dict(self):
        return asdict(self)


@dataclass
class RepoScan:
    root: str
    total_files: int
    total_loc: int
    languages: dict
    units: List[Unit]
    notes: List[str]
    files_scanned: List[str] = field(default_factory=list)

    def to_dict(self):
        return {
            "root": self.root,
            "total_files": self.total_files,
            "total_loc": self.total_loc,
            "languages": self.languages,
            "units": [u.to_dict() for u in self.units],
            "notes": self.notes,
        }


# ---------------------------------------------------------------------------
# Python AST extraction
# ---------------------------------------------------------------------------


def _py_metrics(node):
    """Count loops/branches/calls inside a function, skipping nested definitions."""
    counters = {"loops": 0, "branches": 0, "calls": 0, "stmts": 0, "depth": 0}
    callees = set()
    try_types = (ast.Try, ast.TryStar) if hasattr(ast, "TryStar") else (ast.Try,)

    def visit(n, depth):
        for child in ast.iter_child_nodes(n):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
                continue
            if isinstance(child, (ast.For, ast.AsyncFor, ast.While)):
                counters["loops"] += 1
                counters["stmts"] += 1
                nd = depth + 1
                if nd > counters["depth"]:
                    counters["depth"] = nd
                visit(child, nd)
            elif isinstance(child, (ast.If, ast.IfExp)):
                counters["branches"] += 1
                if isinstance(child, ast.If):
                    counters["stmts"] += 1
                visit(child, depth)
            elif isinstance(child, try_types):
                handlers = getattr(child, "handlers", [])
                counters["branches"] += max(1, len(handlers)) if (handlers or child.finalbody) else 0
                counters["stmts"] += 1
                visit(child, depth)
            elif isinstance(child, (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)):
                gens = child.generators
                counters["loops"] += max(1, len(gens))
                nd = depth + 1
                if nd > counters["depth"]:
                    counters["depth"] = nd
                visit(child, nd)
            elif isinstance(child, ast.Call):
                counters["calls"] += 1
                fn = child.func
                if isinstance(fn, ast.Name):
                    callees.add(fn.id)
                elif isinstance(fn, ast.Attribute):
                    callees.add(fn.attr)
                visit(child, depth)
            elif isinstance(child, ast.stmt):
                counters["stmts"] += 1
                visit(child, depth)
            else:
                visit(child, depth)

    visit(node, 0)
    return counters, callees


class _PyVisitor(ast.NodeVisitor):
    def __init__(self, rel_path, abs_path):
        self.rel_path = rel_path
        self.abs_path = abs_path
        self.units = []
        self.class_stack = []

    def visit_ClassDef(self, node):
        self.class_stack.append(node.name)
        self.generic_visit(node)
        self.class_stack.pop()

    def _add(self, node, qual):
        counters, callees = _py_metrics(node)
        lines = max(1, (getattr(node, "end_lineno", node.lineno) or node.lineno) - node.lineno + 1)
        recursion = node.name in callees
        flags = []
        if recursion:
            flags.append("recursive")
        if counters["depth"] >= 2:
            flags.append("loop-depth %d" % counters["depth"])
        if isinstance(node, ast.AsyncFunctionDef):
            flags.append("async")
        if lines <= 3:
            flags.append("tiny")
        if counters["loops"] == 0:
            flags.append("no-loops")
        spi = compute_spi(
            counters["loops"], counters["depth"], counters["branches"], counters["calls"],
            recursion, lines, counters["stmts"],
        )
        unit = Unit(
            name=node.name,
            qual=qual,
            path=self.rel_path,
            abs_path=self.abs_path,
            lang="Python",
            lineno=node.lineno,
            end_line=getattr(node, "end_lineno", node.lineno) or node.lineno,
            lines=lines,
            stmts=counters["stmts"],
            loops=counters["loops"],
            loop_depth=counters["depth"],
            branches=counters["branches"],
            calls=counters["calls"],
            recursion=recursion,
            spi=spi,
            flags=flags,
            confidence="ast",
        )
        self.units.append(unit)

    def visit_FunctionDef(self, node):
        qual = ".".join(self.class_stack + [node.name])
        self._add(node, qual)
        # Nested functions are visited too; they get their own units.
        self.class_stack.append(node.name)
        self.generic_visit(node)
        self.class_stack.pop()

    def visit_AsyncFunctionDef(self, node):
        self.visit_FunctionDef(node)


def scan_python_file(abs_path, rel_path, notes):
    try:
        with open(abs_path, "r", encoding="utf-8", errors="replace") as fh:
            source = fh.read()
    except OSError as exc:
        notes.append("could not read %s: %s" % (rel_path, exc))
        return [], 0
    loc = source.count("\n") + (1 if source and not source.endswith("\n") else 0)
    try:
        tree = ast.parse(source, filename=rel_path)
    except SyntaxError as exc:
        notes.append("skipped %s: Python syntax error at line %s" % (rel_path, exc.lineno))
        return [], loc
    visitor = _PyVisitor(rel_path, abs_path)
    visitor.visit(tree)
    return visitor.units, loc


# ---------------------------------------------------------------------------
# Regex based extraction for other languages
# ---------------------------------------------------------------------------


def _strip_strings_and_comments(text: str) -> str:
    """Replace string contents and comments with spaces so keyword counts stay sane."""
    out = []
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        nxt = text[i + 1] if i + 1 < n else ""
        if ch == "/" and nxt == "/":
            j = text.find("\n", i)
            if j == -1:
                j = n
            out.append(" " * (j - i))
            i = j
        elif ch == "/" and nxt == "*":
            j = text.find("*/", i + 2)
            j = n if j == -1 else j + 2
            out.append(" " * (j - i))
            i = j
        elif ch == "#" and (i == 0 or text[i - 1] not in ("$", "{")):
            j = text.find("\n", i)
            if j == -1:
                j = n
            out.append(" " * (j - i))
            i = j
        elif ch in ("'", '"', "`"):
            quote = ch
            j = i + 1
            while j < n:
                if text[j] == "\\":
                    j += 2
                    continue
                if text[j] == quote:
                    j += 1
                    break
                j += 1
            out.append(quote + " " * max(0, j - i - 2) + (quote if j - i >= 2 else ""))
            i = j
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def _find_block_end(source: str, start: int):
    """Return index just past the matching '}' for the first '{' at/after start."""
    n = len(source)
    i = start
    while i < n and source[i] != "{":
        if source[i] == "\n":
            # declaration without a body (abstract / interface): give up
            pass
        i += 1
    if i >= n:
        return -1
    depth = 0
    while i < n:
        ch = source[i]
        nxt = source[i + 1] if i + 1 < n else ""
        if ch == "/" and nxt == "/":
            j = source.find("\n", i)
            i = n if j == -1 else j
            continue
        if ch == "/" and nxt == "*":
            j = source.find("*/", i + 2)
            i = n if j == -1 else j + 2
            continue
        if ch in ("'", '"', "`"):
            quote = ch
            j = i + 1
            while j < n:
                if source[j] == "\\":
                    j += 2
                    continue
                if source[j] == quote:
                    j += 1
                    break
                j += 1
            i = j
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return i + 1
        i += 1
    return n


_LOOP_RE = re.compile(r"\b(for|while|loop|forEach|repeat)\b")
_BRANCH_RE = re.compile(r"\b(if|elif|match|switch|case|catch|except|rescue|when|select)\b")
_CALL_RE = re.compile(r"([A-Za-z_$][\w$]*)\s*\(")
_CALL_SKIP = {
    "if", "for", "while", "switch", "catch", "return", "sizeof", "function", "typeof", "case",
    "match", "loop", "with", "until", "unless", "elseif", "else", "new", "delete", "await",
}


def _metrics_from_text(body_clean: str, short_name: str, brace: bool, base_depth: int = 0):
    loops = len(_LOOP_RE.findall(body_clean))
    branches = len(_BRANCH_RE.findall(body_clean))
    calls = 0
    for m in _CALL_RE.finditer(body_clean):
        if m.group(1) not in _CALL_SKIP:
            calls += 1
    recursion = bool(re.search(r"\b" + re.escape(short_name) + r"\s*\(", body_clean))
    loop_depth = 0
    if brace and loops:
        depth = base_depth
        pending_loop = False
        max_loop = 0
        loop_depths = []
        paren_depth = 0
        i = 0
        n = len(body_clean)
        while i < n:
            ch = body_clean[i]
            if ch == "(":
                paren_depth += 1
            elif ch == ")":
                paren_depth = max(0, paren_depth - 1)
            elif ch == "{":
                depth += 1
                if pending_loop:
                    loop_depths.append(depth)
                    pending_loop = False
                    if len(loop_depths) > max_loop:
                        max_loop = len(loop_depths)
            elif ch == "}":
                while loop_depths and loop_depths[-1] == depth:
                    loop_depths.pop()
                depth -= 1
            elif ch == ";":
                if paren_depth == 0:
                    pending_loop = False
            else:
                if ch.isalpha() or ch == "_":
                    j = i
                    while j < n and (body_clean[j].isalnum() or body_clean[j] == "_"):
                        j += 1
                    word = body_clean[i:j]
                    if word in ("for", "while", "loop", "forEach", "repeat"):
                        pending_loop = True
                    i = j
                    continue
            i += 1
        loop_depth = max_loop
    elif loops:
        loop_depth = 1
    return loops, loop_depth, branches, calls, recursion


def scan_regex_file(abs_path, rel_path, language, notes):
    try:
        with open(abs_path, "r", encoding="utf-8", errors="replace") as fh:
            source = fh.read()
    except OSError as exc:
        notes.append("could not read %s: %s" % (rel_path, exc))
        return [], 0
    loc = source.count("\n") + (1 if source and not source.endswith("\n") else 0)
    patterns = extractor_for(language)
    if not patterns:
        return [], loc
    lines = source.splitlines()
    line_offsets = []
    off = 0
    for ln in lines:
        line_offsets.append(off)
        off += len(ln) + 1
    brace = is_brace_language(language)
    units = []
    seen_lines = set()
    for lineno, line in enumerate(lines, 1):
        if len(line) > 2000:
            continue  # minified or generated
        for pat in patterns:
            m = pat.search(line)
            if not m:
                continue
            name = m.group(1)
            if name in NOT_FUNCTIONS or len(name) < 2:
                continue
            if lineno in seen_lines:
                continue
            seen_lines.add(lineno)
            start = line_offsets[lineno - 1] + m.start(1)
            if brace:
                open_brace = source.find("{", line_offsets[lineno - 1] + m.end() - 1)
                if open_brace == -1:
                    clean = line
                    end_line = lineno
                    body_clean = _strip_strings_and_comments(clean)
                else:
                    end_idx = _find_block_end(source, open_brace)
                    end_line = source.count("\n", 0, max(0, end_idx - 1)) + 1
                    clean = _strip_strings_and_comments(source[start:end_idx])
                    body_clean = clean
            else:
                # keyword-delimited languages: up to the next def/fn/func at the same-ish indent
                end_line = min(len(lines), lineno + 60)
                for probe in range(lineno, min(len(lines), lineno + 80)):
                    nxt = lines[probe]
                    if probe > lineno and re.match(r"^\s*(def|function|fn|func)\s", nxt):
                        end_line = probe
                        break
                body = "\n".join(lines[lineno - 1 : end_line])
                body_clean = _strip_strings_and_comments(body)
            loops, loop_depth, branches, calls, recursion = _metrics_from_text(body_clean, name.split(".")[-1], brace)
            lines_spanned = max(1, end_line - lineno + 1)
            stmts = max(1, body_clean.count(";") + sum(1 for ln in body_clean.splitlines() if ln.strip()))
            flags = []
            if recursion:
                flags.append("recursive")
            if loop_depth >= 2:
                flags.append("loop-depth %d" % loop_depth)
            if lines_spanned <= 3:
                flags.append("tiny")
            if loops == 0:
                flags.append("no-loops")
            spi = compute_spi(loops, loop_depth, branches, calls, recursion, lines_spanned, stmts)
            units.append(
                Unit(
                    name=name.split(".")[-1],
                    qual=name if "." in name else name,
                    path=rel_path,
                    abs_path=abs_path,
                    lang=language,
                    lineno=lineno,
                    end_line=end_line,
                    lines=lines_spanned,
                    stmts=stmts,
                    loops=loops,
                    loop_depth=loop_depth,
                    branches=branches,
                    calls=calls,
                    recursion=recursion,
                    spi=spi,
                    flags=flags,
                    confidence="regex",
                )
            )
            break
    return units, loc


# ---------------------------------------------------------------------------
# Repository scan
# ---------------------------------------------------------------------------


def iter_source_files(root, ignore_dirs=None):
    ignored = set(IGNORE_DIRS)
    if ignore_dirs:
        ignored.update(ignore_dirs)
    root = os.path.abspath(root)
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames[:] = sorted(d for d in dirnames if d not in ignored and not d.startswith(".git"))
        for filename in sorted(filenames):
            ext = os.path.splitext(filename)[1].lower()
            language = language_for_path(filename)
            if not language:
                continue
            abs_path = os.path.join(dirpath, filename)
            rel = relpath_posix(abs_path, root)
            yield abs_path, rel, language


def scan_repo(root, ignore_dirs=None) -> RepoScan:
    root = os.path.abspath(root)
    if not os.path.isdir(root):
        raise FileNotFoundError("not a directory: %s" % root)
    notes = []
    languages = {}
    units = []
    files_scanned = []
    total_loc = 0
    for abs_path, rel, language in iter_source_files(root, ignore_dirs):
        try:
            size = os.path.getsize(abs_path)
        except OSError:
            continue
        if size > MAX_FILE_BYTES:
            notes.append("skipped %s: larger than %d KiB" % (rel, MAX_FILE_BYTES // 1024))
            continue
        try:
            with open(abs_path, "r", encoding="utf-8", errors="replace") as fh:
                head = fh.read(65536)
        except OSError as exc:
            notes.append("could not read %s: %s" % (rel, exc))
            continue
        if "\x00" in head:
            notes.append("skipped %s: binary content" % rel)
            continue
        if head and max((len(ln) for ln in head.splitlines()[:200]), default=0) > MAX_LINE_LENGTH and ".min." in rel:
            notes.append("skipped %s: minified file" % rel)
            continue
        if language == "Python":
            file_units, loc = scan_python_file(abs_path, rel, notes)
        else:
            file_units, loc = scan_regex_file(abs_path, rel, language, notes)
        langs = languages.setdefault(language, {"files": 0, "loc": 0})
        langs["files"] += 1
        langs["loc"] += loc
        total_loc += loc
        files_scanned.append(rel)
        units.extend(file_units)
    units.sort(key=lambda u: (-u.spi, -u.loops, -u.lines, u.path, u.lineno))
    return RepoScan(
        root=root,
        total_files=len(files_scanned),
        total_loc=total_loc,
        languages=languages,
        units=units,
        notes=notes,
        files_scanned=files_scanned,
    )
