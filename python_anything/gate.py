"""Gate: the port loads, is independent, matches behaviour, and is measurably slower."""
from __future__ import annotations

import ast
import os
import textwrap

from .adapter import load_port
from .bench import run_bench
from .diffcmd import run_diff
from .fuzz import fuzz_summary, run_fuzz
from .gate_state import changed_files, snapshot
from .util import STYLE, human_time, write_json
from .workspace import append_log, gate_path, port_source_path, utcnow_iso

BANNED_MODULES = {
    "ctypes": "calls native code through ctypes",
    "cffi": "calls native code through cffi",
    "subprocess": "starts external processes instead of porting",
    "cython": "uses compiled Cython",
    "numba": "compiles to native code with numba",
    "numpy": "uses the native extension numpy instead of pure Python",
    "scipy": "uses the native extension scipy instead of pure Python",
    "torch": "uses the native extension torch instead of pure Python",
    "jax": "uses the native extension jax instead of pure Python",
    "cupy": "uses the native extension cupy instead of pure Python",
    "pybind11": "uses native bindings through pybind11",
    "llvmlite": "compiles native code through llvmlite",
    "importlib": "loads code dynamically instead of importing it directly",
}

OS_EXEC_ATTRS = {
    "system", "popen", "execl", "execle", "execlp", "execlpe", "execv", "execve", "execvp", "execvpe",
    "spawnl", "spawnle", "spawnlp", "spawnlpe", "spawnv", "spawnve", "spawnvp", "spawnvpe", "startfile",
}


def _original_module_roots(original_spec):
    if original_spec.get("kind", "python") != "python":
        return []
    roots = []
    if original_spec.get("module"):
        roots.append(str(original_spec["module"]).split(".")[0])
    if original_spec.get("file"):
        stem = os.path.splitext(os.path.basename(str(original_spec["file"])))[0]
        if stem and stem != "__init__":
            roots.append(stem)
    return sorted(set(roots))


def static_port_check(ws):
    """Inspect the port's source for shortcuts a Python port must not take."""
    path = port_source_path(ws)
    violations = []
    if not os.path.isfile(path):
        return ["port source not found: %s" % path]
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            text = fh.read()
    except OSError as exc:
        return ["cannot read port source: %s" % exc]
    try:
        tree = ast.parse(text, filename=path)
    except SyntaxError as exc:
        return ["port source has a syntax error at line %s: %s" % (exc.lineno, exc.msg)]

    original_roots = _original_module_roots(ws.get("original") or {})
    time_aliases, os_aliases, sleep_names, exec_names = set(), set(), set(), set()

    def add(msg):
        if msg not in violations:
            violations.append(msg)

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root = alias.name.split(".")[0]
                local = alias.asname or root
                if root in BANNED_MODULES:
                    add("imports %s: %s" % (root, BANNED_MODULES[root]))
                if root == "time":
                    time_aliases.add(local)
                if root == "os":
                    os_aliases.add(local)
                if root in original_roots:
                    add("imports the original module %r" % alias.name)
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            root = mod.split(".")[0]
            if root in BANNED_MODULES:
                add("imports %s: %s" % (root, BANNED_MODULES[root]))
            if root in original_roots:
                add("imports the original module %r" % mod)
            for alias in node.names:
                local = alias.asname or alias.name
                if mod == "time" and alias.name == "sleep":
                    sleep_names.add(local)
                if root == "time" and alias.name == "sleep":
                    sleep_names.add(local)
                if root == "os" and alias.name in OS_EXEC_ATTRS:
                    exec_names.add(local)

    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        fn = node.func
        if isinstance(fn, ast.Attribute) and isinstance(fn.value, ast.Name):
            base = fn.value.id
            if base in time_aliases and fn.attr == "sleep":
                add("calls time.sleep(...) to fake slowness")
            if base in os_aliases and fn.attr in OS_EXEC_ATTRS:
                add("starts external commands through os.%s(...)" % fn.attr)
            if base in os_aliases and fn.attr in ("fork", "posix_spawn", "posix_spawnp"):
                add("starts external processes through os.%s(...)" % fn.attr)
        elif isinstance(fn, ast.Name):
            if fn.id in sleep_names:
                add("calls sleep(...) to fake slowness")
            if fn.id in exec_names:
                add("starts external commands through %s(...)" % fn.id)
    return violations


def _finish(ws, report):
    current = snapshot(ws)
    changes = changed_files(report["files"], current)
    if report.get("fuzz", {}).get("saved") and "cases.jsonl" in changes:
        # The gate itself persisted new regression cases on a failed check.
        changes.remove("cases.jsonl")
        report["files"]["cases.jsonl"] = current["cases.jsonl"]
    if changes:
        report["checks"].append({"name": "workspace unchanged", "ok": False,
                                 "detail": "changed during gate: " + ", ".join(changes)})
    report["verdict"] = "passed" if all(c["ok"] for c in report["checks"]) and report["checks"] else "failed"
    write_json(gate_path(ws), report)
    append_log(
        ws,
        "gate",
        verdict=report["verdict"],
        slowdown=round(report.get("slowdown", 0.0), 4) if report.get("slowdown") is not None else None,
        target=report.get("target_slowdown"),
    )
    return report


