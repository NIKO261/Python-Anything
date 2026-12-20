"""Port workspaces: <repo>/.python-anything/<name>/ holds port.json, cases and reports."""
from __future__ import annotations

import datetime
import json
import os
import re
import time

from .util import read_json, write_json, atomic_write_text

WS_DIRNAME = ".python-anything"
PORT_FILENAME = "port.json"
CASES_FILENAME = "cases.jsonl"
GATE_FILENAME = "gate.json"
REPORT_FILENAME = "REPORT.md"
LOG_FILENAME = "audit.jsonl"


class WorkspaceError(Exception):
    pass


def utcnow_iso():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sanitize_name(name):
    s = re.sub(r"[^A-Za-z0-9._-]+", "-", str(name or "")).strip("-._")
    return s or "port"


def workspaces_root(repo):
    return os.path.join(os.path.abspath(repo), WS_DIRNAME)


def is_ws_dir(path):
    return os.path.isdir(path) and os.path.isfile(os.path.join(path, PORT_FILENAME))


def load_ws(ws_dir):
    ws_dir = os.path.abspath(ws_dir)
    cfg_path = os.path.join(ws_dir, PORT_FILENAME)
    if not os.path.isfile(cfg_path):
        raise WorkspaceError("%s is not a port workspace (missing %s)" % (ws_dir, PORT_FILENAME))
    try:
        cfg = read_json(cfg_path)
    except (OSError, ValueError) as exc:
        raise WorkspaceError("cannot read %s: %s" % (cfg_path, exc))
    if not isinstance(cfg, dict) or "original" not in cfg or "port" not in cfg:
        raise WorkspaceError("%s is missing 'original' or 'port'" % cfg_path)
    cfg["_dir"] = ws_dir
    cfg["_file"] = cfg_path
    repo_root = cfg.get("repo_root") or os.path.join("..", "..")
    cfg["_repo"] = os.path.normpath(os.path.join(ws_dir, repo_root))
    cfg.setdefault("name", os.path.basename(ws_dir))
    cfg.setdefault("target_slowdown", 1.5)
    return cfg


def save_ws(cfg):
    clean = {k: v for k, v in cfg.items() if not k.startswith("_")}
    path = cfg.get("_file") or os.path.join(cfg["_dir"], PORT_FILENAME)
    write_json(path, clean)


def ws_path(ws, *parts):
    return os.path.join(ws["_dir"], *parts)


def port_source_path(ws):
    spec = ws["port"]
    if spec.get("file"):
        f = spec["file"]
        return f if os.path.isabs(f) else os.path.normpath(os.path.join(ws["_dir"], f))
    return os.path.join(ws["_dir"], "port.py")


def cases_path(ws):
    return ws_path(ws, CASES_FILENAME)


def gate_path(ws):
    return ws_path(ws, GATE_FILENAME)


def report_path(ws):
    return ws_path(ws, REPORT_FILENAME)


def append_log(ws, action, **fields):
    entry = {"at": utcnow_iso(), "action": action}
    entry.update(fields)
    path = ws_path(ws, LOG_FILENAME)
    try:
        with open(path, "a", encoding="utf-8", newline="\n") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except OSError:
        pass


def list_workspaces(repo):
    root = workspaces_root(repo)
    out = []
    if not os.path.isdir(root):
        return out
    for entry in sorted(os.listdir(root)):
        d = os.path.join(root, entry)
        if is_ws_dir(d):
            try:
                out.append(load_ws(d))
            except WorkspaceError:
                continue
    return out


def resolve_ws(path, name=None):
    """Accept a workspace dir, a port.json file, or a repo dir (+ optional workspace name)."""
    if path is None:
        path = "."
    path = os.path.abspath(path)
    if os.path.isfile(path):
        if os.path.basename(path) == PORT_FILENAME:
            return load_ws(os.path.dirname(path))
        raise WorkspaceError("%s is a file, not a port workspace" % path)
    if not os.path.isdir(path):
        raise WorkspaceError("no such directory: %s" % path)
    if is_ws_dir(path) and not name:
        return load_ws(path)
    root = workspaces_root(path)
    if os.path.isdir(root):
        if name:
            cand = os.path.join(root, name)
            if is_ws_dir(cand):
                return load_ws(cand)
            raise WorkspaceError("no workspace named %r in %s" % (name, root))
        found = list_workspaces(path)
        if len(found) == 1:
            return found[0]
        if len(found) > 1:
            names = ", ".join(w["name"] for w in found)
            raise WorkspaceError(
                "multiple workspaces in %s (%s): pass the workspace path or --name" % (root, names)
            )
    raise WorkspaceError(
        "no port workspace in %s — create one with 'python-anything port' or 'python-anything init'" % path
    )


def create_workspace(repo, name, original_spec, callable_name, port_file="port.py", target=1.5, params=None, extra=None):
    repo = os.path.abspath(repo)
    if not os.path.isdir(repo):
        raise WorkspaceError("repository directory does not exist: %s" % repo)
    name = sanitize_name(name)
    ws_dir = os.path.join(workspaces_root(repo), name)
    os.makedirs(ws_dir, exist_ok=True)
    cfg = {
        "version": 1,
        "name": name,
        "repo_root": os.path.relpath(repo, ws_dir).replace(os.sep, "/"),
        "original": original_spec,
        "port": {"file": port_file, "callable": callable_name},
        "target_slowdown": float(target),
        "created_at": utcnow_iso(),
    }
    if params:
        cfg["params"] = params
    if extra:
        for k, v in extra.items():
            if v is not None:
                cfg[k] = v
    cfg["_dir"] = ws_dir
    cfg["_file"] = os.path.join(ws_dir, PORT_FILENAME)
    cfg["_repo"] = repo
    save_ws(cfg)
    append_log(cfg, "create", original=original_spec, target=float(target))
    return cfg
