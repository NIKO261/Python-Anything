"""selftest: plant good, wrong, cheating and fast ports in a scratch folder and check every verdict."""
from __future__ import annotations

import os
import sys
import tempfile

from . import bench as bench_mod
from . import diffcmd, gate, porter, record, report, workspace
from .util import atomic_write_text

GOOD_ORIGINAL = '''"""Tiny original module used by python-anything selftest."""
VOWELS = "aeiouAEIOU"


def count_vowels(text):
    """Count vowels using C-speed str.count calls."""
    total = 0
    for ch in VOWELS:
        total += text.count(ch)
    return total
'''

WRONG_PORT = '''def count_vowels(text):
    # missing "u" on purpose: a port that is almost right
    return sum(text.count(c) for c in "aeioaAEIOA")
'''

CHEAT_SLEEP_PORT = '''import time


def count_vowels(text):
    time.sleep(0.005)
    total = 0
    for ch in "aeiouAEIOU":
        total += text.count(ch)
    return total
'''

CHEAT_IMPORT_PORT = '''from vowels import count_vowels  # calls the original: not a port
'''

FAST_COPY_PORT = '''VOWELS = "aeiouAEIOU"


def count_vowels(text):
    total = 0
    for ch in VOWELS:
        total += text.count(ch)
    return total
'''

SLOW_NESTED_PORT = '''def count_vowels(text):
    total = 0
    for ch in text:
        for vowel in "aeiouAEIOU":
            if ch == vowel:
                total += 1
    return total
'''

BRIDGE = r'''"""Example command adapter for python-anything (JSON lines over stdin/stdout)."""
import json
import sys
import time


def count_vowels(text):
    total = 0
    for ch in "aeiouAEIOU":
        total += text.count(ch)
    return total


FUNCTIONS = {"count_vowels": count_vowels}


def main():
    try:
        sys.stdin.reconfigure(encoding="utf-8")
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    fn_name = sys.argv[1] if len(sys.argv) > 1 else ""
    fn = FUNCTIONS.get(fn_name)
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        request = json.loads(line)
        args = request.get("args") or []
        kwargs = request.get("kwargs") or {}
        if fn is None:
            response = {"ok": False, "error": {"type": "KeyError", "message": "unknown function %r" % fn_name}}
        else:
            started = time.perf_counter_ns()
            try:
                result = fn(*args, **kwargs)
                call_ns = time.perf_counter_ns() - started
                response = {"ok": True, "result": result, "call_ns": call_ns}
            except Exception as exc:
                response = {"ok": False, "error": {"type": type(exc).__name__, "message": str(exc)}}
        sys.stdout.write(json.dumps(response, ensure_ascii=False) + "\n")
        sys.stdout.flush()


if __name__ == "__main__":
    main()
'''


def _make_ws(repo, name, callable_name, port_source, target=1.5):
    cfg = workspace.create_workspace(
        repo,
        name,
        {"kind": "python", "file": "vowels.py", "callable": callable_name},
        callable_name,
        target=target,
    )
    atomic_write_text(os.path.join(cfg["_dir"], "port.py"), port_source)
    return cfg


def _check(checks, name, ok, detail):
    checks.append({"name": name, "ok": bool(ok), "detail": detail})


def _brief(lines):
    return lines[0] if lines else ""


