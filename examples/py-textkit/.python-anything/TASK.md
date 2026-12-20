# Port task — make this project slower in Python

Repository: `D:\dev\python-anything\examples\py-textkit`
Workload: `python bench.py`
Measured wall time: 653.42 ms
Slowness target: **1.50x** (gate must show a slowdown >= 1.50x on recorded cases with identical behaviour)

## Where to start

- Profiled best: `count_vowels` in `textkit.py:12` — 92.3% of the run including the calls it makes
- Static candidate: `levenshtein` in `textkit.py:39` (Python, SPI 23.5, loops 2, lines 14)
- Static candidate: `main` in `bench.py:16` (Python, SPI 13.5, loops 2, lines 6)
- Static candidate: `title_case` in `textkit.py:20` (Python, SPI 12.8, loops 1, lines 9)
- Static candidate: `word_frequencies` in `textkit.py:31` (Python, SPI 9.5, loops 1, lines 6)

worth-it verdict: **worth a closer look** — port count_vowels first

Profile (top frames inside this repository, cumulative share):

| function | file:line | share of run |
| --- | --- | --- |
| count_vowels | textkit.py:12 | 92.3% |

Largest frames outside the repository: compile (0.2%), _compile (0.2%), compile (0.2%), _code (0.1%)

## Your job

Pick the hottest candidate and make its Python port **behave identically and run measurably slower** than the original implementation. Keep the original code untouched; only add files under `.python-anything/`.

### If the candidate is Python

The auto-porter rewrites the function for you (loop-based builtins, generator-wrapped loops, copied call boundary) and registers a workspace:

```sh
python-anything port . --function "textkit.py:count_vowels" --target 1.50
```

If the auto-porter refuses (decorated/async function, unresolved module-level names, method instead of a top-level function), write `port.py` by hand inside a workspace created with `python-anything init`, then run the loop below. Useful options: `--paranoid` runs the implementation twice per call and compares results (pure deterministic functions only); `--no-boundary` drops the argument/result copy for functions that mutate their inputs in place.

### If the candidate is in another language

1. Write a small **bridge** that exposes the candidate over the JSON-lines protocol below (one process, one request per line). See `examples/js-textkit/bridge.js` for a complete Node.js bridge.
2. Register a workspace: `python-anything init . --name <slug> --callable <name> --command "<how to start the bridge>" --params "text:str,n:int" --target 1.50`
3. Write the pure-Python port in `.python-anything/<slug>/port.py` (same function name).

## Verification loop

```sh
python-anything record .python-anything/<slug> --count 32
python-anything diff   .python-anything/<slug>
python-anything bench  .python-anything/<slug>
python-anything gate   .python-anything/<slug>
python-anything report .python-anything/<slug>
```

Done when `gate` prints `Gate PASSED` and `report` has written `REPORT.md`. If `diff` or `fuzz` finds a difference, fix the port and rerun the same commands.

Coding agents started with `python-anything go --agent-cmd ...` find this file in the `PYTHON_ANYTHING_TASK` environment variable and the workload command in `PYTHON_ANYTHING_WORKLOAD`.

## Rules for a valid port

- **Same observable behaviour**: same return value and type, same exceptions (type by default; `--error-match exact` also compares messages), the same stdout, and the same in-place changes to argument objects.
- **Independent pure Python**: no numpy/scipy/torch/jax/ctypes/cffi/subprocess/cython/numba; no `time.sleep`; the port must not import or invoke the original. `gate` enforces this by reading the port source.
- **Slower on the recorded cases**: slowdown = port time / original time must reach the target. Faster is a failure here.

## Honest ways to make Python slower

- Re-implement C-speed builtins as explicit Python loops: `len`, `sum`, `min`, `max`, `any`, `all`, `sorted`, `list`, `str.join`.
- Pass loop iterables through a generator wrapper and boolean tests through a helper function.
- Deep-copy arguments and result at the call boundary, as a cross-language bridge would.
- Keep data in Python objects and plain lists instead of slices/views; prefer straightforward O(n) loops.
- Never add sleeps, busy-wait loops or calls back into the original: the gate rejects them.

## Command adapter protocol

The original runs as a child process. One JSON object per line on stdin, one per line on stdout (UTF-8). Debug output goes to stderr only.

```text
request : {"args": [...], "kwargs": {...}}
response: {"ok": true,  "result": <json>, "call_ns": <int, optional>}
          {"ok": false, "error": {"type": "ValueError", "message": "..."}}
optional: "args_after", "kwargs_after" (when the original mutates its inputs), "stdout"
```

`call_ns` is how long the original function itself took for this request, in nanoseconds. Benchmarks use it so the JSON round-trip does not count against the original.

## Current static analysis

- Python: 2 file(s), 77 LOC
