"""worth-it: would porting this function to Python actually slow the run?

Math: if a function takes fraction p of the whole run, and its Python port is
s times slower than the original implementation, the whole run becomes
    1 + p * (s - 1)
times slower. There is no finite ceiling without choosing s.
"""
from __future__ import annotations

import os

from .profiling import WorkloadError, profile_workload, run_workload
from .scanner import scan_repo
from .util import STYLE, human_time, pct

S_FACTORS = (2, 5, 10, 50)


def whole_run_slowdown(p, s):
    return 1.0 + p * (s - 1.0)


def min_port_slowdown(p, target):
    if p <= 0:
        return float("inf")
    return 1.0 + (target - 1.0) / p


def _verdict(share, target):
    if share <= 0:
        return "keep the original"
    need = min_port_slowdown(share, target)
    if need <= 3.0:
        return "worth a closer look"
    if need <= 25.0:
        return "possible, but the port has to be much slower"
    return "keep the original"


def analyze_workload(repo, workload, target=1.3, profile=True):
    repo = os.path.abspath(repo)
    if not os.path.isdir(repo):
        raise WorkloadError("no such directory: %s" % repo)
    if not workload:
        raise WorkloadError("no workload given: put the command after --, for example: -- python bench.py")
    wall_s, _code, _out = run_workload(repo, workload)
    profile_data, note = (None, "profiling disabled") if not profile else profile_workload(repo, workload)
    result = {
        "repo": repo,
        "workload": [str(c) for c in workload],
        "target": float(target),
        "wall_s": wall_s,
        "profiler": None,
        "profile_total_s": None,
        "profile_note": note,
        "entries": [],
        "candidates": [],
        "other_top": [],
        "best": None,
        "best_unit": None,
        "verdict": "inconclusive",
        "verdict_detail": "",
        "min_port_slowdown": None,
        "table": [],
    }
    if profile_data is None:
        return result
    entries = profile_data["entries"]
    result["profiler"] = profile_data["profiler"]
    result["profile_total_s"] = profile_data["total_s"]
    result["profile_note"] = None
    entry_file = profile_data.get("entry_file")
    for e in entries:
        e["workload_entry"] = bool(entry_file and e["file"] == entry_file)
    all_repo = sorted([e for e in entries if e["in_repo"] and e["share"] > 0], key=lambda e: -e["cum_s"])
    # The workload script (bench.py, bench.js, ...) is the harness, not the
    # library under test: recommend porting real project code, not the harness.
    repo_entries = [e for e in all_repo if not e["workload_entry"]]
    if not repo_entries:
        repo_entries = all_repo
    result["workload_entry_file"] = entry_file
    other_entries = sorted(
        [e for e in entries if not e["in_repo"] and e["share"] > 0], key=lambda e: -e["cum_s"]
    )
    result["entries"] = repo_entries
    result["candidates"] = repo_entries[:8]
    result["other_top"] = other_entries[:5]

    unit_map = {}
    try:
        scan = scan_repo(repo)
        for u in scan.units:
            unit_map[(u.path, u.lineno)] = u
            unit_map.setdefault((u.path, u.name), u)
    except Exception:  # noqa: BLE001
        pass

    if repo_entries:
        best = dict(repo_entries[0])
        unit = unit_map.get((best["file"], best["lineno"])) or unit_map.get((best["file"], best["name"]))
        best["spi"] = unit.spi if unit else None
        result["best"] = best
        result["best_unit"] = unit.to_dict() if unit else None
        p = float(best["share"])
        need = min_port_slowdown(p, target)
        result["min_port_slowdown"] = need if need != float("inf") else None
        result["table"] = [
            {"s": s, "whole_run": whole_run_slowdown(p, s)} for s in S_FACTORS
        ]
        result["verdict"] = _verdict(p, target)
        if result["verdict"] == "worth a closer look":
            result["verdict_detail"] = "port %s first" % best["name"]
        elif result["verdict"] == "possible, but the port has to be much slower":
            result["verdict_detail"] = (
                "reaching %.2fx needs a port of %s that is at least %.1fx slower than the original implementation"
                % (target, best["name"], need)
            )
        else:
            result["verdict_detail"] = (
                "reaching %.2fx would need a port of %s that is at least %.0fx slower than the original implementation; "
                "look for a hotter candidate" % (target, best["name"], need)
            )
    else:
        result["verdict"] = "keep the original"
        if entries:
            result["verdict_detail"] = (
                "no function in this repository shows up in the profile; the time goes to start-up, I/O or dependency code"
            )
        else:
            result["verdict_detail"] = "the profile contained no measurable functions"
    return result


