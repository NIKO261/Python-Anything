"""Check saved verdicts without importing or executing the workspace."""
from __future__ import annotations

import hashlib
import os

from .util import read_json
from .workspace import cases_path, gate_path, port_source_path


def _digest(path):
    try:
        if not os.path.isfile(path):
            return None
        digest = hashlib.sha256()
        with open(path, "rb") as fh:
            for chunk in iter(lambda: fh.read(128 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest()
    except OSError:
        return None


def snapshot(ws):
    paths = {
        "port.json": ws["_file"],
        "cases.jsonl": cases_path(ws),
        "port source": port_source_path(ws),
    }
    original = ws["original"]
    if original.get("file"):
        paths["original source"] = os.path.join(ws["_repo"], original["file"])
    return {label: _digest(path) for label, path in paths.items()}


def changed_files(before, after):
    return sorted(key for key in before.keys() | after.keys() if before.get(key) != after.get(key))


def saved_gate(ws):
    """Return display status, historical report and changed file labels."""
    try:
        gate = read_json(gate_path(ws))
    except FileNotFoundError:
        return "not gated", None, []
    except (OSError, ValueError):
        return "unreadable gate.json", None, []
    if not isinstance(gate, dict) or gate.get("verdict") not in ("passed", "failed"):
        return "unreadable gate.json", None, []
    if gate.get("slowdown") is not None and not isinstance(gate["slowdown"], (int, float)):
        return "unreadable gate.json", None, []
    if "files" not in gate:
        return "unverified", gate, []
    if not isinstance(gate["files"], dict):
        return "unreadable gate.json", None, []
    changed = changed_files(gate["files"], snapshot(ws))
    return ("stale" if changed else gate["verdict"]), gate, changed
