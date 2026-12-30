"""Command line interface for python-anything."""
from __future__ import annotations

import argparse
import math
import os
import platform
import shutil
import subprocess
import sys

from . import VERSION
from . import analyzer
from . import bench as bench_mod
from . import diffcmd
from . import fuzz as fuzz_mod
from . import gate as gate_mod
from . import go as go_mod
from . import porter
from . import record as record_mod
from . import report as report_mod
from . import selftest as selftest_mod
from . import workspace
from .adapter import AdapterError
from .gate_state import saved_gate
from .inputs import parse_params_spec
from .profiling import WorkloadError
from .scanner import scan_repo
from .util import STYLE, atomic_write_text, display_rel, dump_json, ensure_utf8_stdio, set_style
from .worthit import analyze_workload, render_worthit

DEFAULT_SEED = 20240101


def _workload(args):
    items = list(getattr(args, "workload", None) or [])
    if items and items[0] == "--":
        items = items[1:]
    return items


def _require_workload(args, example):
    wl = _workload(args)
    if not wl:
        raise ValueError("no workload command given. Put it after --, for example: %s" % example)
    return wl


def _maybe_json(args, data, text_renderer):
    if getattr(args, "json", False):
        print(dump_json(data))
    else:
        print(text_renderer(data) if callable(text_renderer) else text_renderer)


# ---------------------------------------------------------------------------
# handlers
# ---------------------------------------------------------------------------


def cmd_analyze(args):
    scan = scan_repo(args.repo)
    risks = analyzer.collect_risks(scan)
    if args.json:
        data = scan.to_dict()
        data["total_units"] = len(scan.units)
        data["risks"] = risks
        data["units"] = [u.to_dict() for u in scan.units[: args.top]]
        print(dump_json(data))
    else:
        print(analyzer.render_analysis(scan, top=args.top))
        if risks:
            pass
    return 0


def cmd_worth_it(args):
    wl = _require_workload(args, "python-anything worth-it . -- python bench.py")
    result = analyze_workload(args.repo, wl, target=args.target, profile=not args.no_profile)
    if args.json:
        print(dump_json(result))
    else:
        print(render_worthit(result), end="")
    return 0


def _run_pipeline(ws, args, say):
    rec = record_mod.record(ws, count=args.count, seed=args.seed)
    say("")
    say(record_mod.render_record(rec))
    say("")
    d = diffcmd.run_diff(ws, **_comparison(args))
    say(diffcmd.render_diff(d, error_match=args.error_match))
    say("")
    try:
        b = bench_mod.run_bench(ws, target=args.target, min_time=args.min_time, trials=args.trials)
        say(bench_mod.render_bench(ws, b))
    except bench_mod.BenchError as exc:
        say(STYLE.red("bench: ") + str(exc))
    say("")
    g = gate_mod.run_gate(
        ws,
        fuzz_count=args.fuzz,
        seed=args.seed,
        min_time=args.min_time,
        target=args.target,
        trials=args.trials,
        **_comparison(args),
    )
    say(gate_mod.render_gate(g))
    rpath = report_mod.write_report(ws)
    say("")
    say(STYLE.bold("Report written: ") + rpath)
    return 0 if g["verdict"] == "passed" else 1


def cmd_port(args):
    ws, stats, _src = porter.port_function(
        args.repo,
        args.function,
        name=args.name,
        target=args.target,
        boundary=not args.no_boundary,
        paranoid=args.paranoid,
        force=args.force,
    )
    rel = display_rel(ws["_dir"])
    print(STYLE.bold("Rewrote %s into a slower Python port" % args.function))
    print("  workspace:  %s" % rel)
    print(
        "  rewrite:    %d builtin call(s), %d loop/comprehension iterable(s), %d test(s), %d join(s); "
        "%d module-level dependency(ies) copied; boundary=%s paranoid=%s"
        % (
            stats["builtin_calls"],
            stats["iter_wraps"],
            stats["bool_wraps"],
            stats["join_rewrites"],
            stats["dependencies_copied"],
            stats["boundary"],
            stats["paranoid"],
        )
    )
    print("  port file:  %s" % os.path.join(rel, "port.py"))
    if args.no_run:
        print("")
        print("Next:")
        print("  python-anything record %s" % rel)
        print("  python-anything diff   %s" % rel)
        print("  python-anything bench  %s" % rel)
        print("  python-anything gate   %s" % rel)
        print("  python-anything report %s" % rel)
        return 0
    print("")
    return _run_pipeline(ws, args, lambda text: print(text) if text else None)