def run_gate(ws, fuzz_count=16, seed=None, min_time=0.2, error_match="type", target=None, ignore_stdout=False,
             trials=5, float_tol=1e-9):
    comparison = {"error_match": error_match, "ignore_stdout": ignore_stdout, "float_tol": float_tol}
    target = float(target if target is not None else ws.get("target_slowdown", 1.5))
    checks = []
    report = {
        "version": 2,
        "files": snapshot(ws),
        "checked_at": utcnow_iso(),
        "workspace": ws.get("name"),
        "verdict": "failed",
        "target_slowdown": target,
        "checks": checks,
        "comparison": comparison,
        "fuzz_count": fuzz_count,
        "min_time": min_time,
        "trials": trials,
    }

    # 1. the port loads
    port_tgt = None
    load_err = None
    try:
        src_path = port_source_path(ws)
        port_tgt = load_port(ws)
        rel = os.path.relpath(src_path, ws["_dir"]).replace(os.sep, "/")
        checks.append({"name": "port loads", "ok": True, "detail": rel})
    except Exception as exc:  # noqa: BLE001
        load_err = "%s: %s" % (type(exc).__name__, exc)
        checks.append({"name": "port loads", "ok": False, "detail": load_err})
    finally:
        if port_tgt is not None:
            port_tgt.close()
    if load_err:
        for name in ("independent port", "behavior (recorded)", "behavior (fresh inputs)", "slowdown"):
            checks.append({"name": name, "ok": False, "detail": "not evaluated: the port failed to load"})
        return _finish(ws, report)

    # 2. independence / no cheating
    violations = static_port_check(ws)
    independent = not violations
    checks.append(
        {
            "name": "independent port",
            "ok": independent,
            "detail": "no native code, external processes, sleep or calls back to the original"
            if independent
            else "; ".join(violations),
        }
    )

    # 3. recorded behaviour
    try:
        diff = run_diff(ws, **comparison)
        ok = diff["total"] > 0 and diff["matched"] == diff["total"]
        detail = "%d/%d cases match" % (diff["matched"], diff["total"])
        if not ok and diff["mismatches"]:
            first = diff["mismatches"][0]
            detail += " — first difference: %s %s" % (first["id"], first["lines"][0])
        checks.append({"name": "behavior (recorded)", "ok": ok, "detail": detail})
        report["recorded"] = {"total": diff["total"], "matched": diff["matched"]}
    except Exception as exc:  # noqa: BLE001
        checks.append({"name": "behavior (recorded)", "ok": False, "detail": "%s: %s" % (type(exc).__name__, exc)})

    # 4. fresh inputs
    if fuzz_count and fuzz_count > 0:
        try:
            fz = run_fuzz(ws, count=fuzz_count, seed=seed, save_failures=True, **comparison)
            ok = fz["count"] > 0 and fz["matched"] == fz["count"]
            detail = fuzz_summary(fz)
            if not ok:
                if fz["mismatches"]:
                    first = fz["mismatches"][0]
                    detail += " — first difference: %s %s" % (first["id"], first["lines"][0])
                if fz.get("saved"):
                    detail += "; failing inputs appended to cases.jsonl"
            checks.append({"name": "behavior (fresh inputs)", "ok": ok, "detail": detail})
            report["fuzz"] = {k: fz[k] for k in ("count", "fresh", "matched", "seed", "saved")}
        except Exception as exc:  # noqa: BLE001
            checks.append({"name": "behavior (fresh inputs)", "ok": False, "detail": "%s: %s" % (type(exc).__name__, exc)})

    # 5. slowdown
    if not independent:
        checks.append({"name": "slowdown", "ok": False, "detail": "not evaluated: the port failed the independence check"})
    else:
        try:
            bench = run_bench(ws, target=target, min_time=min_time, trials=trials)
            ok = bench["met"]
            orig_c = human_time(bench["original_call_s"])
            port_c = human_time(bench["port_call_s"])
            if ok:
                detail = "%.2fx >= %.2fx (port %s vs original %s per call)" % (bench["slowdown"], target, port_c, orig_c)
            else:
                detail = "%.2fx is below target %.2fx (port %s vs original %s per call)" % (bench["slowdown"], target, port_c, orig_c)
            if bench["port_unexpected_errors"]:
                detail += "; port raised on %d recorded case(s) where the original returned" % bench["port_unexpected_errors"]
            checks.append({"name": "slowdown", "ok": ok, "detail": detail})
            report["bench"] = bench
            report["slowdown"] = bench["slowdown"]
        except Exception as exc:  # noqa: BLE001
            checks.append({"name": "slowdown", "ok": False, "detail": "%s: %s" % (type(exc).__name__, exc)})
    return _finish(ws, report)


def render_gate(report):
    st = STYLE
    name = report.get("workspace") or "port"
    passed = report.get("verdict") == "passed"
    lines = []
    if passed:
        lines.append(st.green(st.bold("Gate PASSED")) + " — " + name)
    else:
        lines.append(st.red(st.bold("Gate FAILED")) + " — " + name)
    for check in report.get("checks", []):
        mark = st.green("ok  ") if check["ok"] else st.red("FAIL")
        prefix = "  %s  %-24s " % (mark, check["name"])
        detail = str(check.get("detail", ""))
        indent = " " * (len(prefix))
        wrapped = textwrap.wrap(detail, width=max(40, 104 - len(prefix))) or [""]
        lines.append(prefix + wrapped[0])
        for extra in wrapped[1:]:
            lines.append(indent + extra)
    if passed:
        lines.append("")
        lines.append(
            st.dim("Note: passing covers only the inputs checked under the selected comparison settings.")
        )
    return "\n".join(lines)
