"""Render the migration plan produced by scanner.scan_repo."""
from __future__ import annotations

import os
import re

from .util import STYLE, human_int, pct, relpath_posix, strip_ansi, truncate

_IO_RISK_RE = re.compile(
    r"\b(open\s*\(|readFile|writeFile|fs\.|std::fs|os\.Open|os\.ReadFile|ioutil\.|File\.open|fopen|ifstream|ofstream)\b"
)
_THREAD_RISK_RE = re.compile(
    r"\b(threading|Thread\b|multiprocessing|concurrent\.futures|tokio::spawn|std::thread|pthread|go\s+func|synchronized|std::async)\b"
)
_FFI_RISK_RE = re.compile(
    r'\b(ctypes\b|cffi\b|unsafe\s*\{|extern\s+"C"|__asm__|asm\s*\(|napi_|pyo3|libc::)'
)


def collect_risks(scan):
    """Look through scanned files for things a pure-Python port cannot reproduce."""
    io_files, thread_files, ffi_files = [], [], []
    for rel in scan.files_scanned:
        abs_path = os.path.join(scan.root, rel)
        try:
            with open(abs_path, "r", encoding="utf-8", errors="replace") as fh:
                text = fh.read(MAX_READ)
        except OSError:
            continue
        if _THREAD_RISK_RE.search(text):
            thread_files.append(rel)
        if _FFI_RISK_RE.search(text):
            ffi_files.append(rel)
        if _IO_RISK_RE.search(text):
            io_files.append(rel)
    risks = []
    if thread_files:
        risks.append(
            "%d file(s) use threads or concurrency (%s): a Python port runs on one thread unless you add threads; "
            "behaviour under concurrency is not covered by recordings." % (len(thread_files), _sample(thread_files))
        )
    if ffi_files:
        risks.append(
            "%d file(s) use FFI, unsafe code or native calls (%s): a pure-Python port cannot call those directly."
            % (len(ffi_files), _sample(ffi_files))
        )
    if io_files:
        risks.append(
            "%d file(s) do file or network I/O (%s): recording runs the real code — work on a copy and use synthetic data."
            % (len(io_files), _sample(io_files))
        )
    thin = sum(1 for u in scan.units if "no-loops" in u.flags)
    if thin:
        risks.append(
            "%d unit(s) contain no loops: they are usually thin wrappers with a low slowness ceiling." % thin
        )
    regex_units = sum(1 for u in scan.units if u.confidence == "regex")
    if regex_units:
        risks.append(
            "%d unit(s) were extracted with patterns (non-Python languages): line counts, loop depth and SPI are estimates."
            % regex_units
        )
    return risks


MAX_READ = 512 * 1024


def _sample(items, limit=3):
    shown = ", ".join(items[:limit])
    if len(items) > limit:
        shown += ", ..."
    return shown


def _lang_summary(scan):
    parts = []
    for lang, info in sorted(scan.languages.items(), key=lambda kv: (-kv[1]["loc"], kv[0])):
        parts.append("%s %d file%s, %s LOC" % (lang, info["files"], "" if info["files"] == 1 else "s", human_int(info["loc"])))
    return "; ".join(parts) if parts else "no source files"


def render_analysis(scan, top=25):
    st = STYLE
    lines = []
    lines.append(
        st.bold("Repository: ") + scan.root + st.dim("  (%s files, %s LOC; %s)" % (
            human_int(scan.total_files), human_int(scan.total_loc), _lang_summary(scan)
        ))
    )
    lines.append("")
    lines.append(st.bold("Migration plan — port to Python, slow it down"))
    lines.append("")
    if not scan.units:
        lines.append("No functions found in a supported language.")
        if scan.notes:
            for note in scan.notes[:10]:
                lines.append(st.dim("  note: " + note))
        return "\n".join(lines)
    shown = scan.units[:top]
    headers = ["#", "unit", "lang", "lines", "loops", "br", "calls", "SPI", "flags"]
    rows = []
    for i, u in enumerate(shown, 1):
        rows.append(
            [
                str(i),
                "%s:%s" % (u.path, u.qual),
                u.lang,
                str(u.lines),
                str(u.loops),
                str(u.branches),
                str(u.calls),
                "%.1f" % u.spi,
                ", ".join(f for f in u.flags if not f.startswith("loop-depth")) + (
                    (" loop-depth %d" % u.loop_depth) if u.loop_depth >= 2 and "loop-depth %d" % u.loop_depth not in u.flags else ""
                ),
            ]
        )
    widths = []
    for col in range(len(headers)):
        w = max([len(headers[col])] + [len(r[col]) for r in rows])
        if headers[col] == "unit":
            w = min(w, 52)
        widths.append(w)
    fmt = "  " + "  ".join("%-" + str(w) + "s" for w in widths)
    lines.append(st.dim(fmt % tuple(headers)))
    for r in rows:
        r = list(r)
        r[1] = truncate(r[1], widths[1])
        lines.append("  " + "  ".join(("%-" + str(widths[c]) + "s") % r[c] for c in range(len(r))).rstrip())
    if len(scan.units) > top:
        lines.append(st.dim("  ... %d more unit(s); use --top N or --json" % (len(scan.units) - top)))
    lines.append("")
    risks = collect_risks(scan)
    if risks:
        lines.append(st.bold("Risks and notes"))
        for risk in risks:
            lines.append("  - " + risk)
        lines.append("")
    if scan.notes:
        lines.append(st.bold("Scan notes"))
        for note in scan.notes[:10]:
            lines.append("  - " + note)
        lines.append("")
    best = scan.units[0]
    lines.append(st.bold("Next"))
    lines.append("  Is it worth it?      python-anything worth-it . -- <your workload>")
    if best.lang == "Python":
        lines.append("  Rewrite the top one  python-anything port . --function \"%s:%s\"" % (best.path, best.name))
    lines.append("  Prepare a port task  python-anything go . -- <your workload>")
    return "\n".join(lines)