STUB_TEMPLATE = '''"""Python port of {original}.

Keep observable behaviour identical (results, exceptions, stdout, argument
mutations), stay independent from the original, and make it slower than the
original implementation on the recorded cases.
"""


def {callable_name}(*args, **kwargs):
    raise NotImplementedError("port {callable_name} to pure Python here")
'''


def cmd_init(args):
    repo = os.path.abspath(args.repo)
    if not os.path.isdir(repo):
        raise ValueError("repository directory does not exist: %s" % repo)
    given = sum(1 for x in (args.function, args.module, args.command) if x)
    if given != 1:
        raise ValueError("give exactly one of --function, --module or --command")
    if args.function:
        if ":" not in args.function:
            raise ValueError('--function expects "path/to/file.py:function_name"')
        file_part, callable_name = args.function.rsplit(":", 1)
        abs_file = file_part if os.path.isabs(file_part) else os.path.normpath(os.path.join(repo, file_part))
        if not os.path.isfile(abs_file):
            raise ValueError("source file not found in repository: %s" % file_part)
        rel_file = os.path.relpath(abs_file, repo).replace(os.sep, "/")
        original = {"kind": "python", "file": rel_file, "callable": callable_name}
        describe = "python %s:%s" % (rel_file, callable_name)
    elif args.module:
        if ":" not in args.module:
            raise ValueError('--module expects "package.module:function_name"')
        mod, callable_name = args.module.rsplit(":", 1)
        original = {"kind": "python", "module": mod, "callable": callable_name}
        describe = "python module %s:%s" % (mod, callable_name)
    else:
        original = {"kind": "command", "command": args.command}
        callable_name = args.callable or "main"
        describe = "command adapter: %s" % args.command
    if not callable_name.isidentifier():
        raise ValueError("callable name %r is not a valid Python identifier" % callable_name)
    params = parse_params_spec(args.params) if args.params else None
    name = args.name or callable_name
    ws_dir = os.path.join(workspace.workspaces_root(repo), workspace.sanitize_name(name))
    if workspace.is_ws_dir(ws_dir) and not args.force:
        raise workspace.WorkspaceError(
            "workspace %s already exists; pass --force to overwrite it"
            % os.path.relpath(ws_dir, repo).replace(os.sep, "/")
        )
    ws = workspace.create_workspace(repo, name, original, callable_name, target=args.target, params=params)
    stub_path = workspace.ws_path(ws, "port.py")
    if not os.path.isfile(stub_path) or args.force:
        atomic_write_text(stub_path, STUB_TEMPLATE.format(original=describe, callable_name=callable_name))
    rel = display_rel(ws["_dir"])
    print(STYLE.bold("Created workspace %s" % rel))
    print("  original:  %s" % describe)
    print("  port:      %s (function %s)" % (os.path.join(rel, "port.py"), callable_name))
    if params:
        print("  params:    %s" % ", ".join("%s:%s" % (p["name"], p["kind"]) for p in params))
    print("")
    print("Next:")
    print("  1. Port %s to pure Python in %s, slower than the original." % (callable_name, os.path.join(rel, "port.py")))
    print("  2. python-anything record %s" % rel)
    print("  3. python-anything diff   %s" % rel)
    print("  4. python-anything bench  %s" % rel)
    print("  5. python-anything gate   %s" % rel)
    return 0


def cmd_record(args):
    ws = workspace.resolve_ws(args.target, args.name)
    inputs = os.path.abspath(args.inputs) if args.inputs else None
    summary = record_mod.record(ws, count=args.count, seed=args.seed, inputs_path=inputs)
    if args.json:
        print(dump_json(summary))
    else:
        print(record_mod.render_record(summary))
    return 0


def cmd_diff(args):
    ws = workspace.resolve_ws(args.target, args.name)
    result = diffcmd.run_diff(ws, **_comparison(args))
    if args.json:
        print(dump_json(result))
    else:
        print(diffcmd.render_diff(result, max_show=args.max, ws=ws, error_match=args.error_match))
    return 0 if not result["mismatches"] else 1


def cmd_bench(args):
    ws = workspace.resolve_ws(args.target, args.name)
    result = bench_mod.run_bench(
        ws, target=args.target_slowdown, min_time=args.min_time, max_time=args.max_time, trials=args.trials, loops=args.loops
    )
    if args.json:
        print(dump_json(result))
    else:
        print(bench_mod.render_bench(ws, result))
    return 0 if result["met"] else 1


