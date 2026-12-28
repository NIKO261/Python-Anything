"""Replay recorded cases against the port and report every difference."""
from __future__ import annotations

import copy

from .adapter import load_port
from .record import load_cases
from .util import STYLE
from .values import compare_encoded, errors_match, fmt_value
from .values import fmt_value as _fmt


def compare_outcome(case, outcome, error_match="type", ignore_stdout=False, float_tol=1e-9):
    """Return a list of human readable differences (empty when the outcome matches)."""
    lines = []
    expected_ok = case.get("ok", True)
    if expected_ok and outcome["ok"]:
        lines.extend(compare_encoded(case.get("result"), outcome.get("result"), "$", float_tol))
    elif expected_ok and not outcome["ok"]:
        err = outcome.get("error") or {}
        lines.append(
            "port raised %s: %s (expected result %s)"
            % (err.get("type"), _trim(err.get("message", "")), _fmt(case.get("result"), 60))
        )
    elif not expected_ok and outcome["ok"]:
        err = case.get("error") or {}
        lines.append(
            "expected %s: %s, got result %s"
            % (err.get("type"), _trim(err.get("message", "")), _fmt(outcome.get("result"), 60))
        )
    else:
        exp_err = case.get("error") or {}
        act_err = outcome.get("error") or {}
        if not errors_match(exp_err, act_err, error_match):
            if exp_err.get("type") != act_err.get("type"):
                lines.append("error type differs: expected %s, got %s" % (exp_err.get("type"), act_err.get("type")))
            else:
                lines.append(
                    "error message differs: expected %s, got %s"
                    % (_trim(exp_err.get("message", "")), _trim(act_err.get("message", "")))
                )
    if not ignore_stdout:
        exp_out = case.get("stdout", "") or ""
        act_out = outcome.get("stdout", "") or ""
        if exp_out != act_out:
            lines.append("stdout differs: expected %s, got %s" % (_fmt(exp_out, 60), _fmt(act_out, 60)))
    for key in ("args", "kwargs"):
        exp_after = case.get(key + "_after")
        act_after = outcome.get(key + "_after")
        if exp_after is None:
            continue
        # Python container equality conflates True with 1 and False with 0.
        side = "arguments" if key == "args" else "keyword arguments"
        diffs = compare_encoded(exp_after, act_after, "$" + key + " after the call", float_tol, max_diffs=2)
        if diffs:
            lines.append("the port changed its %s differently: %s" % (side, diffs[0]))
    return lines


def _trim(msg, limit=120):
    msg = str(msg)
    return msg if len(msg) <= limit else msg[: limit - 3] + "..."


def run_diff(ws, cases=None, error_match="type", ignore_stdout=False, float_tol=1e-9):
    if cases is None:
        cases = load_cases(ws)
    port = load_port(ws)
    mismatches = []
    matched = 0
    try:
        for idx, case in enumerate(cases):
            args = copy.deepcopy(case.get("args") or [])
            kwargs = copy.deepcopy(case.get("kwargs") or {})
            outcome = port.call(args, kwargs)
            lines = compare_outcome(case, outcome, error_match=error_match, ignore_stdout=ignore_stdout, float_tol=float_tol)
            if lines:
                mismatches.append(
                    {
                        "id": case.get("id", "case%d" % (idx + 1)),
                        "line": idx + 1,
                        "args": case.get("args") or [],
                        "kwargs": case.get("kwargs") or {},
                        "lines": lines,
                    }
                )
            else:
                matched += 1
    finally:
        port.close()
    return {"total": len(cases), "matched": matched, "mismatches": mismatches}


def render_diff(result, max_show=10, ws=None, error_match="type"):
    st = STYLE
    lines = []
    lines.append(st.dim("comparison: recorded values; errors matched by %s" % ("full message" if error_match == "exact" else "exception type")))
    lines.append("%d/%d cases match" % (result["matched"], result["total"]))
    if result["mismatches"]:
        lines.append(st.red("%d case%s differ" % (len(result["mismatches"]), "" if len(result["mismatches"]) == 1 else "s")))
    for mm in result["mismatches"][:max_show]:
        lines.append(st.red("- %s" % mm["id"]) + "  args=%s kwargs=%s" % (fmt_value(mm["args"], 70), fmt_value(mm["kwargs"], 40)))
        for dl in mm["lines"]:
            lines.append("    " + dl)
        rel = "cases.jsonl:%d" % mm["line"]
        lines.append(st.dim("    from %s" % rel))
    if len(result["mismatches"]) > max_show:
        lines.append(st.dim("  ... %d more mismatching case(s)" % (len(result["mismatches"]) - max_show)))
    return "\n".join(lines)
