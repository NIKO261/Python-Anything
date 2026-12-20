"""Shared helpers for the unittest suite."""
import os
import subprocess
import sys

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
    return path


def read(path):
    with open(path, "r", encoding="utf-8") as fh:
        return fh.read()


def run_cli(*args, cwd=None):
    env = dict(os.environ)
    env["PYTHONPATH"] = REPO_ROOT + os.pathsep + env.get("PYTHONPATH", "")
    env["NO_COLOR"] = "1"
    env.pop("FORCE_COLOR", None)
    proc = subprocess.run(
        [sys.executable, "-m", "python_anything"] + [str(a) for a in args],
        cwd=cwd or REPO_ROOT,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=240,
    )
    return proc.returncode, proc.stdout, proc.stderr


BRIDGE_SCRIPT = r'''"""Minimal command adapter used by tests: JSON lines on stdin/stdout."""
import json
import sys
import time

sys.stdin.reconfigure(encoding="utf-8")
sys.stdout.reconfigure(encoding="utf-8")


def add_all(values):
    return sum(values)


def join_words(words, sep=" "):
    return sep.join(words)


def main():
    fn = {"add_all": add_all, "join_words": join_words}[sys.argv[1]]
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        request = json.loads(line)
        args = request.get("args") or []
        kwargs = request.get("kwargs") or {}
        start = time.perf_counter_ns()
        try:
            result = fn(*args, **kwargs)
            elapsed = time.perf_counter_ns() - start
            response = {"ok": True, "result": result, "call_ns": elapsed}
        except Exception as exc:  # noqa: BLE001
            response = {"ok": False, "error": {"type": type(exc).__name__, "message": str(exc)}}
        sys.stdout.write(json.dumps(response, ensure_ascii=False) + "\n")
        sys.stdout.flush()


if __name__ == "__main__":
    main()
'''