def cmd_fuzz(args):
    ws = workspace.resolve_ws(args.target, args.name)
    result = fuzz_mod.run_fuzz(
        ws,
        count=args.count,
        seed=args.seed,
        save_failures=args.save,
        **_comparison(args),
    )
    if args.json:
        payload = dict(result)
        payload["mismatches"] = [dict(m, case=None) for m in result["mismatches"]]
        print(dump_json(payload))
    else:
        print(fuzz_mod.render_fuzz(result))
    return 0 if not result["mismatches"] else 1


def cmd_gate(args):
    ws = workspace.resolve_ws(args.target, args.name)
    report = gate_mod.run_gate(
        ws,
        fuzz_count=args.fuzz,
        seed=args.seed,
        min_time=args.min_time,
        target=args.target_slowdown,
        trials=args.trials,
        **_comparison(args),
    )
    if args.json:
        print(dump_json(report))
    else:
        print(gate_mod.render_gate(report))
    return 0 if report["verdict"] == "passed" else 1


def cmd_report(args):
    ws = workspace.resolve_ws(args.target, args.name)
    status = 0
    if args.gate:
        report = gate_mod.run_gate(
            ws, fuzz_count=args.fuzz, seed=args.seed, min_time=args.min_time, **_comparison(args)
        )
        status = 0 if report["verdict"] == "passed" else 1
        print(gate_mod.render_gate(report))
        print("")
    path = report_mod.write_report(ws)
    print(STYLE.bold("Report written: ") + path)
    state, _, changed = saved_gate(ws)
    if state != "not gated":
        print("Latest gate verdict: %s" % state.upper())
    if changed:
        print("Changed since gate: %s. Run gate again." % ", ".join(changed))
    return status


def cmd_list(args):
    repo = os.path.abspath(args.repo)
    if not os.path.isdir(repo):
        raise ValueError("no such directory: %s" % repo)
    rows = []
    for ws in workspace.list_workspaces(repo):
        status, previous, changed = saved_gate(ws)
        current = status in ("passed", "failed")
        target = ws.get("target_slowdown")
        rows.append(
            {
                "name": ws.get("name"),
                "original": _describe_spec(ws.get("original") or {}),
                "target_slowdown": previous.get("target_slowdown", target) if current else target,
                "gate": status,
                "slowdown": previous.get("slowdown") if current else None,
                "last_verdict": previous.get("verdict") if previous else None,
                "changed_files": changed,
                "workspace": os.path.relpath(ws["_dir"], repo).replace(os.sep, "/"),
            }
        )
    if args.json:
        print(dump_json({"repo": repo, "workspaces": rows}))
        return 0
    if not rows:
        print("No port workspaces in %s — create one with 'python-anything port' or 'python-anything init'." % repo)
        return 0
    st = STYLE
    print(st.bold("Port workspaces in %s" % repo))
    print("")
    print("  %-22s %-30s %-10s %-10s %s" % ("name", "original", "gate", "slowdown", "target"))
    for r in rows:
        slow = "%.2fx" % r["slowdown"] if r["slowdown"] is not None else "-"
        gate_status = r["gate"]
        if gate_status == "passed":
            gate_status = st.green("passed")
        elif gate_status in ("stale", "unverified"):
            gate_status = st.yellow(gate_status)
        elif gate_status == "failed":
            gate_status = st.red("failed")
        print(
            "  %-22s %-30s %-10s %-10s %s"
            % (
                _fit(r["name"], 22),
                _fit(r["original"], 30),
                gate_status,
                slow,
                "%.2fx" % float(r["target_slowdown"] or 1.5),
            )
        )
        if r["changed_files"]:
            print("    Changed since gate: " + ", ".join(r["changed_files"]))
    return 0


def _fit(text, width):
    text = str(text)
    return text if len(text) <= width else text[: width - 3] + "..."


def _describe_spec(spec):
    kind = spec.get("kind", "python")
    if kind == "command":
        cmd = spec.get("command")
        if isinstance(cmd, (list, tuple)):
            cmd = " ".join(str(c) for c in cmd)
        return "cmd: %s" % cmd
    if spec.get("module"):
        return "%s:%s" % (spec["module"], spec.get("callable", "main"))
    return "%s:%s" % (spec.get("file"), spec.get("callable", "main"))


