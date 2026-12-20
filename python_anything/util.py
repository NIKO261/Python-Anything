"""Shared helpers: terminal styling, formatting and atomic file IO."""
from __future__ import annotations

import json
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path

VERSION = "0.1.0"

ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")


def _supports_color() -> bool:
    if os.environ.get("NO_COLOR"):
        return False
    if os.environ.get("FORCE_COLOR"):
        return True
    try:
        if not sys.stdout.isatty():
            return False
    except Exception:
        return False
    if os.name == "nt":
        return bool(
            os.environ.get("WT_SESSION")
            or os.environ.get("ANSICON")
            or os.environ.get("TERM_PROGRAM")
            or os.environ.get("TERM")
            or os.environ.get("ConEmuANSI")
        )
    return True


class Style:
    """ANSI styling that turns itself off when the terminal cannot show it."""

    def __init__(self, enabled=None):
        self.enabled = _supports_color() if enabled is None else bool(enabled)

    def _wrap(self, code, text):
        if not self.enabled:
            return text
        return "\x1b[" + code + "m" + text + "\x1b[0m"

    def bold(self, t):
        return self._wrap("1", t)

    def dim(self, t):
        return self._wrap("2", t)

    def red(self, t):
        return self._wrap("31", t)

    def green(self, t):
        return self._wrap("32", t)

    def yellow(self, t):
        return self._wrap("33", t)

    def cyan(self, t):
        return self._wrap("36", t)


STYLE = Style()


def set_style(enabled=None):
    """Force styling on/off (None restores auto detection)."""
    global STYLE
    STYLE = Style(enabled)


def strip_ansi(text: str) -> str:
    return ANSI_RE.sub("", text)


def ensure_utf8_stdio() -> None:
    """Best effort: make stdout/stderr tolerate Unicode on legacy code pages."""
    for name in ("stdout", "stderr"):
        stream = getattr(sys, name, None)
        if stream is None:
            continue
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


def human_time(seconds: float) -> str:
    if seconds < 0:
        return "-" + human_time(-seconds)
    if seconds < 1e-6:
        return "%.1f ns" % (seconds * 1e9)
    if seconds < 1e-3:
        return "%.2f us" % (seconds * 1e6)
    if seconds < 1.0:
        return "%.2f ms" % (seconds * 1e3)
    return "%.3f s" % seconds


def human_int(n: int) -> str:
    return "{:,}".format(int(n))


def pct(x: float, digits: int = 1) -> str:
    return ("%." + str(digits) + "f%%") % (x * 100.0)


def atomic_write_text(path, text: str, encoding: str = "utf-8") -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding=encoding, newline="\n") as fh:
            fh.write(text)
        os.replace(tmp, str(path))
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def dump_json(obj) -> str:
    return json.dumps(obj, indent=2, ensure_ascii=False)


def write_json(path, obj) -> None:
    atomic_write_text(path, dump_json(obj) + "\n")


def read_json(path):
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def write_jsonl(path, rows) -> None:
    lines = []
    for row in rows:
        lines.append(json.dumps(row, ensure_ascii=False, separators=(",", ":")))
    atomic_write_text(path, "\n".join(lines) + ("\n" if lines else ""))


def read_jsonl(path):
    rows = []
    with open(path, "r", encoding="utf-8") as fh:
        for lineno, raw in enumerate(fh, 1):
            raw = raw.strip()
            if not raw:
                continue
            try:
                rows.append(json.loads(raw))
            except json.JSONDecodeError as exc:
                raise ValueError("%s:%d: invalid JSON (%s)" % (path, lineno, exc))
    return rows


def relpath_posix(path, root) -> str:
    try:
        rel = os.path.relpath(os.fspath(path), os.fspath(root))
    except ValueError:
        return os.fspath(path).replace(os.sep, "/")
    return rel.replace(os.sep, "/")


def display_rel(path, start=None) -> str:
    """Relative path for display; falls back to the absolute path across Windows drives."""
    start = start or os.getcwd()
    try:
        return os.path.relpath(os.fspath(path), os.fspath(start))
    except ValueError:
        return os.path.abspath(os.fspath(path))


def is_under(path, root) -> bool:
    try:
        p = os.path.normcase(os.path.abspath(os.fspath(path)))
        r = os.path.normcase(os.path.abspath(os.fspath(root)))
        return os.path.commonpath([p, r]) == r
    except (ValueError, OSError):
        return False


_NORM_ADDR_RE = re.compile(r"0x[0-9a-fA-F]+")


def normalize_error_message(msg: str) -> str:
    return _NORM_ADDR_RE.sub("0xADDR", msg or "").strip()


def which(name: str):
    return shutil.which(name)


def plural(n: int, word: str, suffix: str = "s") -> str:
    return "%d %s%s" % (n, word, "" if n == 1 else suffix)


def truncate(text: str, width: int) -> str:
    """Middle-truncate text to width characters."""
    if width <= 3 or len(text) <= width:
        return text[:width]
    keep = width - 3
    left = (keep + 1) // 2
    right = keep - left
    return text[:left] + "..." + (text[-right:] if right else "")
