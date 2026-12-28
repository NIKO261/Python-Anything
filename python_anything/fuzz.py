"""Fresh inputs through original and port: what the recording did not cover."""
from __future__ import annotations

import copy
import random
from contextlib import closing

from .adapter import load_original, load_port
from .diffcmd import compare_outcome
from .record import generate_cases, record_case
from .util import read_jsonl, write_jsonl
from .values import fmt_value
from .workspace import cases_path


def run_fuzz(ws, count=32, seed=None, error_match="type", ignore_stdout=False, save_failures=False, float_tol=1e-9):
    if seed is None:
        seed = random.SystemRandom().randrange(1, 2 ** 31 - 1)
    seed = int(seed)
    if count <= 0:
        raise ValueError("fuzz count must be positive")
    path = cases_path(ws)
    try:
        existing = read_jsonl(path)
    except FileNotFoundError:
        existing = []
    used = {row.get("id") for row in existing}
    mismatches = []
    with closing(load_original(ws)) as orig, closing(load_port(ws)) as port:
        inputs = generate_cases(ws, orig, count=count, seed=seed, exclude=existing)
        fresh = len(inputs)
        if not fresh:
            # A no-argument function or a boolean may already be fully covered.
            # Still compare the live original, without saving duplicate cases.
            inputs = generate_cases(ws, orig, count=count, seed=seed)
        next_id = 1
        for c in inputs:
            while "f%04d" % next_id in used:
                next_id += 1
            case = record_case(orig, c, "f%04d" % next_id)
            next_id += 1
            p_out = port.call(copy.deepcopy(c["args"]), copy.deepcopy(c["kwargs"]))
            lines = compare_outcome(case, p_out, error_match=error_match, ignore_stdout=ignore_stdout, float_tol=float_tol)
            if lines:
                mismatches.append(
                    {"id": case["id"], "args": c["args"], "kwargs": c["kwargs"], "lines": lines, "case": case}
                )
    saved = 0
    if save_failures and fresh and mismatches:
        existing.extend(mm["case"] for mm in mismatches)
        write_jsonl(path, existing)
        saved = len(mismatches)
    return {
        "seed": seed,
        "requested": count,
        "fresh": fresh,
        "count": len(inputs),
        "matched": len(inputs) - len(mismatches),
        "mismatches": mismatches,
        "saved": saved,
    }


def fuzz_summary(result):
    kind = "fresh inputs" if result["fresh"] else "rechecked inputs (no new inputs generated)"
    return "%d/%d %s match (seed %d)" % (result["matched"], result["count"], kind, result["seed"])


def render_fuzz(result, max_show=6):
    from .util import STYLE

    st = STYLE
    lines = [fuzz_summary(result)]
    if result["mismatches"]:
        lines.append(st.red("%d input(s) differ:" % len(result["mismatches"])))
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