def cmd_go(args):
    wl = _require_workload(args, "python-anything go . -- python bench.py")
    result = go_mod.run_go(
        args.repo,
        wl,
        profile_target=args.profile_target,
        slowness_target=args.slowness_target,
        agent_cmd=args.agent_cmd,
        profile=not args.no_profile,
    )
    if args.json:
        print(
            dump_json(
                {
                    "task_path": result["task_path"],
                    "analysis": result["analysis"],
                    "agent_returncode": result["agent_returncode"],
                }
            )
        )
    else:
        print(go_mod.render_go(result))
    if result.get("agent_returncode") not in (None, 0):
        return result["agent_returncode"]
    return 0


def cmd_doctor(args):
    checks = []

    def add(name, ok, detail, optional=False):
        checks.append({"name": name, "ok": bool(ok), "detail": detail, "optional": optional})

    version_ok = sys.version_info >= (3, 9)
    add("Python", version_ok, "%s at %s (python-anything needs >= 3.9)" % (platform.python_version(), sys.executable))
    try:
        import cProfile  # noqa: F401
        import pstats  # noqa: F401

        add("Profiler", True, "cProfile is built in: Python workloads can be profiled automatically")
    except Exception as exc:  # noqa: BLE001
        add("Profiler", False, "cProfile unavailable: %s" % exc)
    node = shutil.which("node") or shutil.which("nodejs")
    if node:
        try:
            ver = subprocess.run([node, "--version"], capture_output=True, text=True, timeout=10).stdout.strip()
        except Exception:  # noqa: BLE001
            ver = "unknown version"
        add("Node.js", True, "%s at %s: node --cpu-prof is available" % (ver, node))
    else:
        add("Node.js", False, "not found — optional; needed only to profile Node.js workloads", optional=True)
    git = shutil.which("git")
    add("git", bool(git), git or "not found — optional", optional=True)
    add("Terminal", True, "encoding %s, colors %s" % (getattr(sys.stdout, "encoding", "?"), "on" if STYLE.enabled else "off"))
    overall = all(c["ok"] or c["optional"] for c in checks)
    payload = {"ok": overall, "version": VERSION, "platform": platform.platform(), "checks": checks}
    if args.json:
        print(dump_json(payload))
        return 0 if overall else 1
    st = STYLE
    print(st.bold("python-anything %s — doctor" % VERSION))
    print("")
    for c in checks:
        if c["ok"]:
            mark = st.green("ok")
        elif c["optional"]:
            mark = st.yellow("--")
        else:
            mark = st.red("FAIL")
        print("  %-4s  %-10s %s" % (mark, c["name"], c["detail"]))
    print("")
    if overall:
        print("Ready. Try: python-anything analyze .")
    else:
        print(st.red("Missing a required tool; see FAIL above."))
    return 0 if overall else 1


def cmd_selftest(args):
    result = selftest_mod.run_selftest()
    if args.json:
        print(dump_json(result))
    else:
        print(selftest_mod.render_selftest(result))
    return 0 if result["ok"] else 1


# ---------------------------------------------------------------------------
# parser
# ---------------------------------------------------------------------------


def _float_tol(text):
    value = float(text)
    if not math.isfinite(value) or value < 0:
        raise argparse.ArgumentTypeError("tolerance must be finite and non-negative")
    return value


def _fuzz_count(text):
    value = int(text)
    if value < 0:
        raise argparse.ArgumentTypeError("fuzz count must be non-negative (0 disables fuzzing)")
    return value


def _comparison(args):
    return {"error_match": args.error_match, "ignore_stdout": args.ignore_stdout, "float_tol": args.float_tol}


