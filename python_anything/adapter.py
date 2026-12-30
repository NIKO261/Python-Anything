"""Load originals and ports, invoke them, and capture JSON-safe outcomes.

Two original kinds are supported:
  * python  - a callable in the repository (in-process).
  * command - any executable that speaks the line protocol on stdin/stdout:
              request : {"args": [...], "kwargs": {...}}
              response: {"ok": true, "result": ...}
                        {"ok": false, "error": {"type": "ValueError", "message": "..."}}
              Optional response fields: "args_after", "kwargs_after", "stdout".
"""
from __future__ import annotations

import contextlib
import copy
import importlib
import importlib.machinery
import importlib.util
import io
import json
import os
import re
import shlex
import subprocess
import sys
import threading

from . import values
from .inputs import safe_signature


class AdapterError(Exception):
    pass


class _Sink:
    def write(self, s):
        return len(s)

    def flush(self):
        pass

    def isatty(self):
        return False


_SINK = _Sink()
_LOAD_COUNTER = 0


def _unique_module_name(path):
    global _LOAD_COUNTER
    _LOAD_COUNTER += 1
    stem = re.sub(r"\W", "_", os.path.splitext(os.path.basename(path))[0])
    return "_pa_loaded_%d_%s" % (_LOAD_COUNTER, stem)


