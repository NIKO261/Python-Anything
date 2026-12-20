"""The auto slow-porter: rewrite a Python function into a slower, equivalent one.

The rewrite is honest about how it creates slowness:
  * C-speed builtins (len, sum, min, max, any, all, sorted, list, str.join on
    literals) are replaced by loop-based pure-Python helpers,
  * every for-loop / comprehension iterable is passed through a generator
    wrapper, and every if/while test through a small helper function,
  * the call boundary deep-copies arguments and the result, like a
    cross-language bridge would,
  * with --paranoid the implementation runs twice and the two results are
    compared (extra verification work).

Module-level names the function needs (imports, constants, helpers) are copied
into the generated port so that it stays independent from the original.
"""
from __future__ import annotations

import ast
import builtins
import os
import symtable

from .util import relpath_posix
from .workspace import create_workspace, sanitize_name

BUILTIN_MAP = {
    "len": "_pa_len",
    "sum": "_pa_sum",
    "min": "_pa_min",
    "max": "_pa_max",
    "any": "_pa_any",
    "all": "_pa_all",
    "sorted": "_pa_sorted",
    "list": "_pa_list",
}

_BUILTIN_NAMES = set(dir(builtins)) | {"__debug__", "__name__", "__file__", "__doc__", "__package__", "__spec__"}


class PorterError(Exception):
    pass