def build_parser():
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--no-color", action="store_true", help="disable ANSI colors")

    comparison = argparse.ArgumentParser(add_help=False)
    comparison.add_argument("--error-match", choices=["type", "exact"], default="type",
                            help="compare exception type only, or type and message")
    comparison.add_argument("--ignore-stdout", action="store_true", help="do not compare captured stdout")
    comparison.add_argument("--float-tol", type=_float_tol, default=1e-9,
                            help="relative and absolute float tolerance (default 1e-9, 0 for exact)")

    parser = argparse.ArgumentParser(
        prog="python-anything",
        description="Port any project to Python. Make it slower.",
        parents=[common],
    )
    parser.add_argument("--version", action="version", version="python-anything " + VERSION)
    sub = parser.add_subparsers(dest="command", metavar="<command>")

    p = sub.add_parser("analyze", parents=[common], help="ranked migration plan: candidate units, risks, dependencies")
    p.add_argument("repo")
    p.add_argument("--top", type=int, default=25, help="show the top N units (default 25)")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_analyze)

    p = sub.add_parser("worth-it", parents=[common], help="would porting make the whole run slower? Profiles one workload")
    p.add_argument("repo")
    p.add_argument("--target", type=float, default=1.3, help="desired whole-run slowdown (default 1.30x)")
    p.add_argument("--no-profile", action="store_true", help="measure wall time only, skip the profiler")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_worth_it)

    p = sub.add_parser("port", parents=[common, comparison], help="auto-rewrite a Python function into a slower, equivalent Python port")
    p.add_argument("repo")
    p.add_argument("--function", required=True, help='target function as "path/to/file.py:function_name"')
    p.add_argument("--name", default=None, help="workspace name (default: function name)")
    p.add_argument("--target", type=float, default=1.5, help="required slowdown (default 1.50x)")
    p.add_argument("--no-boundary", action="store_true", help="do not deep-copy arguments and result at the call boundary")
    p.add_argument("--paranoid", action="store_true", help="run the implementation twice per call and compare (pure functions only)")
    p.add_argument("--force", action="store_true", help="overwrite an existing workspace of the same name")
    p.add_argument("--no-run", action="store_true", help="only write the port; do not record/diff/bench/gate now")
    p.add_argument("--count", type=int, default=24, help="recorded cases when the pipeline runs (default 24)")
    p.add_argument("--seed", type=int, default=DEFAULT_SEED, help="seed for generated inputs")
    p.add_argument("--fuzz", type=_fuzz_count, default=16, help="fresh inputs in the gate (default 16; 0 disables)")
    p.add_argument("--min-time", type=float, default=0.2, help="minimum timed seconds per benchmark trial (default 0.2)")
    p.add_argument("--trials", type=int, default=5, help="benchmark trials (default 5)")
    p.set_defaults(func=cmd_port)

    p = sub.add_parser("init", parents=[common], help="create a port workspace by hand (any language via --command)")
    p.add_argument("repo")
    p.add_argument("--function", default=None, help='python file function: "path/file.py:function_name"')
    p.add_argument("--module", default=None, help='python module function: "package.module:function_name"')
    p.add_argument("--command", default=None, help='command adapter: "node bridge.js fn" (JSON lines protocol)')
    p.add_argument("--callable", default=None, help="port callable name for --command (default: main)")
    p.add_argument("--params", default=None, help='input spec for --command: "text:str,n:int"')
    p.add_argument("--name", default=None, help="workspace name (default: callable name)")
    p.add_argument("--target", type=float, default=1.5, help="required slowdown (default 1.50x)")
    p.add_argument("--force", action="store_true", help="overwrite an existing workspace")
    p.set_defaults(func=cmd_init)

    p = sub.add_parser("record", parents=[common], help="record what the original returns, raises, prints and mutates")
    p.add_argument("target", nargs="?", default=".")
    p.add_argument("--name", default=None, help="workspace name when target is a repository")
    p.add_argument("--count", type=int, default=24, help="number of generated inputs (default 24)")
    p.add_argument("--seed", type=int, default=DEFAULT_SEED, help="seed for generated inputs")
    p.add_argument("--inputs", default=None, help="JSONL file of explicit inputs")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_record)

    p = sub.add_parser("diff", parents=[common, comparison], help="replay recorded cases against the port and show differences")
    p.add_argument("target", nargs="?", default=".")
    p.add_argument("--name", default=None)
    p.add_argument("--max", type=int, default=10, help="show at most N mismatching cases (default 10)")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_diff)

    p = sub.add_parser("bench", parents=[common], help="time original vs port on the recorded cases (bigger slowdown is better)")
    p.add_argument("target", nargs="?", default=".")
    p.add_argument("--name", default=None)
    p.add_argument("--target-slowdown", type=float, default=None, help="override the workspace target slowdown")
    p.add_argument("--min-time", type=float, default=0.2, help="minimum timed seconds per trial (default 0.2)")
    p.add_argument("--max-time", type=float, default=8.0, help="cap on seconds per pass when auto-picking loops (default 8)")
    p.add_argument("--trials", type=int, default=5, help="trials per side (default 5)")
    p.add_argument("--loops", type=int, default=None, help="explicit loops per trial (skip automatic calibration)")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_bench)

    p = sub.add_parser("fuzz", parents=[common, comparison], help="fresh random inputs through original and port")
    p.add_argument("target", nargs="?", default=".")
    p.add_argument("--name", default=None)
    p.add_argument("--count", type=int, default=32, help="number of fresh inputs (default 32)")
    p.add_argument("--seed", type=int, default=None, help="seed (default: random; printed for reproduction)")
    p.add_argument("--save", action="store_true", help="append mismatching inputs to cases.jsonl")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_fuzz)

    p = sub.add_parser("gate", parents=[common, comparison], help="check independence, behaviour, fresh inputs and slowdown; writes gate.json")
    p.add_argument("target", nargs="?", default=".")
    p.add_argument("--name", default=None)
    p.add_argument("--fuzz", type=_fuzz_count, default=16, help="fresh inputs to try (default 16; 0 disables)")
    p.add_argument("--seed", type=int, default=None, help="seed for fresh inputs (default: random)")
    p.add_argument("--min-time", type=float, default=0.2, help="minimum timed seconds per benchmark trial")
    p.add_argument("--trials", type=int, default=5, help="benchmark trials")
    p.add_argument("--target-slowdown", type=float, default=None, help="override the workspace target slowdown")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_gate)

    p = sub.add_parser("report", parents=[common, comparison], help="write REPORT.md from recorded cases and the last gate result")
    p.add_argument("target", nargs="?", default=".")
    p.add_argument("--name", default=None)
    p.add_argument("--gate", action="store_true", help="run the gate again before writing the report")
    p.add_argument("--fuzz", type=_fuzz_count, default=16)
    p.add_argument("--seed", type=int, default=None)
    p.add_argument("--min-time", type=float, default=0.2)
    p.set_defaults(func=cmd_report)

    p = sub.add_parser("list", parents=[common], help="list the port workspaces of a repository with their last gate verdict")
    p.add_argument("repo", nargs="?", default=".")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_list)

    p = sub.add_parser("go", parents=[common], help="profile a workload and write a ready-to-run port task (TASK.md)")
    p.add_argument("repo")
    p.add_argument("--profile-target", type=float, default=1.3, help="desired whole-run slowdown for worth-it (default 1.30x)")
    p.add_argument("--slowness-target", type=float, default=1.5, help="gate slowdown target written into the task (default 1.50x)")
    p.add_argument("--agent-cmd", default=None, help="optional command to run an agent with the task (PYTHON_ANYTHING_TASK is set)")
    p.add_argument("--no-profile", action="store_true")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_go)

    p = sub.add_parser("doctor", parents=[common], help="check Python, profiler, optional tools and terminal")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_doctor)

    p = sub.add_parser("selftest", parents=[common], help="plant good and bad ports in a scratch project and check every verdict")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_selftest)

    return parser


