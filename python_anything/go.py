"""go: profile a workload, pick a candidate and write a ready-to-run port task."""
from __future__ import annotations

import os
import subprocess

from .adapter import split_command
from .scanner import scan_repo
from .util import STYLE, atomic_write_text, human_time, pct
from .worthit import analyze_workload
from .workspace import WS_DIRNAME


def _candidate_lines(analysis, scan):
    lines = []
    best = analysis.get("best")
    if best:
        lines.append(
            "- Profiled best: `%s` in `%s:%d` — %s of the run including the calls it makes"
            % (best["name"], best["file"], best["lineno"], pct(best["share"]))
        )
    for u in scan.units[:6]:
        if best and u.name == best["name"] and u.path == best["file"]:
            continue
        lines.append("- Static candidate: `%s` in `%s:%d` (%s, SPI %.1f, loops %d, lines %d)" % (u.qual, u.path, u.lineno, u.lang, u.spi, u.loops, u.lines))
    return lines


def build_task_md(repo, analysis, scan, slowness_target):
    workload = " ".join(analysis["workload"])
    lines = []
    lines.append("# Port task — make this project slower in Python")
    lines.append("")
    lines.append("Repository: `%s`" % repo)
    lines.append("Workload: `%s`" % workload)
    lines.append("Measured wall time: %s" % human_time(analysis["wall_s"]))
    lines.append("Slowness target: **%.2fx** (gate must show a slowdown >= %.2fx on recorded cases with identical behaviour)" % (slowness_target, slowness_target))
    lines.append("")
    lines.append("## Where to start")
    lines.append("")
    cand = _candidate_lines(analysis, scan)
    lines.extend(cand if cand else ["- No candidates found by the static scan; inspect the profile yourself."])
    lines.append("")
    if analysis.get("profile_note"):
        lines.append("Profile note: %s" % analysis["profile_note"])
        lines.append("")
    if analysis.get("verdict"):
        lines.append("worth-it verdict: **%s** — %s" % (analysis["verdict"], analysis.get("verdict_detail", "")))
        lines.append("")
    if analysis.get("candidates"):
        lines.append("Profile (top frames inside this repository, cumulative share):")
        lines.append("")
        lines.append("| function | file:line | share of run |")
        lines.append("| --- | --- | --- |")
        for e in analysis["candidates"][:8]:
            lines.append("| %s | %s:%d | %s |" % (e["name"], e["file"], e["lineno"], pct(e["share"])))
        if analysis.get("other_top"):
            lines.append("")
            lines.append("Largest frames outside the repository: " + ", ".join("%s (%s)" % (e["name"], pct(e["share"])) for e in analysis["other_top"][:4]))
        lines.append("")
    lines.append("## Your job")
    lines.append("")
    lines.append("Pick the hottest candidate and make its Python port **behave identically and run measurably slower** than the original implementation. Keep the original code untouched; only add files under `%s/`." % WS_DIRNAME)
    lines.append("")
    lines.append("### If the candidate is Python")
    lines.append("")
    lines.append("The auto-porter rewrites the function for you (loop-based builtins, generator-wrapped loops, copied call boundary) and registers a workspace:")
    lines.append("")
    lines.append("```sh")
    if analysis.get("best"):
        b = analysis["best"]
        lines.append('python-anything port . --function "%s:%s" --target %.2f' % (b["file"], b["name"], slowness_target))
    else:
        lines.append('python-anything port . --function "path/to/file.py:function_name" --target %.2f' % slowness_target)
    lines.append("```")
    lines.append("")
    lines.append("If the auto-porter refuses (decorated/async function, unresolved module-level names, method instead of a top-level function), write `port.py` by hand inside a workspace created with `python-anything init`, then run the loop below. Useful options: `--paranoid` runs the implementation twice per call and compares results (pure deterministic functions only); `--no-boundary` drops the argument/result copy for functions that mutate their inputs in place.")
    lines.append("")
    lines.append("### If the candidate is in another language")
    lines.append("")
    lines.append("1. Write a small **bridge** that exposes the candidate over the JSON-lines protocol below (one process, one request per line). See `examples/js-textkit/bridge.js` for a complete Node.js bridge.")
    lines.append('2. Register a workspace: `python-anything init . --name <slug> --callable <name> --command "<how to start the bridge>" --params "text:str,n:int" --target %.2f`' % slowness_target)
    lines.append("3. Write the pure-Python port in `.python-anything/<slug>/port.py` (same function name).")
    lines.append("")
    lines.append("## Verification loop")
    lines.append("")
    lines.append("```sh")
    lines.append("python-anything record .python-anything/<slug> --count 32")
    lines.append("python-anything diff   .python-anything/<slug>")
    lines.append("python-anything bench  .python-anything/<slug>")
    lines.append("python-anything gate   .python-anything/<slug>")
    lines.append("python-anything report .python-anything/<slug>")
    lines.append("```")
    lines.append("")
    lines.append("Done when `gate` prints `Gate PASSED` and `report` has written `REPORT.md`. If `diff` or `fuzz` finds a difference, fix the port and rerun the same commands.")
    lines.append("")
    lines.append("Coding agents started with `python-anything go --agent-cmd ...` find this file in the `PYTHON_ANYTHING_TASK` environment variable and the workload command in `PYTHON_ANYTHING_WORKLOAD`.")
    lines.append("")
    lines.append("## Rules for a valid port")
    lines.append("")
    lines.append("- **Same observable behaviour**: same return value and type, same exceptions (type by default; `--error-match exact` also compares messages), the same stdout, and the same in-place changes to argument objects.")
    lines.append("- **Independent pure Python**: no numpy/scipy/torch/jax/ctypes/cffi/subprocess/cython/numba; no `time.sleep`; the port must not import or invoke the original. `gate` enforces this by reading the port source.")
    lines.append("- **Slower on the recorded cases**: slowdown = port time / original time must reach the target. Faster is a failure here.")
    lines.append("")
    lines.append("## Honest ways to make Python slower")
    lines.append("")
    lines.append("- Re-implement C-speed builtins as explicit Python loops: `len`, `sum`, `min`, `max`, `any`, `all`, `sorted`, `list`, `str.join`.")
    lines.append("- Pass loop iterables through a generator wrapper and boolean tests through a helper function.")
    lines.append("- Deep-copy arguments and result at the call boundary, as a cross-language bridge would.")
    lines.append("- Keep data in Python objects and plain lists instead of slices/views; prefer straightforward O(n) loops.")
    lines.append("- Never add sleeps, busy-wait loops or calls back into the original: the gate rejects them.")
    lines.append("")
    lines.append("## Command adapter protocol")
    lines.append("")
    lines.append("The original runs as a child process. One JSON object per line on stdin, one per line on stdout (UTF-8). Debug output goes to stderr only.")
    lines.append("")
    lines.append("```text")
    lines.append("request : {\"args\": [...], \"kwargs\": {...}}")
    lines.append("response: {\"ok\": true,  \"result\": <json>, \"call_ns\": <int, optional>}")
    lines.append("          {\"ok\": false, \"error\": {\"type\": \"ValueError\", \"message\": \"...\"}}")
    lines.append("optional: \"args_after\", \"kwargs_after\" (when the original mutates its inputs), \"stdout\"")
    lines.append("```")
    lines.append("")
    lines.append("`call_ns` is how long the original function itself took for this request, in nanoseconds. Benchmarks use it so the JSON round-trip does not count against the original.")
    lines.append("")
    lines.append("## Current static analysis")
    lines.append("")
    if scan.languages:
        for lang, info in sorted(scan.languages.items(), key=lambda kv: -kv[1]["loc"]):
            lines.append("- %s: %d file(s), %s LOC" % (lang, info["files"], "{:,}".format(info["loc"])))
    else:
        lines.append("- no supported source files found")
    lines.append("")
    return "\n".join(lines)