RUNTIME_PRELUDE = '''# ---------------------------------------------------------------------------
# python-anything runtime: pure-Python replacements for C-speed builtins plus
# a call boundary. Same results, more Python, more time.
# ---------------------------------------------------------------------------
import copy as _pa_copy


def _pa_iter(iterable):
    for _pa_item in iterable:
        yield _pa_item


def _pa_bool(value):
    if value:
        return True
    else:
        return False


def _pa_len(obj):
    _pa_method = getattr(type(obj), "__len__", None)
    if _pa_method is None:
        return len(obj)
    _pa_spin = 0
    for _pa_mark in _pa_iter((0, 1)):
        _pa_spin = _pa_spin + 1
    return _pa_method(obj)


def _pa_list(iterable):
    _pa_out = []
    for _pa_item in _pa_iter(iterable):
        _pa_out.append(_pa_item)
    return _pa_out


def _pa_sum(iterable, start=0):
    _pa_total = start
    for _pa_item in _pa_iter(iterable):
        _pa_total = _pa_total + _pa_item
    return _pa_total


def _pa_any(iterable):
    for _pa_item in _pa_iter(iterable):
        if _pa_item:
            return True
    return False


def _pa_all(iterable):
    for _pa_item in _pa_iter(iterable):
        if not _pa_item:
            return False
    return True


def _pa_min(*args, **kwargs):
    _pa_key = kwargs.pop("key", None)
    _pa_has_default = "default" in kwargs
    _pa_default = kwargs.pop("default", None)
    if kwargs:
        raise TypeError("min() got an unexpected keyword argument %r" % next(iter(kwargs)))
    if not args:
        raise TypeError("min expected at least 1 argument, got 0")
    if len(args) == 1:
        _pa_items = _pa_list(args[0])
        if not _pa_items:
            if _pa_has_default:
                return _pa_default
            raise ValueError("min() arg is an empty sequence")
    else:
        if _pa_has_default:
            raise TypeError("Cannot specify a default for min() with multiple positional arguments")
        _pa_items = _pa_list(args)
    _pa_best = _pa_items[0]
    _pa_best_key = _pa_best if _pa_key is None else _pa_key(_pa_best)
    for _pa_item in _pa_iter(_pa_items[1:]):
        _pa_k = _pa_item if _pa_key is None else _pa_key(_pa_item)
        if _pa_k < _pa_best_key:
            _pa_best = _pa_item
            _pa_best_key = _pa_k
    return _pa_best


def _pa_max(*args, **kwargs):
    _pa_key = kwargs.pop("key", None)
    _pa_has_default = "default" in kwargs
    _pa_default = kwargs.pop("default", None)
    if kwargs:
        raise TypeError("max() got an unexpected keyword argument %r" % next(iter(kwargs)))
    if not args:
        raise TypeError("max expected at least 1 argument, got 0")
    if len(args) == 1:
        _pa_items = _pa_list(args[0])
        if not _pa_items:
            if _pa_has_default:
                return _pa_default
            raise ValueError("max() arg is an empty sequence")
    else:
        if _pa_has_default:
            raise TypeError("Cannot specify a default for max() with multiple positional arguments")
        _pa_items = _pa_list(args)
    _pa_best = _pa_items[0]
    _pa_best_key = _pa_best if _pa_key is None else _pa_key(_pa_best)
    for _pa_item in _pa_iter(_pa_items[1:]):
        _pa_k = _pa_item if _pa_key is None else _pa_key(_pa_item)
        if _pa_k > _pa_best_key:
            _pa_best = _pa_item
            _pa_best_key = _pa_k
    return _pa_best


def _pa_sorted(iterable, *, key=None, reverse=False):
    _pa_items = _pa_list(iterable)

    def _pa_sort_key(_pa_value):
        return _pa_value if key is None else key(_pa_value)

    def _pa_merge(_pa_left, _pa_right):
        _pa_out = []
        _pa_i = 0
        _pa_j = 0
        while _pa_i < len(_pa_left) and _pa_j < len(_pa_right):
            if reverse:
                _pa_take_right = _pa_sort_key(_pa_right[_pa_j]) > _pa_sort_key(_pa_left[_pa_i])
            else:
                _pa_take_right = _pa_sort_key(_pa_right[_pa_j]) < _pa_sort_key(_pa_left[_pa_i])
            if _pa_take_right:
                _pa_out.append(_pa_right[_pa_j])
                _pa_j += 1
            else:
                _pa_out.append(_pa_left[_pa_i])
                _pa_i += 1
        while _pa_i < len(_pa_left):
            _pa_out.append(_pa_left[_pa_i])
            _pa_i += 1
        while _pa_j < len(_pa_right):
            _pa_out.append(_pa_right[_pa_j])
            _pa_j += 1
        return _pa_out

    def _pa_sort(_pa_seq):
        if len(_pa_seq) <= 1:
            return _pa_seq
        _pa_mid = len(_pa_seq) // 2
        return _pa_merge(_pa_sort(_pa_seq[:_pa_mid]), _pa_sort(_pa_seq[_pa_mid:]))

    return _pa_sort(_pa_items)


def _pa_join(separator, parts):
    _pa_collected = _pa_list(parts)
    _pa_result = ""
    _pa_first = True
    for _pa_piece in _pa_iter(_pa_collected):
        if not isinstance(_pa_piece, str):
            raise TypeError("sequence item: expected str instance, %s found" % type(_pa_piece).__name__)
        if _pa_first:
            _pa_result = _pa_result + _pa_piece
            _pa_first = False
        else:
            _pa_result = _pa_result + separator + _pa_piece
    return _pa_result
'''


def parse_function_spec(spec):
    if not spec or ":" not in spec:
        raise PorterError('expected a function as "path/to/file.py:function_name", got %r' % (spec,))
    file_part, func = spec.rsplit(":", 1)
    file_part = file_part.strip()
    func = func.strip()
    if not file_part or not func or not func.isidentifier():
        raise PorterError('expected a function as "path/to/file.py:function_name", got %r' % (spec,))
    return file_part, func


