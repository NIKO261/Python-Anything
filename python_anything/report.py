"""Write REPORT.md for a workspace from its recorded cases and last gate result."""
from __future__ import annotations

import os
import shlex

from .gate_state import saved_gate
from .record import load_cases
from .util import atomic_write_text, relpath_posix
from .values import fmt_value
from .workspace import append_log, cases_path, report_path, utcnow_iso


def _md_escape(text):
    return str(text).replace("|", "\\|").replace("\n", " ")


def _spec_text(spec):
    kind = spec.get("kind", "python")
    if kind == "command":
        cmd = spec.get("command")
        if isinstance(cmd, (list, tuple)):
            cmd = " ".join(str(c) for c in cmd)
        return "command adapter: `%s`" % cmd
    if spec.get("module"):
        return "python module `%s:%s`" % (spec["module"], spec.get("callable", "main"))
    return "python `%s:%s`" % (spec.get("file"), spec.get("callable", "main"))


def _replay_commands(ws, gate):
    """Use the existing cases, including saved regressions and user-supplied inputs."""
    path = relpath_posix(ws["_dir"], ws["_repo"])
    comparison = gate.get("comparison") or {}
    flags = []
    if comparison:
        flags.extend(["--float-tol", str(comparison["float_tol"]), "--error-match", comparison["error_match"]])
        if comparison["ignore_stdout"]:
            flags.append("--ignore-stdout")
    options = []
    for key, flag in (("fuzz_count", "--fuzz"), ("target_slowdown", "--target-slowdown"),
                      ("min_time", "--min-time"), ("trials", "--trials")):
        if gate.get(key) is not None:
            options.extend([flag, str(gate[key])])
    fuzz = gate.get("fuzz") or {}
    if fuzz.get("seed") is not None:
        options.extend(["--seed", str(fuzz["seed"])])
    return [
        shlex.join(["python-anything", "diff", path] + flags),
        shlex.join(["python-anything", "gate", path] + flags + options),
        shlex.join(["python-anything", "report", path]),
    ]


