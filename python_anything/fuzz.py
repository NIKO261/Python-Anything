"""Fresh inputs through original and port: what the recording did not cover."""
from __future__ import annotations

import copy
import json
import random

from .adapter import load_original, load_port
from .diffcmd import compare_outcome
from .record import generate_cases
from .util import read_jsonl, write_jsonl
from .workspace import cases_path


def run_fuzz(ws, count=32, seed=None, error_match="type", ignore_stdout=False, save_failures=False, float_tol=1e-9):
    if seed is None:
        seed = random.SystemRandom().randrange(1, 2 ** 31 - 1)
    seed = int(seed)
    orig = load_original(ws)
    port = load_port(ws)
    try:
        inputs = generate_cases(ws, orig, count=count, seed=seed, inputs_path=None, params=ws.get("params"))
        if not inputs:
            inputs = [{"args": [], "kwargs": {}}]
        mismatches = []
        synthetic_cases = []
        matched = 0
        for i, c in enumerate(inputs):
            o_out = orig.call(copy.deepcopy(c["args"]), copy.deepcopy(c["kwargs"]))
            p_out = port.call(copy.deepcopy(c["args"]), copy.deepcopy(c["kwargs"]))
            case = {
                "id": "f%04d" % (i + 1),
                "args": c["args"],
                "kwargs": c["kwargs"],
                "ok": o_out["ok"],
                "result": o_out["result"] if o_out["ok"] else None,
                "error": o_out["error"],
                "args_after": o_out["args_after"],
                "kwargs_after": o_out["kwargs_after"],
            }
            if o_out.get("stdout"):
                case["stdout"] = o_out["stdout"]
            lines = compare_outcome(case, p_out, error_match=error_match, ignore_stdout=ignore_stdout, float_tol=float_tol)
            if lines:
                mismatches.append(
                    {"id": case["id"], "args": c["args"], "kwargs": c["kwargs"], "lines": lines, "case": case}
                )
                synthetic_cases.append(case)
            else:
                matched += 1
    finally:
        orig.close()
        port.close()
    saved = 0
    if save_failures and synthetic_cases:
        path = cases_path(ws)
        try:
            existing = read_jsonl(path)
        except FileNotFoundError:
            existing = []
        used = {r.get("id") for r in existing}
        for case in synthetic_cases:
            cid = case["id"]
            while cid in used:
                cid = "f" + cid[1:] + "x"
            case = dict(case)
            case["id"] = cid
            existing.append(case)
            used.add(cid)
        write_jsonl(path, existing)
        saved = len(synthetic_cases)
    return {
        "seed": seed,
        "count": len(inputs),
        "matched": matched,
        "mismatches": mismatches,
        "saved": saved,
    }


def render_fuzz(result, max_show=6):
    from .util import STYLE, fmt_value

    st = STYLE
    lines = []
    lines.append("fuzz seed: %d    fresh inputs: %d" % (result["seed"], result["count"]))
    lines.append("%d/%d fresh inputs match" % (result["matched"], result["count"]))
    if result["mismatches"]:
        lines.append(st.red("%d fresh input(s) differ:" % len(result["mismatches"])))
        for mm in result["mismatches"][:max_show]:
            lines.append(st.red("- %s" % mm["id"]) + "  args=%s kwargs=%s" % (fmt_value(mm["args"], 70), fmt_value(mm["kwargs"], 40)))
            for dl in mm["lines"]:
                lines.append("    " + dl)
        if len(result["mismatches"]) > max_show:
            lines.append(st.dim("  ... %d more" % (len(result["mismatches"]) - max_show)))
        if result.get("saved"):
            lines.append(st.dim("  appended %d failing case(s) to cases.jsonl" % result["saved"]))
    else:
        lines.append(st.green("No new mismatches found. Unseen inputs can still behave differently."))
    return "\n".join(lines)