def _local_names(fn_node):
    """Every name that is local to this function scope (for builtin shadowing)."""
    names = set()

    def add_args(a):
        for arg in list(getattr(a, "posonlyargs", [])) + list(a.args) + list(a.kwonlyargs):
            names.add(arg.arg)
        if a.vararg:
            names.add(a.vararg.arg)
        if a.kwarg:
            names.add(a.kwarg.arg)

    add_args(fn_node.args)

    def walk(node):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.Name) and isinstance(child.ctx, (ast.Store, ast.Del)):
                names.add(child.id)
            elif isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                names.add(child.name)
                continue
            elif isinstance(child, ast.ClassDef):
                names.add(child.name)
                continue
            elif isinstance(child, ast.Lambda):
                continue
            elif isinstance(child, (ast.Import, ast.ImportFrom)):
                for alias in child.names:
                    names.add(alias.asname or alias.name.split(".")[0])
                continue
            elif isinstance(child, ast.ExceptHandler) and child.name:
                names.add(child.name)
            walk(child)

    for stmt in fn_node.body:
        walk(stmt)
    return names


def _is_helper_call(node, helper):
    return isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == helper


def _wrap_iter(expr):
    if _is_helper_call(expr, "_pa_iter"):
        return expr
    return ast.Call(func=ast.Name(id="_pa_iter", ctx=ast.Load()), args=[expr], keywords=[])


def _wrap_bool(expr):
    if _is_helper_call(expr, "_pa_bool"):
        return expr
    return ast.Call(func=ast.Name(id="_pa_bool", ctx=ast.Load()), args=[expr], keywords=[])


class _SlowTransformer(ast.NodeTransformer):
    def __init__(self, root_locals):
        self.scopes = [root_locals]
        self.changes = {
            "builtin_calls": 0,
            "iter_wraps": 0,
            "bool_wraps": 0,
            "join_rewrites": 0,
            "comprehensions": 0,
        }

    def _shadowed(self, name):
        return any(name in scope for scope in self.scopes)

    # -- nested scopes -----------------------------------------------------
    def visit_FunctionDef(self, node):
        if node.decorator_list:
            # keep the decorators, still slow the body
            pass
        self.scopes.append(_local_names(node))
        node.body = [self.visit(stmt) for stmt in node.body]
        self.scopes.pop()
        return node

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_ClassDef(self, node):
        return node

    # -- calls -------------------------------------------------------------
    def visit_Call(self, node):
        fn = node.func
        if isinstance(fn, ast.Name) and fn.id in BUILTIN_MAP and not self._shadowed(fn.id):
            node.func = ast.Name(id=BUILTIN_MAP[fn.id], ctx=ast.Load())
            self.changes["builtin_calls"] += 1
        elif (
            isinstance(fn, ast.Attribute)
            and fn.attr == "join"
            and isinstance(fn.value, ast.Constant)
            and isinstance(fn.value.value, str)
            and len(node.args) == 1
            and not node.keywords
        ):
            separator = fn.value
            parts = node.args[0]
            node.func = ast.Name(id="_pa_join", ctx=ast.Load())
            node.args = [separator, parts]
            self.changes["join_rewrites"] += 1
        return self.generic_visit(node)

    # -- loops and tests ---------------------------------------------------
    def visit_For(self, node):
        node.iter = _wrap_iter(node.iter)
        self.changes["iter_wraps"] += 1
        self.generic_visit(node)
        return node

    def _visit_comp(self, node):
        for gen in node.generators:
            gen.iter = _wrap_iter(gen.iter)
            self.changes["iter_wraps"] += 1
        self.changes["comprehensions"] += 1
        self.generic_visit(node)
        return node

    visit_ListComp = _visit_comp
    visit_SetComp = _visit_comp
    visit_DictComp = _visit_comp
    visit_GeneratorExp = _visit_comp

    def visit_If(self, node):
        node.test = _wrap_bool(node.test)
        self.changes["bool_wraps"] += 1
        self.generic_visit(node)
        return node

    def visit_While(self, node):
        node.test = _wrap_bool(node.test)
        self.changes["bool_wraps"] += 1
        self.generic_visit(node)
        return node

    def visit_IfExp(self, node):
        node.test = _wrap_bool(node.test)
        self.changes["bool_wraps"] += 1
        self.generic_visit(node)
        return node


def _find_top_function(tree, name):
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name:
            return node
    raise PorterError("no top-level function named %r in this file" % name)


