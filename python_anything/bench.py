"""Benchmark original vs port on the recorded cases.

slowdown = port time / original time. Bigger is better here.

Timing modes:
  * wall     - the clock runs around the actual call (in-process Python targets).
  * reported - a command adapter returns "call_ns" in every response (time spent
               inside the original function, excluding the JSON round-trip); the
               bridge's own numbers are summed.
"""
from __future__ import annotations

import copy
import json
import statistics
import time

from .adapter import load_original, load_port
from .record import load_cases
from .util import STYLE, human_time
from .values import encode_value
from .workspace import append_log


class BenchError(Exception):
    pass


def _warmup(target, cases):
    """Call every case through the full path: detect prints, mutations, reported timings."""
    info = {"printed": False, "raised": [], "mutated": False, "call_ns": []}
    for c in cases:
        args = copy.deepcopy(c.get("args") or [])
        kwargs = copy.deepcopy(c.get("kwargs") or {})
        out = target.call(args, kwargs)
        if out.get("stdout"):
            info["printed"] = True
        info["raised"].append(not out["ok"])
        # Container equality misses type-changing writes such as 1 -> True.
        # Compare serialized values once during warmup, outside the timed loop.
        if not info["mutated"]:
            before = [encode_value(c.get("args") or []), encode_value(c.get("kwargs") or {})]
            after = [out.get("args_after"), out.get("kwargs_after")]
            info["mutated"] = json.dumps(before) != json.dumps(after)
        info["call_ns"].append(getattr(target, "last_call_ns", None))
    target.quiet = not info["printed"]
    return info


def _timing_mode(info):
    values = info.get("call_ns") or []
    if values and all(isinstance(v, int) and v > 0 for v in values):
        return "reported"
    return "wall"


def _plan_trials(single, trials):
    if single >= 3.0:
        return min(trials, 1)
    if single >= 1.0:
        return min(trials, 3)
    if single >= 0.5:
        return min(trials, 4)
    return trials