WORKLOAD_COMMANDS = ("worth-it", "go")


def split_workload(argv):
    """Split '<command> ... -- <workload...>' into (head, workload) for commands that take one."""
    if "--" not in argv:
        return list(argv), []
    idx = argv.index("--")
    head, tail = list(argv[:idx]), list(argv[idx + 1 :])
    subcmd = None
    skip_next = False
    for token in head:
        if skip_next:
            skip_next = False
            continue
        if token.startswith("-"):
            continue
        subcmd = token
        break
    if subcmd in WORKLOAD_COMMANDS:
        return head, tail
    return list(argv), []


def main(argv=None):
    ensure_utf8_stdio()
    raw = list(sys.argv[1:] if argv is None else argv)
    head, workload = split_workload(raw)
    parser = build_parser()
    args = parser.parse_args(head)
    args.workload = workload
    set_style(False if getattr(args, "no_color", False) else None)
    if not getattr(args, "func", None):
        parser.print_help()
        return 0
    try:
        return int(args.func(args) or 0)
    except KeyboardInterrupt:
        print("\ninterrupted", file=sys.stderr)
        return 130
    except (
        workspace.WorkspaceError,
        porter.PorterError,
        WorkloadError,
        bench_mod.BenchError,
        AdapterError,
        ValueError,
        FileNotFoundError,
        ImportError,
        SyntaxError,
        AttributeError,
        TypeError,
        OSError,
    ) as exc:
        print(STYLE.red("error: ") + str(exc), file=sys.stderr)
        return 2
    except Exception as exc:  # noqa: BLE001
        if os.environ.get("PYTHON_ANYTHING_DEBUG"):
            raise
        print(STYLE.red("internal error: %s: %s" % (type(exc).__name__, exc)), file=sys.stderr)
        print(STYLE.dim("set PYTHON_ANYTHING_DEBUG=1 for the traceback"), file=sys.stderr)
        return 2