def _table_global_refs(table, acc):
    try:
        symbols = table.get_symbols()
    except Exception:
        return
    for sym in symbols:
        try:
            if sym.is_referenced() and sym.is_global():
                acc.add(sym.get_name())
        except Exception:
            pass
    for child in table.get_children():
        _table_global_refs(child, acc)


def _find_child_table(top_table, name):
    for child in top_table.get_children():
        if child.get_type() == "function" and child.get_name() == name:
            return child
    return None


def _target_names(target):
    out = []

    def walk(t):
        if isinstance(t, ast.Name):
            out.append(t.id)
        elif isinstance(t, (ast.Tuple, ast.List)):
            for elt in t.elts:
                walk(elt)
        elif isinstance(t, ast.Starred):
            walk(t.value)

    walk(target)
    return out


def _top_bindings(stmt):
    if isinstance(stmt, ast.Import):
        return [a.asname or a.name.split(".")[0] for a in stmt.names]
    if isinstance(stmt, ast.ImportFrom):
        return [a.asname or a.name for a in stmt.names if a.name != "*"]
    if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return [stmt.name]
    if isinstance(stmt, ast.Assign):
        names = []
        for t in stmt.targets:
            names.extend(_target_names(t))
        return names
    if isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name):
        return [stmt.target.id]
    return []


def _free_names_of(nodes):
    """Names loaded in these nodes that are not bound inside them and not builtins."""
    free = set()
    scopes = [set()]

    def is_bound(name):
        return any(name in scope for scope in scopes)

    def visit(node):
        if node is None:
            return
        if isinstance(node, ast.Name):
            if isinstance(node.ctx, ast.Load):
                if node.id not in _BUILTIN_NAMES and not is_bound(node.id):
                    free.add(node.id)
            return
        if isinstance(node, ast.Lambda):
            for d in list(node.args.defaults) + [d for d in node.args.kw_defaults if d is not None]:
                visit(d)
            scopes.append(set())
            for a in list(node.args.posonlyargs) + list(node.args.args) + list(node.args.kwonlyargs):
                scopes[-1].add(a.arg)
            if node.args.vararg:
                scopes[-1].add(node.args.vararg.arg)
            if node.args.kwarg:
                scopes[-1].add(node.args.kwarg.arg)
            visit(node.body)
            scopes.pop()
            return
        if isinstance(node, (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)):
            scopes.append(set())
            for gen in node.generators:
                visit(gen.iter)
                for n in _target_names(gen.target):
                    scopes[-1].add(n)
                for cond in gen.ifs:
                    visit(cond)
            if isinstance(node, ast.DictComp):
                visit(node.key)
                visit(node.value)
            else:
                visit(node.elt)
            scopes.pop()
            return
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for d in node.decorator_list:
                visit(d)
            for d in list(node.args.defaults) + [d for d in node.args.kw_defaults if d is not None]:
                visit(d)
            scopes[-1].add(node.name)
            return
        if isinstance(node, ast.ClassDef):
            for d in list(node.decorator_list) + list(node.bases):
                visit(d)
            for kw in node.keywords:
                visit(kw.value)
            scopes[-1].add(node.name)
            return
        if isinstance(node, ast.NamedExpr):
            visit(node.value)
            scopes[0].add(node.target.id)
            return
        for child in ast.iter_child_nodes(node):
            visit(child)

    for n in nodes:
        visit(n)
    return free


def _deps_of_stmt(stmt, top_table):
    if isinstance(stmt, (ast.Import, ast.ImportFrom)):
        return set()
    if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
        table = _find_child_table(top_table, stmt.name)
        refs = set()
        if table is not None:
            _table_global_refs(table, refs)
        return {r for r in refs if r not in _BUILTIN_NAMES}
    if isinstance(stmt, ast.Assign):
        return {r for r in _free_names_of([stmt.value]) if r not in _BUILTIN_NAMES}
    if isinstance(stmt, ast.AnnAssign) and stmt.value is not None:
        return {r for r in _free_names_of([stmt.value]) if r not in _BUILTIN_NAMES}
    if isinstance(stmt, ast.ClassDef):
        return set()
    raise PorterError(
        "cannot copy dependency %r: it is bound by an unsupported top-level statement (%s, line %d)"
        % ("", type(stmt).__name__, stmt.lineno)
    )