def run_bench(ws, target=None, min_time=0.2, max_time=8.0, trials=5, loops=None):
    try:
        cases = load_cases(ws)
    except (FileNotFoundError, ValueError) as exc:
        raise BenchError(str(exc))
    orig = load_original(ws)
    port = load_port(ws)
    started = time.perf_counter()
    try:
        o_info = _warmup(orig, cases)
        p_info = _warmup(port, cases)
        unexpected = sum(1 for c, raised in zip(cases, p_info["raised"]) if c.get("ok", True) and raised)
        mutated = o_info["mutated"] or p_info["mutated"]
        items = [(c.get("args") or [], c.get("kwargs") or {}) for c in cases]

        if mutated:
            def one_pass(tgt):
                t0 = time.perf_counter()
                for args, kwargs in items:
                    tgt.call_quiet(copy.deepcopy(args), copy.deepcopy(kwargs))
                return time.perf_counter() - t0
        else:
            def one_pass(tgt):
                t0 = time.perf_counter()
                for args, kwargs in items:
                    tgt.call_quiet(args, kwargs)
                return time.perf_counter() - t0

        o_mode = _timing_mode(o_info)
        p_mode = _timing_mode(p_info)

        def timed(tgt, n):
            t0 = time.perf_counter()
            for _ in range(n):
                one_pass(tgt)
            return (time.perf_counter() - t0) / n

        def reported_pass(tgt, n):
            total_ns = 0
            for _ in range(n):
                for args, kwargs in items:
                    if mutated:
                        args, kwargs = copy.deepcopy(args), copy.deepcopy(kwargs)
                    tgt.call_quiet(args, kwargs)
                    value = getattr(tgt, "last_call_ns", None)
                    if value:
                        total_ns += value
            return total_ns / 1e9 / n

        def sample(tgt, mode, n):
            if mode == "reported":
                return reported_pass(tgt, n)
            return timed(tgt, n)

        t_o = sum(o_info["call_ns"]) / 1e9 if o_mode == "reported" else one_pass(orig)
        t_p = sum(p_info["call_ns"]) / 1e9 if p_mode == "reported" else one_pass(port)
        single = max(t_o + t_p, 1e-7)
        if loops is None:
            loops = max(1, int(min_time / single))
            loops = min(loops, 200000)
            loops = max(1, min(loops, max(1, int(max_time / single))))
        else:
            loops = max(1, int(loops))
        if o_mode == "reported" or p_mode == "reported":
            # each reported sample costs a JSON round-trip on the original side
            loops = max(1, min(loops, max(1, 8000 // max(1, len(cases)))))
        n_trials = _plan_trials(single, trials)
        o_samples, p_samples = [], []
        for t in range(n_trials):
            if t % 2 == 0:
                o_samples.append(sample(orig, o_mode, loops))
                p_samples.append(sample(port, p_mode, loops))
            else:
                p_samples.append(sample(port, p_mode, loops))
                o_samples.append(sample(orig, o_mode, loops))
        o_med = statistics.median(o_samples)
        p_med = statistics.median(p_samples)
        if o_med <= 0:
            raise BenchError("could not measure the original (timer returned zero)")
        slowdown = p_med / o_med
        target = float(target if target is not None else ws.get("target_slowdown", 1.5))
        noise_o = (max(o_samples) - min(o_samples)) / o_med if len(o_samples) > 1 else 0.0
        noise_p = (max(p_samples) - min(p_samples)) / p_med if len(p_samples) > 1 else 0.0
        n = len(cases)
        met = slowdown >= target and unexpected == 0
        result = {
            "cases": n,
            "loops": loops,
            "trials": len(o_samples),
            "method": "median of alternating trials",
            "original_timing": o_mode,
            "port_timing": p_mode,
            "original_pass_s": o_med,
            "port_pass_s": p_med,
            "original_call_s": o_med / n,
            "port_call_s": p_med / n,
            "slowdown": slowdown,
            "target": target,
            "met": met,
            "noise_original": noise_o,
            "noise_port": noise_p,
            "port_unexpected_errors": unexpected,
            "impure_inputs": mutated,
            "wall_s": time.perf_counter() - started,
        }
        append_log(ws, "bench", slowdown=round(slowdown, 4), target=target, met=met, loops=loops, trials=len(o_samples))
        return result
    finally:
        orig.close()
        port.close()


def render_bench(ws, result):
    st = STYLE
    lines = []
    lines.append(st.bold("Benchmark: %s" % ws.get("name", "port")))
    lines.append("  original  %s" % _describe(ws["original"]))
    lines.append("  port      %s" % _describe(ws["port"]))
    lines.append("")
    lines.append(
        "  cases: %d    loops per trial: %s    trials: %d (median of alternating runs, warmup included)"
        % (result["cases"], "{:,}".format(result["loops"]), result["trials"])
    )
    lines.append("  target slowdown: >= %.2fx   (slowdown = port time / original time)" % result["target"])
    lines.append("")
    lines.append("  %-10s %12s %12s %14s" % ("side", "per call", "per pass", "relative"))
    lines.append(
        "  %-10s %12s %12s %14s"
        % ("original", human_time(result["original_call_s"]), human_time(result["original_pass_s"]), "1.00x")
    )
    lines.append(
        "  %-10s %12s %12s %14s"
        % (
            "port",
            human_time(result["port_call_s"]),
            human_time(result["port_pass_s"]),
            "%.2fx slower" % result["slowdown"],
        )
    )
    lines.append("")
    reported = [side for side in ("original", "port") if result.get(side + "_timing") == "reported"]
    if reported:
        lines.append(
            st.dim(
                "  note: %s timing is measured inside the bridge (call_ns reported with each response); "
                "the JSON round-trip is excluded for that side." % " and ".join(reported)
            )
        )
    if result["met"]:
        lines.append(st.green("Slowdown: %.2fx (port / original) — target %.2fx met." % (result["slowdown"], result["target"])))
    else:
        lines.append(st.red("Slowdown: %.2fx (port / original) — below target %.2fx." % (result["slowdown"], result["target"])))
    if result["port_unexpected_errors"]:
        lines.append(
            st.red(
                "  port raised on %d case(s) where the original returned; timing is not meaningful until diff passes."
                % result["port_unexpected_errors"]
            )
        )
    if result["impure_inputs"]:
        lines.append(st.yellow("  note: the function mutates its inputs; every timed call received fresh copies on both sides."))
    if max(result["noise_original"], result["noise_port"]) > 0.15:
        lines.append(
            st.yellow(
                "  note: noisy timing (spread %.0f%% original, %.0f%% port). Close other programs and rerun for a stable number."
                % (result["noise_original"] * 100, result["noise_port"] * 100)
            )
        )
    if result["trials"] == 1:
        lines.append(st.dim("  note: one pass already takes long, so a single trial was used."))
    return "\n".join(lines)


def _describe(spec):
    if spec.get("kind", "python") == "command":
        cmd = spec.get("command")
        if isinstance(cmd, (list, tuple)):
            cmd = " ".join(str(c) for c in cmd)
        return "command adapter: %s" % cmd
    if spec.get("module"):
        return "python module %s:%s" % (spec["module"], spec.get("callable", "main"))
    return "python %s:%s" % (spec.get("file"), spec.get("callable", "main"))