def render_worthit(result):
    st = STYLE
    target = result["target"]
    lines = []
    title = "Is Python worth it? %s" % result["verdict"].capitalize()
    if result["verdict"] == "worth a closer look":
        lines.append(st.green(st.bold(title)))
    elif result["verdict"] == "keep the original":
        lines.append(st.yellow(st.bold(title)))
    else:
        lines.append(st.bold(title))
    lines.append("")
    lines.append("Measured: %s wall for `%s`" % (human_time(result["wall_s"]), " ".join(result["workload"])))
    if result["profiler"]:
        key = "Python cProfile" if "Python" in result["profiler"] else "Node.js --cpu-prof"
        lines.append(
            "Profile: %s, %s under the profiler (shares are what matter, not the absolute time)"
            % (key, human_time(result["profile_total_s"] or 0.0))
        )
    else:
        lines.append(st.dim("Profile: not available — %s" % (result["profile_note"] or "unknown reason")))
    lines.append("")
    best = result["best"]
    if best:
        extra = ""
        if best.get("spi") is not None:
            extra = ", SPI %.1f" % best["spi"]
        lines.append(
            st.bold("Best candidate: ")
            + "%s (%s:%d%s), %s of the run including the calls it makes"
            % (best["name"], best["file"], best["lineno"], extra, pct(best["share"]))
        )
        lines.append(st.dim("  whole-run slowdown = 1 + p * (s - 1), p = share of the candidate, s = how much slower its Python port is"))
        lines.append("")
        lines.append("  %-26s %s" % ("if the Python port is", "the whole run becomes"))
        for row in result["table"]:
            lines.append("  %-26s %.2fx slower" % ("%dx slower" % row["s"], row["whole_run"]))
        lines.append("")
        need = result["min_port_slowdown"]
        if need is not None:
            lines.append(
                "  Target %.2fx: the port of %s must be at least %.2fx slower than the original implementation."
                % (target, best["name"], need)
            )
        lines.append("")
        lines.append(st.bold("Verdict: ") + result["verdict_detail"])
        if best["file"].endswith(".py"):
            lines.append("  python-anything port . --function \"%s:%s\"" % (best["file"], best["name"]))
        else:
            lines.append("  python-anything go . -- %s   (writes a port task with the bridge protocol)" % " ".join(result["workload"]))
    elif result["profiler"]:
        lines.append(st.bold("Verdict: ") + result["verdict_detail"])
        if result["other_top"]:
            lines.append("")
            lines.append("Where the time went instead:")
            for e in result["other_top"]:
                lines.append("  %-28s %s  %s" % (e["name"], pct(e["share"]), st.dim(e["file"])))
    else:
        lines.append(st.bold("Verdict: ") + "inconclusive — no profile")
        lines.append(result["verdict_detail"])
        lines.append("")
        lines.append("Run this on a Python or Node.js workload to measure a share, or use 'python-anything analyze .' for the static plan.")
    lines.append("")
    if len(result["candidates"]) > 1:
        lines.append(st.bold("Other candidates in this repository"))
        for e in result["candidates"][1:]:
            lines.append("  %-28s %s  %s:%d" % (e["name"], pct(e["share"]), e["file"], e["lineno"]))
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"