def _collect_dependencies(source, module, target_func, top_table):
    try:
        stmt = _find_top_function(module, target_func)
    except PorterError:
        raise
    fn_table = _find_child_table(top_table, target_func)
    if fn_table is None:
        raise PorterError("cannot analyse the scope of %r" % target_func)
    refs = set()
    _table_global_refs(fn_table, refs)
    needed = {r for r in refs if r not in _BUILTIN_NAMES and r != target_func}

    mapping = {}
    for idx, top_stmt in enumerate(module.body):
        for nm in _top_bindings(top_stmt):
            mapping[nm] = (idx, top_stmt)

    selected = {}
    unresolved = set()
    done = set()
    work = list(needed)
    while work:
        nm = work.pop()
        if nm in done:
            continue
        done.add(nm)
        if nm not in mapping:
            unresolved.add(nm)
            continue
        idx, dep_stmt = mapping[nm]
        if idx in selected:
            continue
        if isinstance(dep_stmt, (ast.FunctionDef, ast.AsyncFunctionDef)) and dep_stmt is stmt:
            continue
        if isinstance(dep_stmt, (ast.Import, ast.ImportFrom, ast.FunctionDef, ast.AsyncFunctionDef, ast.Assign, ast.AnnAssign, ast.ClassDef)):
            try:
                deps = _deps_of_stmt(dep_stmt, top_table)
            except PorterError:
                raise PorterError(
                    "%r is defined inside an unsupported top-level statement (%s, line %d); port it manually"
                    % (nm, type(dep_stmt).__name__, dep_stmt.lineno)
                )
            selected[idx] = dep_stmt
            for dep in deps:
                if dep not in done:
                    work.append(dep)
        else:
            raise PorterError(
                "%r is defined inside an unsupported top-level statement (%s, line %d); port it manually"
                % (nm, type(dep_stmt).__name__, dep_stmt.lineno)
            )
    if unresolved:
        names = ", ".join(sorted(unresolved))
        raise PorterError(
            "the function uses module-level name(s) that python-anything cannot copy automatically: %s. "
            "Port this function manually (or pass --no-deps to ignore, not recommended)." % names
        )
    out = []
    for idx in sorted(selected):
        dep_stmt = selected[idx]
        seg = ast.get_source_segment(source, dep_stmt)
        if not seg:
            seg = ast.unparse(dep_stmt)
        out.append((dep_stmt.lineno, seg))
    out.sort(key=lambda pair: pair[0])
    return [seg for _ln, seg in out]


def _wrapper_source(name, impl_name, boundary, paranoid):
    lines = ["def %s(*args, **kwargs):" % name]
    if boundary:
        lines.append("    _pa_args = _pa_copy.deepcopy(args)")
        lines.append("    _pa_kwargs = _pa_copy.deepcopy(kwargs)")
    else:
        lines.append("    _pa_args = args")
        lines.append("    _pa_kwargs = kwargs")
    lines.append("    _pa_result = %s(*_pa_args, **_pa_kwargs)" % impl_name)
    if paranoid:
        lines.append("    _pa_check = %s(*_pa_copy.deepcopy(_pa_args), **_pa_copy.deepcopy(_pa_kwargs))" % impl_name)
        lines.append("    if _pa_check != _pa_result:")
        lines.append('        raise AssertionError("python-anything: paranoid double-check produced a different result")')
    if boundary:
        lines.append("    return _pa_copy.deepcopy(_pa_result)")
    else:
        lines.append("    return _pa_result")
    return "\n".join(lines)