def load_callable_from_file(path, callable_name):
    path = os.path.abspath(path)
    if not os.path.isfile(path):
        raise FileNotFoundError("file not found: %s" % path)
    mod_name = _unique_module_name(path)
    spec = importlib.util.spec_from_file_location(mod_name, path)
    if spec is None or spec.loader is None:
        raise ImportError("cannot load Python file %s" % path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[mod_name] = module
    dirname = os.path.dirname(path)
    if dirname and dirname not in sys.path:
        sys.path.append(dirname)
    try:
        # Timestamp-based bytecode can survive an equal-size edit in the same second.
        if isinstance(spec.loader, importlib.machinery.SourceFileLoader):
            source = spec.loader.get_data(path)
            exec(compile(source, path, "exec", dont_inherit=True), module.__dict__)
        else:
            spec.loader.exec_module(module)
    except BaseException:
        sys.modules.pop(mod_name, None)
        raise
    try:
        obj = getattr(module, callable_name)
    except AttributeError:
        raise AdapterError("%s has no attribute %r" % (path, callable_name))
    return obj, module, path


def load_callable_from_module(module_name, callable_name, module_root):
    module_root = os.path.abspath(module_root)
    if module_root not in sys.path:
        sys.path.insert(0, module_root)
    try:
        module = importlib.import_module(module_name)
    except Exception as exc:
        raise AdapterError("cannot import %s from %s: %s: %s" % (module_name, module_root, type(exc).__name__, exc))
    obj = module
    for part in callable_name.split("."):
        try:
            obj = getattr(obj, part)
        except AttributeError:
            raise AdapterError("module %s has no attribute %r" % (module_name, callable_name))
    src = getattr(module, "__file__", None) or ""
    return obj, module, src


class PythonTarget:
    kind = "python"

    def __init__(self, fn, source_path, label="target"):
        self.fn = fn
        self.source_path = source_path
        self.label = label
        self.callable_name = getattr(fn, "__name__", "fn")
        self.signature = safe_signature(fn)
        self.quiet = False  # set True when the target never printed during warmup

    def describe(self):
        return "%s (%s)" % (self.callable_name, self.source_path)

    def _capture(self, args, kwargs):
        out_buf = io.StringIO()
        err_buf = io.StringIO()
        try:
            with contextlib.redirect_stdout(out_buf), contextlib.redirect_stderr(err_buf):
                result = self.fn(*args, **kwargs)
            return True, result, None, out_buf.getvalue()
        except Exception as exc:  # noqa: BLE001 - recording exceptions is the point
            return False, None, {"type": type(exc).__name__, "message": str(exc)}, out_buf.getvalue()

    def call(self, args, kwargs):
        ok, result, error, stdout = self._capture(args, kwargs)
        return {
            "ok": ok,
            "result": values.encode_value(result) if ok else None,
            "error": error,
            "stdout": stdout,
            "args_after": values.encode_value(args),
            "kwargs_after": values.encode_value(kwargs),
        }

    def call_quiet(self, args, kwargs):
        """Fast path for benchmarking: no encoding, no capture. Returns True when no exception."""
        if self.quiet:
            try:
                self.fn(*args, **kwargs)
                return True
            except Exception:  # noqa: BLE001
                return False
        try:
            with contextlib.redirect_stdout(_SINK), contextlib.redirect_stderr(_SINK):
                self.fn(*args, **kwargs)
            return True
        except Exception:  # noqa: BLE001
            return False

    def close(self):
        pass


class CommandTarget:
    kind = "command"

    def __init__(self, cmd, cwd, label="command"):
        self.cmd = list(cmd)
        self.cwd = cwd
        self.label = label
        self.source_path = " ".join(self.cmd)
        self.callable_name = os.path.basename(self.cmd[0])
        self.signature = None
        self.quiet = False
        self.proc = None
        self._err_lines = []
        self._err_thread = None
        self.last_call_ns = None

    def describe(self):
        return "`%s` (cwd %s)" % (" ".join(self.cmd), self.cwd)

    def _drain_stderr(self, stream):
        try:
            for line in stream:
                if len(self._err_lines) < 200:
                    self._err_lines.append(line.rstrip("\r\n"))
        except Exception:
            pass

    def stderr_tail(self, limit=8):
        if not self._err_lines:
            return "(stderr empty)"
        return " | ".join(self._err_lines[-limit:])

    def ensure_started(self):
        if self.proc is not None:
            return
        try:
            self.proc = subprocess.Popen(
                self.cmd,
                cwd=self.cwd,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
            )
        except OSError as exc:
            raise AdapterError("cannot start command adapter %r: %s" % (self.cmd, exc))
        self._err_thread = threading.Thread(target=self._drain_stderr, args=(self.proc.stderr,), daemon=True)
        self._err_thread.start()

    def call(self, args, kwargs):
        self.ensure_started()
        self.last_call_ns = None
        payload = json.dumps({"args": args, "kwargs": kwargs}, ensure_ascii=False)
        try:
            self.proc.stdin.write(payload + "\n")
            self.proc.stdin.flush()
        except (BrokenPipeError, OSError, ValueError) as exc:
            raise AdapterError(
                "command adapter closed its input (%s); exit code %s; stderr: %s"
                % (exc, self.proc.poll(), self.stderr_tail())
            )
        line = self.proc.stdout.readline()
        if not line:
            code = self.proc.poll()
            if code is None:
                try:
                    code = self.proc.wait(timeout=2)
                except Exception:
                    code = None
            raise AdapterError(
                "command adapter exited before answering (exit code %s); stderr: %s" % (code, self.stderr_tail())
            )
        try:
            resp = json.loads(line)
        except json.JSONDecodeError as exc:
            raise AdapterError(
                "command adapter wrote non-JSON on stdout: %r (%s). stdout is reserved for protocol lines; "
                "send debug output to stderr." % (line[:160], exc)
            )
        if not isinstance(resp, dict) or ("ok" not in resp):
            raise AdapterError("command adapter response must be an object with 'ok': got %r" % (line[:160],))
        call_ns = resp.get("call_ns")
        if isinstance(call_ns, bool) or not isinstance(call_ns, (int, float)) or call_ns <= 0:
            self.last_call_ns = None
        else:
            self.last_call_ns = int(call_ns)
        if resp.get("ok"):
            return {
                "ok": True,
                "result": resp.get("result"),
                "error": None,
                "stdout": resp.get("stdout", "") or "",
                "args_after": resp.get("args_after", values.encode_value(args)),
                "kwargs_after": resp.get("kwargs_after", values.encode_value(kwargs)),
            }
        err = resp.get("error")
        if isinstance(err, str):
            err = {"type": "Error", "message": err}
        if not isinstance(err, dict):
            err = {"type": "Error", "message": "adapter reported ok=false without an error"}
        err = {"type": str(err.get("type", "Error")), "message": str(err.get("message", ""))}
        return {
            "ok": False,
            "result": None,
            "error": err,
            "stdout": resp.get("stdout", "") or "",
            "args_after": resp.get("args_after", values.encode_value(args)),
            "kwargs_after": resp.get("kwargs_after", values.encode_value(kwargs)),
        }

    def call_quiet(self, args, kwargs):
        out = self.call(args, kwargs)
        return bool(out["ok"])

    def close(self):
        proc = self.proc
        if proc is None:
            return
        self.proc = None
        try:
            if proc.stdin:
                proc.stdin.close()
        except Exception:
            pass
        try:
            proc.wait(timeout=2)
        except Exception:
            try:
                proc.kill()
                proc.wait(timeout=2)
            except Exception:
                pass
        if self._err_thread is not None:
            try:
                self._err_thread.join(timeout=1)
            except Exception:
                pass
        for stream in (proc.stdout, proc.stderr):
            try:
                if stream is not None:
                    stream.close()
            except Exception:
                pass


def split_command(cmd):
    if isinstance(cmd, (list, tuple)):
        return [str(c) for c in cmd]
    if not cmd:
        return []
    return shlex.split(str(cmd), posix=True)


def make_target(spec, base_dir, cwd, label="target", module_root=None):
    if not isinstance(spec, dict):
        raise AdapterError("target spec must be an object, got %r" % (spec,))
    kind = spec.get("kind", "python")
    if kind == "python":
        if spec.get("file"):
            f = spec["file"]
            path = f if os.path.isabs(f) else os.path.normpath(os.path.join(base_dir, f))
            fn, _module, src_path = load_callable_from_file(path, spec.get("callable", "main"))
            return PythonTarget(fn, src_path, label)
        if spec.get("module"):
            fn, _module, src_path = load_callable_from_module(
                spec["module"], spec.get("callable", "main"), module_root or cwd
            )
            return PythonTarget(fn or _module, src_path, label)
        raise AdapterError("python target needs 'file' or 'module'")
    if kind == "command":
        cmd = split_command(spec.get("command"))
        if not cmd:
            raise AdapterError("command target needs a non-empty 'command'")
        return CommandTarget(cmd, cwd, label)
    raise AdapterError("unknown target kind %r" % kind)


def load_original(ws):
    return make_target(ws["original"], ws["_repo"], ws["_repo"], "original", module_root=ws["_repo"])


def load_port(ws):
    spec = dict(ws["port"])
    spec.setdefault("kind", "python")
    return make_target(spec, ws["_dir"], ws["_repo"], "port", module_root=ws["_repo"])