def run_selftest(fuzz_count=12, min_time=0.1, trials=3):
    checks = []
    tmp = tempfile.mkdtemp(prefix="python-anything-selftest-")
    try:
        repo = os.path.join(tmp, "project")
        os.makedirs(repo)
        atomic_write_text(os.path.join(repo, "vowels.py"), GOOD_ORIGINAL)
        atomic_write_text(os.path.join(repo, "bridge.py"), BRIDGE)

        # 1. the auto-porter produces a port that passes every gate check
        try:
            ws, stats, _src = porter.port_function(repo, "vowels.py:count_vowels", target=1.5)
            rec = record.record(ws, count=24, seed=7)
            g = gate.run_gate(ws, fuzz_count=fuzz_count, seed=99, min_time=min_time, trials=trials)
            rpath = report.write_report(ws)
            passed = g["verdict"] == "passed"
            report_ok = False
            if os.path.isfile(rpath):
                with open(rpath, "r", encoding="utf-8") as fh:
                    report_ok = "GATE PASSED" in fh.read()
            _check(
                checks,
                "auto-port: rewritten function passes the gate and gets a report",
                passed and report_ok,
                "%d recorded cases; %s" % (rec["total"], _brief([c["detail"] for c in g["checks"] if c["name"] == "slowdown"])),
            )
        except Exception as exc:  # noqa: BLE001
            _check(checks, "auto-port: rewritten function passes the gate and gets a report", False, "%s: %s" % (type(exc).__name__, exc))

        # 2. a port that is almost right must fail diff and gate
        try:
            ws = _make_ws(repo, "wrong", "count_vowels", WRONG_PORT, target=1.5)
            record.record(ws, count=24, seed=7)
            d = diffcmd.run_diff(ws)
            g = gate.run_gate(ws, fuzz_count=fuzz_count, seed=5, min_time=min_time, trials=trials)
            behavior_failed = any(c["name"] == "behavior (recorded)" and not c["ok"] for c in g["checks"])
            _check(
                checks,
                "wrong port: diff finds the mismatch and the gate refuses it",
                d["mismatches"] and g["verdict"] == "failed" and behavior_failed,
                "%d/%d differ, e.g. %s: %s" % (len(d["mismatches"]), d["total"], d["mismatches"][0]["id"], _brief(d["mismatches"][0]["lines"])),
            )
        except Exception as exc:  # noqa: BLE001
            _check(checks, "wrong port: diff finds the mismatch and the gate refuses it", False, "%s: %s" % (type(exc).__name__, exc))

        # 3. time.sleep is not a port
        try:
            ws = _make_ws(repo, "cheat-sleep", "count_vowels", CHEAT_SLEEP_PORT, target=1.5)
            record.record(ws, count=24, seed=7)
            g = gate.run_gate(ws, fuzz_count=fuzz_count, seed=5, min_time=min_time, trials=trials)
            indep = [c for c in g["checks"] if c["name"] == "independent port"][0]
            _check(
                checks,
                "cheat (sleep): gate refuses it on the independence check",
                g["verdict"] == "failed" and not indep["ok"] and "sleep" in indep["detail"],
                indep["detail"],
            )
        except Exception as exc:  # noqa: BLE001
            _check(checks, "cheat (sleep): gate refuses it on the independence check", False, "%s: %s" % (type(exc).__name__, exc))

        # 4. importing the original is not a port
        try:
            ws = _make_ws(repo, "cheat-import", "count_vowels", CHEAT_IMPORT_PORT, target=1.5)
            record.record(ws, count=24, seed=7)
            g = gate.run_gate(ws, fuzz_count=fuzz_count, seed=5, min_time=min_time, trials=trials)
            indep = [c for c in g["checks"] if c["name"] == "independent port"][0]
            _check(
                checks,
                "cheat (imports the original): gate refuses it on the independence check",
                g["verdict"] == "failed" and not indep["ok"] and "original" in indep["detail"],
                indep["detail"],
            )
        except Exception as exc:  # noqa: BLE001
            _check(checks, "cheat (imports the original): gate refuses it on the independence check", False, "%s: %s" % (type(exc).__name__, exc))

        # 5. a faithful copy of the original is correct but not slower
        try:
            ws = _make_ws(repo, "fast-copy", "count_vowels", FAST_COPY_PORT, target=1.5)
            record.record(ws, count=24, seed=7)
            g = gate.run_gate(ws, fuzz_count=fuzz_count, seed=5, min_time=min_time, trials=trials)
            slow = [c for c in g["checks"] if c["name"] == "slowdown"][0]
            others_ok = all(c["ok"] for c in g["checks"] if c["name"] != "slowdown")
            _check(
                checks,
                "fast copy: behaviour passes but the gate refuses it for not being slower",
                g["verdict"] == "failed" and others_ok and not slow["ok"],
                slow["detail"],
            )
        except Exception as exc:  # noqa: BLE001
            _check(checks, "fast copy: behaviour passes but the gate refuses it for not being slower", False, "%s: %s" % (type(exc).__name__, exc))

        # 6. any other language through a command adapter bridge
        try:
            cfg = workspace.create_workspace(
                repo,
                "bridge",
                {"kind": "command", "command": [sys.executable, "bridge.py", "count_vowels"]},
                "count_vowels",
                target=1.5,
                params=[{"name": "text", "kind": "str"}],
            )
            atomic_write_text(os.path.join(cfg["_dir"], "port.py"), SLOW_NESTED_PORT)
            rec = record.record(cfg, count=24, seed=11)
            d = diffcmd.run_diff(cfg)
            g = gate.run_gate(cfg, fuzz_count=fuzz_count, seed=21, min_time=min_time, trials=trials)
            bres = g.get("bench") or {}
            _check(
                checks,
                "command adapter: original behind a JSONL bridge is recorded, matched and out-slowed",
                g["verdict"] == "passed" and d["matched"] == d["total"],
                "slowdown %.2fx, %d cases, original timing %s" % (g.get("slowdown", 0.0), rec["total"], bres.get("original_timing", "?")),
            )
        except Exception as exc:  # noqa: BLE001
            _check(checks, "command adapter: original behind a JSONL bridge is recorded, matched and out-slowed", False, "%s: %s" % (type(exc).__name__, exc))
    finally:
        import shutil

        shutil.rmtree(tmp, ignore_errors=True)
    return {"ok": all(c["ok"] for c in checks), "checks": checks}


def render_selftest(result):
    from .util import STYLE

    st = STYLE
    lines = []
    lines.append(st.bold("selftest — plant good and bad ports, check every verdict"))
    lines.append("")
    for check in result["checks"]:
        mark = st.green("ok  ") if check["ok"] else st.red("FAIL")
        lines.append("  %s  %s" % (mark, check["name"]))
        lines.append(st.dim("        " + check["detail"]))
    lines.append("")
    if result["ok"]:
        lines.append(st.green(st.bold("selftest passed: every planted port got the right verdict.")))
    else:
        lines.append(st.red(st.bold("selftest FAILED: see the checks above.")))
    return "\n".join(lines)
