"""Run a workload and find where its time goes.

Automatic profiling covers Python commands (cProfile, built in) and Node.js
commands (node --cpu-prof, writes a .cpuprofile JSON). Anything else is timed
but not profiled.
"""
from __future__ import annotations

import json
import os
import pstats
import re
import shutil
import subprocess
import tempfile
import time
import urllib.parse

from .util import is_under, relpath_posix


class WorkloadError(Exception):
    pass


def detect_workload_kind(cmd):
    if not cmd:
        return None
    base = os.path.basename(str(cmd[0])).lower()
    if base.endswith(".exe"):
        base = base[:-4]
    if base == "python" or base.startswith("python3") or re.fullmatch(r"python\d+(\.\d+)*", base):
        return "python"
    if base in ("node", "nodejs"):
        return "node"
    return None


def _tail(text, lines=12):
    if not text:
        return ""
    rows = text.strip().splitlines()
    return "\n".join(rows[-lines:])


def run_workload(repo, cmd):
    """Run the workload once, returning (wall_seconds, returncode, output)."""
    t0 = time.perf_counter()
    try:
        proc = subprocess.run(
            cmd,
            cwd=repo,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
    except OSError as exc:
        raise WorkloadError("cannot start workload %r: %s" % (cmd, exc))
    wall = time.perf_counter() - t0
    if proc.returncode != 0:
        raise WorkloadError(
            "workload exited with code %d: %s\n%s" % (proc.returncode, " ".join(cmd), _tail(proc.stdout))
        )
    return wall, proc.returncode, proc.stdout or ""


def _split_python_args(rest):
    """Split python flags that precede the script / -m / -c argument."""
    flags = []
    i = 0
    while i < len(rest):
        tok = rest[i]
        if tok == "-m" or tok == "-c" or not tok.startswith("-"):
            return flags, rest[i:]
        flags.append(tok)
        if tok in ("-W", "-X", "-Q"):
            if i + 1 < len(rest):
                flags.append(rest[i + 1])
                i += 1
        i += 1
    return flags, []


def profile_python(repo, cmd, tmpdir):
    prof_path = os.path.join(tmpdir, "python.prof")
    flags, tail = _split_python_args([str(c) for c in cmd[1:]])
    if not tail:
        return None, "python command has no script or -m argument to profile"
    if tail[0] == "-c":
        return None, "python -c commands cannot be profiled automatically"
    prof_cmd = [cmd[0]] + flags + ["-m", "cProfile", "-o", prof_path] + tail
    try:
        proc = subprocess.run(
            prof_cmd,
            cwd=repo,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
    except OSError as exc:
        return None, "cannot run cProfile: %s" % exc
    if proc.returncode != 0 or not os.path.isfile(prof_path):
        return None, "profiled run failed (exit %d): %s" % (proc.returncode, _tail(proc.stdout, 6))
    try:
        entries, total = parse_pstats(prof_path, repo)
    except Exception as exc:  # noqa: BLE001
        return None, "cannot read cProfile output: %s: %s" % (type(exc).__name__, exc)
    entry_file = None
    if tail[0] != "-m":
        script = tail[0]
        abs_script = os.path.abspath(script if os.path.isabs(script) else os.path.join(repo, script))
        if os.path.isfile(abs_script) and is_under(abs_script, repo):
            entry_file = relpath_posix(abs_script, repo)
    return {"entries": entries, "total_s": total, "profiler": "Python cProfile", "entry_file": entry_file}, None


def parse_pstats(prof_path, repo_root):
    stats = pstats.Stats(prof_path)
    total = float(getattr(stats, "total_tt", 0.0) or 0.0)
    repo_root = os.path.abspath(repo_root)
    entries = []
    for (filename, lineno, name), values in stats.stats.items():
        _cc, _nc, tt, ct, _callers = values
        if not name or (name.startswith("<") and name not in ("<lambda>",)):
            continue
        if not filename or filename.startswith("<") or filename == "~":
            continue
        if not os.path.isabs(filename):
            candidate = os.path.abspath(os.path.join(repo_root, filename))
        else:
            candidate = os.path.abspath(filename)
        in_repo = os.path.isfile(candidate) and is_under(candidate, repo_root)
        entries.append(
            {
                "name": name,
                "file": relpath_posix(candidate, repo_root) if in_repo else candidate.replace(os.sep, "/"),
                "abs_file": candidate,
                "lineno": int(lineno or 0),
                "cum_s": float(ct),
                "self_s": float(tt),
                "share": (float(ct) / total) if total > 0 else 0.0,
                "in_repo": in_repo,
            }
        )
    return entries, total


def _node_url_to_path(url):
    if not url or not url.startswith("file://"):
        return None
    parsed = urllib.parse.urlparse(url)
    path = urllib.parse.unquote(parsed.path)
    if os.name == "nt" and re.match(r"^/[A-Za-z]:", path):
        path = path[1:]
    return os.path.abspath(path)


def profile_node(repo, cmd, tmpdir):
    prof_dir = os.path.join(tmpdir, "node-prof")
    os.makedirs(prof_dir, exist_ok=True)
    prof_cmd = [cmd[0], "--cpu-prof", "--cpu-prof-dir", prof_dir, "--cpu-prof-name", "node.cpuprofile"] + [
        str(c) for c in cmd[1:]
    ]
    try:
        proc = subprocess.run(
            prof_cmd,
            cwd=repo,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
    except OSError as exc:
        return None, "cannot run node --cpu-prof: %s" % exc
    prof_path = os.path.join(prof_dir, "node.cpuprofile")
    if proc.returncode != 0 or not os.path.isfile(prof_path):
        return None, "profiled node run failed (exit %d): %s" % (proc.returncode, _tail(proc.stdout, 6))
    try:
        entries, total = parse_node_profile(prof_path, repo)
    except Exception as exc:  # noqa: BLE001
        return None, "cannot read node cpuprofile: %s: %s" % (type(exc).__name__, exc)
    entry_file = None
    for token in [str(c) for c in cmd[1:]]:
        if token.startswith("-"):
            continue
        abs_script = os.path.abspath(token if os.path.isabs(token) else os.path.join(repo, token))
        if os.path.isfile(abs_script) and is_under(abs_script, repo):
            entry_file = relpath_posix(abs_script, repo)
        break
    return {"entries": entries, "total_s": total, "profiler": "Node.js --cpu-prof", "entry_file": entry_file}, None


def parse_node_profile(prof_path, repo_root):
    with open(prof_path, "r", encoding="utf-8") as fh:
        data = json.load(fh)
    nodes = data.get("nodes") or []
    by_id = {n["id"]: n for n in nodes if isinstance(n, dict) and "id" in n}
    samples = data.get("samples") or []
    deltas = data.get("timeDeltas") or []
    self_us = {}
    total_us = 0
    for i, sid in enumerate(samples):
        dt = deltas[i] if i < len(deltas) else 0
        try:
            dt = int(dt)
        except (TypeError, ValueError):
            dt = 0
        if dt < 0:
            dt = 0
        self_us[sid] = self_us.get(sid, 0) + dt
        total_us += dt
    if total_us <= 0:
        return [], 0.0
    child_ids = set()
    for n in nodes:
        for c in n.get("children") or []:
            child_ids.add(c)
    roots = [n["id"] for n in by_id.values() if n["id"] not in child_ids]
    cum = {}
    for root in roots:
        stack = [(root, False)]
        while stack:
            nid, processed = stack.pop()
            if processed:
                total = self_us.get(nid, 0)
                for c in by_id.get(nid, {}).get("children") or []:
                    total += cum.get(c, 0)
                cum[nid] = total
            else:
                stack.append((nid, True))
                for c in by_id.get(nid, {}).get("children") or []:
                    if c not in cum:
                        stack.append((c, False))
    repo_root = os.path.abspath(repo_root)
    agg_self = {}
    agg_cum = {}
    meta = {}
    skip_names = {"", "(root)", "(program)", "(idle)", "(garbage collector)"}
    for nid, node in by_id.items():
        frame = node.get("callFrame") or {}
        name = frame.get("functionName") or "(anonymous)"
        if name in skip_names:
            continue
        url = frame.get("url") or ""
        path = _node_url_to_path(url)
        if path is not None:
            in_repo = os.path.isfile(path) and is_under(path, repo_root)
            file_label = relpath_posix(path, repo_root) if in_repo else path.replace(os.sep, "/")
            lineno = int(frame.get("lineNumber", -1)) + 1
        else:
            in_repo = False
            file_label = url or "(node internal)"
            lineno = 0
        key = (name, file_label, lineno)
        self_ticks = self_us.get(nid, 0)
        cum_ticks = cum.get(nid, 0)
        agg_self[key] = agg_self.get(key, 0) + self_ticks
        if cum_ticks > agg_cum.get(key, 0):
            agg_cum[key] = cum_ticks
        meta[key] = {"in_repo": in_repo, "abs_file": path or ""}
    entries = []
    for key, cum_ticks in agg_cum.items():
        name, file_label, lineno = key
        self_ticks = agg_self.get(key, 0)
        entries.append(
            {
                "name": name,
                "file": file_label,
                "abs_file": meta[key]["abs_file"],
                "lineno": lineno,
                "cum_s": cum_ticks / 1e6,
                "self_s": self_ticks / 1e6,
                "share": min(1.0, cum_ticks / float(total_us)),
                "in_repo": meta[key]["in_repo"],
            }
        )
    return entries, total_us / 1e6


def profile_workload(repo, cmd):
    """Profile the workload if its command is Python or Node.js; returns a profile dict or None."""
    kind = detect_workload_kind(cmd)
    if kind not in ("python", "node"):
        return None, "automatic profiling covers Python and Node.js workloads only"
    tmpdir = tempfile.mkdtemp(prefix="python-anything-")
    try:
        if kind == "python":
            result, note = profile_python(repo, cmd, tmpdir)
        else:
            result, note = profile_node(repo, cmd, tmpdir)
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)
    return result, note