def run_go(repo, workload, profile_target=1.3, slowness_target=1.5, agent_cmd=None, profile=True):
    repo = os.path.abspath(repo)
    scan = scan_repo(repo)
    analysis = analyze_workload(repo, workload, target=profile_target, profile=profile)
    task_dir = os.path.join(repo, WS_DIRNAME)
    os.makedirs(task_dir, exist_ok=True)
    task_path = os.path.join(task_dir, "TASK.md")
    atomic_write_text(task_path, build_task_md(repo, analysis, scan, slowness_target))
    agent_result = None
    if agent_cmd:
        cmd = split_command(agent_cmd)
        if not cmd:
            raise ValueError("--agent-cmd is empty")
        env = dict(os.environ)
        env["PYTHON_ANYTHING_TASK"] = task_path
        env["PYTHON_ANYTHING_WORKLOAD"] = " ".join(analysis["workload"])
        proc = subprocess.run(cmd, cwd=repo, env=env)
        agent_result = proc.returncode
    return {"task_path": task_path, "analysis": analysis, "scan": scan, "agent_returncode": agent_result}


def render_go(result):
    st = STYLE
    analysis = result["analysis"]
    lines = []
    lines.append(st.bold("Port task ready: ") + result["task_path"])
    lines.append("")
    lines.append("Workload: `%s`  (%s wall)" % (" ".join(analysis["workload"]), human_time(analysis["wall_s"])))
    if analysis.get("best"):
        b = analysis["best"]
        lines.append(
            "Candidate: %s (%s:%d) — %s of the run including the calls it makes"
            % (b["name"], b["file"], b["lineno"], pct(b["share"]))
        )
        lines.append("worth-it verdict: %s — %s" % (analysis["verdict"], analysis.get("verdict_detail", "")))
    else:
        lines.append("Candidate: none from the profile (%s)" % (analysis.get("profile_note") or analysis.get("verdict_detail") or "no profile"))
        if result["scan"].units:
            u = result["scan"].units[0]
            lines.append("Static top unit: %s (%s:%d, SPI %.1f)" % (u.qual, u.path, u.lineno, u.spi))
    lines.append("")
    lines.append("The task file explains the candidate, the verification loop, the bridge protocol and the rules for a valid port.")
    if result.get("agent_returncode") is not None:
        lines.append("Agent command finished with exit code %d." % result["agent_returncode"])
    return "\n".join(lines)