def generate_slow_port(source, file_label, func_name, boundary=True, paranoid=False):
    """Return (port_source_text, stats) for source code text."""
    try:
        module = ast.parse(source, filename=file_label)
    except SyntaxError as exc:
        raise PorterError("cannot parse %s: line %s: %s" % (file_label, exc.lineno, exc.msg))
    fn_node = _find_top_function(module, func_name)
    if isinstance(fn_node, ast.AsyncFunctionDef):
        raise PorterError("async functions are not supported by the auto-porter; port it manually")
    if fn_node.decorator_list:
        raise PorterError("decorated functions are not supported by the auto-porter; port it manually")

    try:
        top_table = symtable.symtable(source, file_label, "exec")
    except SyntaxError as exc:
        raise PorterError("cannot analyse %s: %s" % (file_label, exc))
    deps = _collect_dependencies(source, module, func_name, top_table)

    impl_name = "_pa_impl_" + func_name
    root_locals = _local_names(fn_node)
    transformer = _SlowTransformer(root_locals)
    fn_node.name = impl_name
    fn_node.body = [transformer.visit(stmt) for stmt in fn_node.body]
    transformed = ast.unparse(fn_node)
    ast.fix_missing_locations(fn_node)

    header = [
        "# Generated by python-anything from %s:%s." % (file_label, func_name),
        "# A deliberately slower pure-Python port: C-speed builtins become loop-based",
        "# helpers, loop iterables go through a generator, tests go through a helper,",
        "# and the call boundary copies arguments and results like a bridge would.",
        "# boundary=%s paranoid=%s" % (boundary, paranoid),
    ]
    parts = ["\n".join(header), RUNTIME_PRELUDE.strip()]
    if deps:
        parts.append("# ---- module-level names copied unchanged from the original ----\n" + "\n\n".join(deps))
    parts.append("# ---- the ported implementation ----\n" + transformed)
    parts.append("# ---- the public entry point ----\n" + _wrapper_source(func_name, impl_name, boundary, paranoid))
    port_source = "\n\n\n".join(parts) + "\n"
    stats = dict(transformer.changes)
    stats["dependencies_copied"] = len(deps)
    stats["boundary"] = bool(boundary)
    stats["paranoid"] = bool(paranoid)
    return port_source, stats


def port_function(repo, function_spec, name=None, target=1.5, boundary=True, paranoid=False, force=False):
    repo = os.path.abspath(repo)
    if not os.path.isdir(repo):
        raise PorterError("repository directory does not exist: %s" % repo)
    file_part, func_name = parse_function_spec(function_spec)
    abs_file = file_part if os.path.isabs(file_part) else os.path.normpath(os.path.join(repo, file_part))
    if not os.path.isfile(abs_file):
        raise PorterError("source file not found: %s" % abs_file)
    rel_file = relpath_posix(abs_file, repo)
    try:
        with open(abs_file, "r", encoding="utf-8") as fh:
            source = fh.read()
    except OSError as exc:
        raise PorterError("cannot read %s: %s" % (abs_file, exc))
    port_source, stats = generate_slow_port(source, rel_file, func_name, boundary=boundary, paranoid=paranoid)

    ws_name = name or func_name
    ws_dir = os.path.join(repo, ".python-anything", sanitize_name(ws_name))
    existed = os.path.isdir(ws_dir) and os.path.isfile(os.path.join(ws_dir, "port.json"))
    if existed and not force:
        raise PorterError(
            "workspace %s already exists; pass --force to overwrite it" % relpath_posix(ws_dir, repo)
        )

    from .util import atomic_write_text

    original_spec = {"kind": "python", "file": rel_file, "callable": func_name}
    ws = create_workspace(
        repo,
        ws_name,
        original_spec,
        func_name,
        port_file="port.py",
        target=target,
        extra={"generator": "python-anything port", "generator_stats": stats},
    )
    atomic_write_text(os.path.join(ws["_dir"], "port.py"), port_source)
    return ws, stats, port_source