def build_report_md(ws):
    out = []
    name = ws.get("name", "port")
    status, previous, changed = saved_gate(ws)
    gate = previous if status in ("passed", "failed") else None
    cases = []
    case_error = None
    if os.path.isfile(cases_path(ws)):
        try:
            cases = load_cases(ws)
        except (OSError, ValueError) as exc:
            case_error = str(exc)

    out.append("# python-anything report — %s" % name)
    out.append("")
    out.append("Generated: %s" % utcnow_iso())
    out.append("")
    out.append("## Verdict")
    out.append("")
    if status == "stale":
        out.append("**STALE** — changed since the last gate: %s. Run the gate again." % ", ".join(changed))
        out.append("Previous verdict: %s (%s)." % (previous["verdict"], previous.get("checked_at", "unknown date")))
    elif status == "unverified":
        out.append("**UNVERIFIED** — this older result has no file fingerprints. Run the gate again.")
        out.append("Historical result: GATE %s." % previous["verdict"].upper())
    elif status == "unreadable gate.json":
        out.append("**UNREADABLE** — could not read a valid verdict from `gate.json`. Run the gate again.")
    elif gate is None:
        out.append("**NOT GATED YET.** Run `python-anything gate <workspace>` to produce a verdict.")
    elif gate.get("verdict") == "passed":
        out.append("**GATE PASSED** — behaviour matches and the Python port is at least %.2fx slower." % gate.get("target_slowdown", 0))
    else:
        out.append("**GATE FAILED** — see the failing checks below.")
    out.append("")
    out.append("## Port")
    out.append("")
    out.append("| | target |")
    out.append("| --- | --- |")
    out.append("| original | %s |" % _md_escape(_spec_text(ws.get("original") or {})))
    out.append("| port | %s |" % _md_escape(_spec_text(ws.get("port") or {})))
    target = (gate or {}).get("target_slowdown", ws.get("target_slowdown", 1.5))
    out.append("| target slowdown | %.2fx |" % float(target))
    comparison = (gate or {}).get("comparison")
    if comparison:
        out.append("| float tolerance | %s |" % comparison["float_tol"])
        out.append("| error matching | %s |" % comparison["error_match"])
        out.append("| stdout | %s |" % ("ignored" if comparison["ignore_stdout"] else "compared"))
    if gate and gate.get("slowdown") is not None:
        out.append("| measured slowdown | **%.2fx** |" % gate["slowdown"])
    out.append("")
    if gate:
        out.append("## Gate checks (%s)" % gate.get("checked_at", ""))
        out.append("")
        out.append("| check | result | detail |")
        out.append("| --- | --- | --- |")
        for check in gate.get("checks", []):
            out.append("| %s | %s | %s |" % (_md_escape(check["name"]), "ok" if check["ok"] else "FAIL", _md_escape(check.get("detail", ""))))
        out.append("")
        bench = gate.get("bench")
        if bench:
            out.append("## Benchmark")
            out.append("")
            out.append("| side | per call | per pass (%d cases) | relative |" % bench["cases"])
            out.append("| --- | --- | --- | --- |")
            out.append("| original | %s | %s | 1.00x |" % (_secs(bench["original_call_s"]), _secs(bench["original_pass_s"])))
            out.append("| port | %s | %s | %.2fx slower |" % (_secs(bench["port_call_s"]), _secs(bench["port_pass_s"]), bench["slowdown"]))
            out.append("")
            out.append(
                "Method: %d case(s), %s loops per trial, %d alternating trial(s), median; target >= %.2fx; timing spread %.0f%% (original) and %.0f%% (port)."
                % (bench["cases"], "{:,}".format(bench["loops"]), bench["trials"], bench["target"], bench["noise_original"] * 100, bench["noise_port"] * 100)
            )
            out.append("")
    if cases:
        out.append("## Recorded cases (%d)" % len(cases))
        out.append("")
        out.append("| id | outcome | args | result / error |")
        out.append("| --- | --- | --- | --- |")
        for row in cases[:15]:
            args = fmt_value(row.get("args") or [], 48)
            if row.get("kwargs"):
                args += " " + fmt_value(row.get("kwargs"), 32)
            if row.get("ok", True):
                outcome = "returned"
                value = fmt_value(row.get("result"), 60)
            else:
                err = row.get("error") or {}
                outcome = "raised"
                value = "%s: %s" % (err.get("type"), str(err.get("message", ""))[:80])
            out.append("| %s | %s | `%s` | `%s` |" % (_md_escape(row.get("id", "")), outcome, _md_escape(args), _md_escape(value)))
        if len(cases) > 15:
            out.append("")
            out.append("... and %d more in `cases.jsonl`." % (len(cases) - 15))
        out.append("")
    out.append("## Reproduce")
    out.append("")
    if case_error:
        out.append("**Invalid recording.** Repair or restore `cases.jsonl` before replaying. " + _md_escape(case_error))
    elif not cases:
        out.append("Record inputs first with `python-anything record %s`." % shlex.quote(relpath_posix(ws["_dir"], ws["_repo"])))
    else:
        out.append("Run from the repository root with the existing `cases.jsonl`. Re-recording replaces saved cases.")
    if (gate or {}).get("fuzz", {}).get("saved"):
        out.append("The gate saved failing inputs. Replay them with `diff`. The next gate will look for other inputs.")
    out.append("")
    out.append("```sh")
    # If the configuration changed, do not override its new target with the old one.
    replay = dict(previous or {}) if status != "unverified" else {}
    if "port.json" in changed:
        replay.pop("target_slowdown", None)
    out.extend(_replay_commands(ws, replay))
    out.append("```")
    out.append("")
    out.append("## Limits of this verdict")
    out.append("")
    out.append("- File fingerprints cover the configuration, cases, port and file-based original. Imported dependencies, modules and external commands can change independently.")
    out.append("- Recorded values travel through JSON; non-JSON Python values are compared through tagged encodings (tuple, set, bytes, NaN...).")
    out.append("- Generated inputs come from a small deterministic generator. Passing does not prove every possible input behaves the same.")
    out.append("- Timing covers in-process calls on the recorded cases; process start-up, I/O and other machine load are excluded.")
    out.append("- Recording ran the original's real code. If it had side effects, they already happened.")
    out.append("")
    return "\n".join(out)


def _secs(x):
    if x < 1e-6:
        return "%.1f ns" % (x * 1e9)
    if x < 1e-3:
        return "%.2f us" % (x * 1e6)
    if x < 1.0:
        return "%.2f ms" % (x * 1e3)
    return "%.3f s" % x


def write_report(ws):
    path = report_path(ws)
    atomic_write_text(path, build_report_md(ws))
    append_log(ws, "report", path=os.path.basename(path))
    return path
