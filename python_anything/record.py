"""Record what the original does: inputs, results, errors, stdout, mutated inputs."""
from __future__ import annotations

import copy
import os

from .adapter import load_original
from .inputs import cases_from_params, cases_from_signature, load_inputs_file
from .util import read_jsonl, write_jsonl
from .workspace import append_log, cases_path


def generate_cases(ws, original_target, count=24, seed=20240101, inputs_path=None, params=None, exclude=()):
    if inputs_path:
        return load_inputs_file(inputs_path)
    if original_target is not None and original_target.signature is not None:
        return cases_from_signature(original_target.signature, count=count, seed=seed, exclude=exclude)
    params = params if params is not None else ws.get("params")
    if params:
        return cases_from_params(params, count=count, seed=seed, exclude=exclude)
    raise ValueError(
        "cannot generate inputs: the original exposes no Python signature and no 'params' are configured. "
        "Pass --inputs file.jsonl or --params \"name:kind,...\" (for example --params \"text:str\")."
    )


def record_case(target, c, case_id):
    args = copy.deepcopy(c["args"])
    kwargs = copy.deepcopy(c["kwargs"])
    out = target.call(args, kwargs)
    row = {
        "id": case_id,
        "args": c["args"],
        "kwargs": c["kwargs"],
        "ok": out["ok"],
        "result": out["result"] if out["ok"] else None,
        "error": out["error"],
        "args_after": out["args_after"],
        "kwargs_after": out["kwargs_after"],
    }
    if out.get("stdout"):
        row["stdout"] = out["stdout"]
    return row


def record(ws, count=24, seed=20240101, inputs_path=None):
    target = load_original(ws)
    try:
        cases = generate_cases(ws, target, count=count, seed=seed, inputs_path=inputs_path, params=ws.get("params"))
        if not cases:
            raise ValueError("no input cases to record (input file is empty)")
        rows = []
        for i, c in enumerate(cases):
            rows.append(record_case(target, c, "c%04d" % (i + 1)))
    finally:
        target.close()
    path = cases_path(ws)
    write_jsonl(path, rows)
    raised = sum(1 for r in rows if not r["ok"])
    append_log(ws, "record", cases=len(rows), raised=raised, seed=seed)
    return {"total": len(rows), "returned": len(rows) - raised, "raised": raised, "path": path}


def _case_error(row):
    if not isinstance(row, dict):
        return "expected a recorded case object"
    if not isinstance(row.get("args"), list) or not isinstance(row.get("kwargs", {}), dict):
        return "expected an args array and optional kwargs object"
    if not isinstance(row.get("ok"), bool):
        return "expected a boolean ok field"
    if row["ok"] and "result" not in row:
        return "missing result for successful case"
    if not row["ok"]:
        error = row.get("error")
        if not isinstance(error, dict) or not isinstance(error.get("type"), str) or not error["type"]:
            return "missing error type for failed case"
    if "id" in row and not isinstance(row["id"], (str, int)):
        return "expected a string or integer id"
    if "stdout" in row and not isinstance(row["stdout"], str):
        return "expected a string stdout field"
    return None


def load_cases(ws):
    path = cases_path(ws)
    if not os.path.isfile(path):
        raise FileNotFoundError("no recorded cases at %s — run 'python-anything record <ws>' first" % path)
    rows = read_jsonl(path)
    if not rows:
        raise ValueError("recorded case file is empty: %s" % path)
    for index, row in enumerate(rows, 1):
        problem = _case_error(row)
        if problem:
            raise ValueError("%s case %d: %s" % (path, index, problem))
    return rows


def render_record(summary):
    from .util import STYLE

    st = STYLE
    text = "Recorded %d case%s (%d returned, %d raised) -> %s" % (
        summary["total"], "" if summary["total"] == 1 else "s", summary["returned"], summary["raised"], summary["path"]
    )
    return st.bold(text)
