<p align="center">
  <img src="docs/assets/logo.svg" width="140" height="140" alt="Python Anything snail">
</p>

<h1 align="center">Python Anything</h1>

<p align="center"><b>Port any program to Python. Make it slower.</b></p>

<p align="center">
  <a href="#install"><img src="https://img.shields.io/badge/python-3.9%2B-3776AB?style=flat&labelColor=111111&logo=python&logoColor=FFD43B" alt="Python 3.9+"></a>
  <a href="pyproject.toml"><img src="https://img.shields.io/badge/dependencies-0-2ea44f?style=flat&labelColor=111111" alt="Zero dependencies"></a>
  <a href="https://github.com/NIKO261/Python-Anything/stargazers"><img src="https://img.shields.io/github/stars/NIKO261/Python-Anything?style=flat&labelColor=111111&colorB=3776AB&label=stars" alt="GitHub stars"></a>
  <a href="#license"><img src="https://img.shields.io/badge/license-MIT-3776AB?style=flat&labelColor=111111" alt="MIT license"></a>
</p>

Python Anything records what a program does, replays the same inputs against a Python port, benchmarks both sides and gates the result. Here a port **passes** only when its behaviour is identical **and** it is measurably *slower* than the original implementation. Run it locally with or without a coding agent. No account, no telemetry, no third-party packages — Python 3.9+ standard library only.

It is the parody counterpart of [rust-anything](https://github.com/erkamyaman/rust-anything): that project checks that a Rust port is faithful and fast, this one checks that a Python port is faithful and slow. The joke is real software — a tested CLI that records, replays, fuzzes, benchmarks and gates.

<table>
<tr>
<td width="33%" valign="top">
<b>Python Anything</b><br>
The CLI. Record the original, replay it against Python, gate the result.<br>
<a href="#install">Install</a>
</td>
<td width="33%" valign="top">
<b>Slow-porter</b><br>
Rewrites a top-level Python function into an equivalent, slower Python function, then records, diffs, benchmarks and gates it.<br>
<a href="#quick-start-1--rewrite-a-python-function-automatically">Try it</a>
</td>
<td width="33%" valign="top">
<b>Command adapters</b><br>
Keep the original in Node.js or any other language behind a JSON-lines bridge and prove the Python port matches and out-slows it.<br>
<a href="#quick-start-2--any-language-through-a-command-adapter">See the example</a>
</td>
</tr>
</table>

[Install](#install) · [Is Python worth it?](#is-python-worth-it) · [Try it](#try-it) · [Results](#results) · [Languages](#languages) · [Commands](#commands) · [Security and privacy](#security-and-privacy) · [中文说明](README.zh-CN.md)

## Install

With Python 3.9+ installed, run these commands one at a time in a project you trust.

```sh
pip install .
python-anything doctor
python-anything analyze .
```

`doctor` checks Python, cProfile, optional Node.js and git, and the terminal. `analyze` orders candidates in a migration plan and flags risks without running your code. Without installing, run `python -m python_anything` from the repository root instead of `python-anything`.

Requirements: Python 3.9+. Node.js is optional and only needed to profile Node.js workloads automatically (and to run the JavaScript example). No third-party Python packages are required.

## Is Python worth it?

Before porting anything, measure one real run. `worth-it` profiles it and answers from the slowdown side: how much slower the whole run becomes when a function is ported.

```sh
python-anything worth-it examples/py-textkit -- python bench.py
```

```text
Is Python worth it? Worth a closer look

Measured: 572.36 ms wall for `python bench.py`
Profile: Python cProfile, 141.96 ms under the profiler (shares are what matter, not the absolute time)

Best candidate: count_vowels (textkit.py:12, SPI 7.5), 92.5% of the run including the calls it makes
  whole-run slowdown = 1 + p * (s - 1), p = share of the candidate, s = how much slower its Python port is

  if the Python port is      the whole run becomes
  2x slower                  1.93x slower
  5x slower                  4.70x slower
  10x slower                 9.33x slower
  50x slower                 46.35x slower

  Target 1.30x: the port of count_vowels must be at least 1.32x slower than the original implementation.

Verdict: port count_vowels first
  python-anything port . --function "textkit.py:count_vowels"
```

If a function takes fraction `p` of the whole run and its Python port is `s` times slower than the original implementation, the whole run becomes `1 + p * (s - 1)` times slower. There is no finite "ceiling" without choosing `s`, so `worth-it` prints the table for 2x / 5x / 10x / 50x and tells you the minimum `s` needed to reach the target at the measured share `p`. Verdicts:

- **worth a closer look** — a port at least 3x slower would reach the target;
- **possible, but the port has to be much slower** — it needs more than 3x slower;
- **keep the original** — it would need more than 25x slower, or no function in the repository shows up in the profile.

The share `p` is cumulative time including the calls the function makes (cProfile `ctime`, Node.js `--cpu-prof` cumulative samples). Frames defined in the workload script itself (`bench.py`, `bench.js`) are treated as the harness and not recommended as the candidate. Automatic profiling covers Python commands (cProfile, injected before the script or `-m` module) and Node.js commands (`node --cpu-prof`). `python -c` cannot be profiled; other commands are timed but not profiled, and the verdict says so.

## Try it

### Can a cheat get past the gate?

With Python 3.9+ only, run the built-in experiment. It plants good, wrong, cheating and fast ports in a scratch project and checks that every command gives the right verdict.

```sh
python-anything selftest
```

```text
selftest — plant good and bad ports, check every verdict

  ok    auto-port: rewritten function passes the gate and gets a report
        24 recorded cases; 4.01x >= 1.50x (port 4.10 us vs original 1.02 us per call)
  ok    wrong port: diff finds the mismatch and the gate refuses it
        14/24 differ, e.g. c0003: at $: expected 13, got 18
  ok    cheat (sleep): gate refuses it on the independence check
        calls time.sleep(...) to fake slowness
  ok    cheat (imports the original): gate refuses it on the independence check
        imports the original module 'vowels'
  ok    fast copy: behaviour passes but the gate refuses it for not being slower
        1.03x is below target 1.50x (port 1.07 us vs original 1.04 us per call)
  ok    command adapter: original behind a JSONL bridge is recorded, matched and out-slowed
        slowdown 5.22x, 24 cases, original timing reported

selftest passed: every planted port got the right verdict.
```

A wrong port fails `diff`. Sleeping fails the independence check (`time.sleep` is not a port). Importing the original fails the independence check too. A fast copy that behaves identically but is not slower fails the slowdown check. The auto-rewritten port and the command-adapter port pass.

### Quick start 1 — rewrite a Python function automatically

```sh
python-anything port examples/py-textkit --function "textkit.py:count_vowels" --target 1.5
# The example already ships with a generated workspace from this command;
# add --force to regenerate it from scratch.
```

```text
Rewrote textkit.py:count_vowels into a slower Python port
  workspace:  examples\py-textkit\.python-anything\count_vowels
  rewrite:    0 builtin call(s), 1 loop/comprehension iterable(s), 0 test(s), 0 join(s); 1 module-level dependency(ies) copied; boundary=True paranoid=False
  port file:  examples\py-textkit\.python-anything\count_vowels\port.py

Recorded 24 cases (24 returned, 0 raised) -> ...\cases.jsonl
comparison: recorded values; errors matched by exception type
24/24 cases match
  side           per call     per pass       relative
  original        1.20 us     28.82 us          1.00x
  port            4.32 us    103.62 us   3.59x slower

Slowdown: 3.59x (port / original) — target 1.50x met.
Gate PASSED — count_vowels
  ok    port loads               port.py
  ok    independent port         no native code, external processes, sleep or calls back to the original
  ok    behavior (recorded)      24/24 cases match
  ok    behavior (fresh inputs)  16/16 fresh inputs match (seed 20240101)
  ok    slowdown                 3.57x >= 1.50x (port 4.22 us vs original 1.18 us per call)

Report written: ...\REPORT.md
```

**What the auto-porter changes.** `port` parses the function with `ast`, applies semantics-preserving de-optimisations, and writes a self-contained `port.py`:

- **C-speed builtins become loop-based helpers**: `len`, `sum`, `min`, `max`, `any`, `all`, `sorted` (pure-Python stable merge sort, with `key` and `reverse`), `list`, and `"literal".join(...)`.
- **Loops get slower**: every `for` iterable and comprehension iterable is passed through a generator wrapper; every `if` / `while` / conditional-expression test goes through a helper function.
- **A call boundary**: arguments and the result are deep-copied on every call, like a cross-language bridge would. `--no-boundary` turns this off (needed for functions that mutate their arguments in place — the gate would otherwise catch the lost mutation).
- **`--paranoid`** runs the implementation twice per call and compares the two results. Only for pure deterministic functions.
- **Dependencies are copied, not imported**: module-level imports, constants, regexes and helper functions the function needs are copied from the source file so the port stays independent from the original. Names bound by a decorated/async function, a method, or anything the porter cannot resolve make it refuse with a clear message instead of emitting a broken port.
- **Shadowing is respected**: if the function has a parameter or local named `list` or `sum`, that builtin is left alone.

The porter handles top-level synchronous functions (nested helpers inside them are transformed too) and refuses decorated functions, async functions and methods. The gate then checks behaviour on recorded and freshly generated inputs and measures the slowdown; if the function mutates inputs or does something impure, the gate tells you instead of silently passing.

### Quick start 2 — any language through a command adapter

See [examples/js-textkit](examples/js-textkit). The original is JavaScript:

```sh
python-anything worth-it examples/js-textkit -- node bench.js
# Best candidate: countVowels (src/textkit.js:8, SPI 9.5), ~55-65% of the run...
```

```sh
cd examples/js-textkit
python-anything init . --name count-vowels --callable countVowels \
  --command "node bridge.js countVowels" --params "text:str" --target 1.5
# write the pure-Python port into .python-anything/count-vowels/port.py (done in the example)
python-anything record .python-anything/count-vowels --count 24
python-anything diff   .python-anything/count-vowels
python-anything bench  .python-anything/count-vowels
python-anything gate   .python-anything/count-vowels
python-anything report .python-anything/count-vowels
```

```text
Benchmark: count-vowels
  original  command adapter: node bridge.js countVowels
  port      python port.py:countVowels

  cases: 24    loops per trial: 412    trials: 5 (median of alternating runs, warmup included)
  target slowdown: >= 1.50x   (slowdown = port time / original time)

  side           per call     per pass       relative
  original        1.47 us     35.35 us          1.00x
  port           13.02 us    312.60 us   8.84x slower

  note: original timing is measured inside the bridge (call_ns reported with each response); the JSON round-trip is excluded for that side.
Slowdown: 8.84x (port / original) — target 1.50x met.

Gate PASSED — count-vowels
  ok    port loads               port.py
  ok    independent port         no native code, external processes, sleep or calls back to the original
  ok    behavior (recorded)      24/24 cases match
  ok    behavior (fresh inputs)  16/16 fresh inputs match (seed 803102107)
  ok    slowdown                 8.24x >= 1.50x (port 12.80 us vs original 1.55 us per call)
```

`examples/js-textkit` contains the bridge, the hand-written slow port, the recorded cases and `REPORT.md`.

## Where should I start?

| Your question | First step |
| --- | --- |
| Is Python even worth it for my project? | Run `python-anything worth-it <repo> -- <your workload>`. It measures one real run and says when to keep the original. |
| Which function should I slow down first? | Read the migration plan from `python-anything analyze <repo>`. |
| Can a Python function be rewritten for me? | `python-anything port <repo> --function "file.py:fn" --target 1.5`. It rewrites, records, diffs, benchmarks, gates and writes `REPORT.md`. |
| My original is not Python. | `python-anything init <repo> --command "..."` registers a command adapter. Work through [examples/js-textkit](examples/js-textkit). |
| Can I hand the port task to a coding agent? | `python-anything go <repo> -- <workload>` profiles one run and writes `.python-anything/TASK.md` with the loop, the rules and the bridge protocol. Add `--agent-cmd "<cmd>"` to run your agent with `PYTHON_ANYTHING_TASK` and `PYTHON_ANYTHING_WORKLOAD` set. |
| Did my hand-written port drift? | `diff <ws>` replays the recording; `fuzz <ws> --save` adds fresh mismatches to `cases.jsonl` as regression cases. |
| What does a pass actually prove? | [The gate](#the-gate). `report <ws>` writes it all into `REPORT.md`. |

## Why

[rust-anything](https://github.com/erkamyaman/rust-anything) exists because a Rust port can be faster than the program it replaces; its gate asks whether the Rust port still behaves the same. Python Anything flips one word in that sentence: the port has to be *slower*. The gate is the same kind of gate, pointed the other way.

Under the joke is the real hard part of any migration: deciding **which behaviour must stay the same** and choosing inputs that will catch a change. A port that drops an exception, mutates an argument the original left alone, prints one extra line or fails on an empty string is wrong here for exactly the same reasons it would be wrong in a serious port. Only the performance target is inverted.

## How it works

For a single unit, `analyze` proposes candidates and `worth-it` measures whether a port could move the whole run. `port` rewrites a Python function end to end; for any other original, `init` creates the workspace, `record` captures the original's behaviour on generated or supplied inputs, you (or your agent) implement `port.py`, then `diff` replays the recording, `fuzz` tries new inputs, `bench` times both sides, `gate` gives the verdict and `report` writes `REPORT.md`.

### The gate

`gate` passes only when **all** checks pass:

1. **port loads** — `port.py` (or the configured port file) imports and exposes the callable.
2. **independent port** — reading the port source with `ast`:
   - no `ctypes`, `cffi`, `subprocess`, `cython`, `numba`, `numpy`, `scipy`, `torch`, `jax`, `cupy`, `pybind11`, `llvmlite`, `importlib` (dynamic loading);
   - no `os.system` / `os.popen` / `os.exec*` / `os.spawn*`;
   - no `time.sleep` (sleeping is not a port);
   - the port must not import or reference the original module/file.
3. **behavior (recorded)** — every recorded case matches: return value (with JSON-safe type tags so a tuple never equals a list), exception type (or full message with `--error-match exact`), captured stdout, and in-place changes to arguments (`args_after` / `kwargs_after`).
4. **behavior (fresh inputs)** — `--fuzz` newly generated inputs (default 16) behave the same on both sides; mismatches are appended to `cases.jsonl` as regression cases.
5. **slowdown** — `slowdown = port time / original time` must reach the target (default 1.50x). The port must not have raised on a case where the original returned.

What a pass means: the recorded and generated inputs behave the same and the port is at least the target times slower on them. It does not prove arbitrary inputs behave the same. Timing is local and can be noisy; the report includes the spread so you can tell.

### Replaying failures

`fuzz` and `gate` skip inputs already in `cases.jsonl`, even when recording and fuzzing share a seed. The generator may find fewer inputs than requested. If it finds none (for example, both values of a boolean were recorded), it rechecks the live original and port, reports zero fresh inputs and appends no duplicates. JSON output distinguishes `fresh` from the total `count` checked.

```sh
python-anything fuzz examples/py-textkit --seed 42 --count 16 --save --float-tol 0
python-anything diff examples/py-textkit --float-tol 0
```

A seed reproduces the same sample with the same recording. After saving failures, use `diff` to replay them. Running `record` again replaces the recording, including saved failures.

`port`, `diff`, `fuzz`, `gate` and `report --gate` share `--error-match type|exact`, `--ignore-stdout` and `--float-tol`. The tolerance is both absolute and relative (default `1e-9`, zero for exact numeric comparison). Gate settings are saved in `gate.json` and included in the replay commands in `REPORT.md`. A failed `report --gate` still writes the report and exits with status 1. Plain `report` only renders the last result.

### Is the saved verdict still current?

Run `python-anything list examples/py-textkit --json` or regenerate a report with `python-anything report examples/py-textkit`. Both inspect files without running the original or the port.

- Each new gate saves content fingerprints for `port.json`, `cases.jsonl`, the port source and the original when specified by file. A changed or missing file makes the verdict `stale`. The CLI hides the old timing and lists the changes. Restoring the same bytes restores the previous status.
- In `list --json`, use `gate` for the current status, `last_verdict` for history and `changed_files` for the affected inputs. Older results, including the bundled examples, show `unverified` until you rerun the gate.
- Use `python-anything report examples/py-textkit --gate` to run the code and refresh the verdict. If the original changed, review whether the recorded expectations should change too. Back up regression cases before re-recording.
- Imported dependencies, originals selected by module name, external commands and the runtime environment are outside this check. A previously generated Markdown file stays unchanged until you regenerate it.

### The command adapter protocol

Any language can be the original behind a child process that speaks JSON lines (UTF-8) on stdin/stdout. Debug output must go to stderr (stdout is the protocol).

```text
request : {"args": [...], "kwargs": {...}}
response: {"ok": true,  "result": <json>, "call_ns": <int, optional>}
          {"ok": false, "error": {"type": "ValueError", "message": "..."}}
optional response fields:
  "args_after", "kwargs_after"   when the original mutates its inputs
  "stdout"                       when the original prints
```

- **`call_ns`** is how long the original function itself took for this request, in nanoseconds. When the bridge reports it for every case, `bench` compares it with the port's in-process time and excludes the JSON round-trip from the original's side. Without `call_ns`, the round-trip is included for the original (which only makes it harder for the port to be slower).
- See [`examples/js-textkit/bridge.js`](examples/js-textkit/bridge.js) for a complete Node.js implementation and [`selftest.py`](python_anything/selftest.py) for a Python one.

## Results

The two shipped examples, measured when the checked-in reports were written (Windows x64, Python 3.14.6, Node.js 24.18.0):

| Example | Original | Python port | Recorded cases | Fresh inputs | Measured slowdown | Target |
| --- | --- | --- | ---: | ---: | ---: | ---: |
| [py-textkit count_vowels](examples/py-textkit/.python-anything/count_vowels/REPORT.md) | Python | auto-rewritten (call boundary + generator-wrapped loop) | 24 / 24 | 16 / 16 | **3.57x** (bench 3.59x) | 1.50x |
| [js-textkit countVowels](examples/js-textkit/.python-anything/count-vowels/REPORT.md) | JavaScript (Node.js bridge) | hand-written pure-Python character loop | 24 / 24 | 16 / 16 | **8.24x** (bench 8.84x) | 1.50x |

Also in the repository's own checks: `python -m unittest discover -s tests -t .` runs the unit and end-to-end tests; `python-anything selftest` passes all six planted scenarios.

**Slowness depends on the machine.** These numbers come from the reports checked in next to the examples; rerun `gate` or `bench` to measure on yours. The gate compares the same recorded cases on both sides in alternating trials and reports the spread.

## Languages

| Language | What works |
| --- | --- |
| **Python** | Full static analysis with `ast`: real function bodies, line counts, loops, branches, calls and the Slowness Potential Index (SPI). Top-level synchronous functions can be rewritten automatically by `port`. |
| **JavaScript, TypeScript, Rust, Go, Java, Kotlin, C#, C, C++, Ruby, PHP, Swift, Scala, Lua, Dart, Elixir** | Pattern-based extraction for `analyze` and `worth-it`. Line counts, loop depth and SPI are estimates and are flagged as such. Ports are written by hand (or by an agent) and verified through `record` / `diff` / `fuzz` / `bench` / `gate`. |
| **Anything else** | Register a JSON-lines [command adapter](#the-command-adapter-protocol) around the original function. The Python port itself must be pure Python: the gate refuses native code, subprocesses, sleeping and calls back to the original. |

## Commands

| Command | What it does |
| --- | --- |
| `analyze <repo>` | Static migration plan: candidate functions with line counts, loops, branches, calls, a transparent Slowness Potential Index (SPI) and risks. `--top N`, `--json`. Never runs project code. |
| `worth-it <repo> -- <workload>` | Runs the workload once, profiles it (Python cProfile or Node.js `--cpu-prof`), and answers whether porting a function can move the whole run: `1 + p * (s - 1)`. `--target 1.3`, `--no-profile`, `--json`. |
| `port <repo> --function "file.py:fn"` | Auto-rewrites the function into a slower Python port, then records → diffs → benchmarks → gates → reports. `--target 1.5`, `--name`, `--no-boundary`, `--paranoid`, `--no-run`, `--force`, `--count`, `--seed`, `--fuzz`, `--min-time`, `--trials`. |
| `init <repo> --function/--module/--command` | Creates a workspace by hand (stub `port.py`, `port.json`). `--callable`, `--params "text:str,n:int"`, `--name`, `--target`, `--force`. |
| `record <ws>` | Calls the original on generated inputs (signature- or `--params`-driven; `--inputs file.jsonl` for your own) and stores results, exceptions, stdout, and argument mutations. `--count 24`, `--seed`, `--json`. |
| `diff <ws>` | Replays the recording against the port. Shows first differences with paths (`at $.items[1].name: expected "a", got "b"`). `--max`, `--error-match type\|exact`, `--ignore-stdout`, `--float-tol`, `--json`. |
| `bench <ws>` | Times original vs port on the recorded cases, auto-calibrates loops and trials, reports per-call times, slowdown and noise. `--target-slowdown`, `--min-time`, `--max-time`, `--trials`, `--loops`, `--json`. |
| `fuzz <ws>` | Fresh random inputs through original and port. `--count 32`, `--seed`, `--save` appends failing inputs to `cases.jsonl`, `--json`. |
| `gate <ws>` | The verdict: port loads, independent, behaviour on recorded + fresh inputs, slowdown ≥ target. Writes `gate.json` and the audit log. `--fuzz 16` (`0` disables), `--target-slowdown`, `--min-time`, `--trials`, `--error-match`, `--ignore-stdout`, `--json`. |
| `report <ws>` | Writes `REPORT.md` (verdict, checks, benchmark, recorded cases, reproduce commands, limits). `--gate` re-runs the gate first. |
| `list [repo]` | Lists workspaces, current gate status, changes and applicable slowdown. `--json`. |
| `go <repo> -- <workload>` | Profiles the workload, picks a candidate and writes `.python-anything/TASK.md`: a ready-to-run port task with the loop, rules and bridge protocol. `--agent-cmd "<cmd>"` runs an agent with `PYTHON_ANYTHING_TASK` and `PYTHON_ANYTHING_WORKLOAD` set. `--slowness-target`, `--profile-target`, `--no-profile`. |
| `doctor` | Checks Python version, cProfile, Node.js (optional), git (optional) and terminal. |
| `selftest` | Plants good, wrong, cheating and fast ports in a scratch project and checks that every command gives the right verdict. |

Workspace commands accept a workspace directory, its `port.json`, a repository with one workspace, or a repository plus `--name <ws>`.

## Repository layout

```text
python_anything/        the package (stdlib only)
  cli.py                argparse CLI, entry point
  scanner.py            static unit extraction (Python AST, regex for 16 other languages)
  analyzer.py           migration plan + risk notes
  profiling.py          workload timing, cProfile and node --cpu-prof parsing
  worthit.py            slowdown math and verdict
  porter.py             the auto slow-porter (AST transforms + dependency closure)
  workspace.py          .python-anything/<name>/port.json, cases, gate, report paths
  adapter.py            python targets + JSON-lines command adapters
  inputs.py             signature/params driven input generation for record and fuzz
  record.py diffcmd.py bench.py fuzz.py gate.py report.py
  gate_state.py         file fingerprints and saved verdict status
  go.py selftest.py util.py values.py languages.py
tests/                  unittest suite (no third-party runner needed)
examples/py-textkit/    automatic rewrite demo (with recorded workspace + REPORT.md)
examples/js-textkit/    Node.js bridge demo (with recorded workspace + REPORT.md)
docs/assets/            logo and README assets
```

A workspace lives inside the repository under `.python-anything/<name>/`:

```text
port.json      what the original is, what the port is, target slowdown, params
port.py        the Python port
cases.jsonl    recorded cases (inputs, encoded results/errors, args_after, stdout)
gate.json      last gate verdict and benchmark numbers
REPORT.md      human readable report
audit.jsonl    append-only log of create/record/bench/gate/report actions
```

## Security and privacy

- **`record`, `fuzz`, `bench` and `worth-it` run the original's real code**, including its side effects. Work on a copy, use synthetic data, and never point it at production data or services.
- Generated inputs come from a small deterministic generator (typed ints, floats, strings, lists, dicts and `None`). It is not a theorem prover.
- Non-JSON Python values are compared through tagged encodings; two different objects with the same `repr` compare equal, and key functions with side effects can behave differently in the rewritten `sorted`.
- `python-anything` sends nothing anywhere and collects no telemetry, and needs no account. Commands you pass to `worth-it`, `go --agent-cmd` and command adapters run on your machine under your account.
- The auto-porter refuses what it cannot copy safely (decorated/async functions, methods, unresolvable module-level names) instead of emitting a broken port.
- The gate's independence check is a static `ast` scan of the port source, not a sandbox. It bans the obvious escape hatches; review a port you did not write.

## Development

```sh
python -m unittest discover -s tests -t . -v   # unit + end-to-end tests
python -m python_anything selftest             # planted good/bad ports -> right verdicts
python -m python_anything doctor
```

The Node.js test in the suite is skipped automatically when `node` is not on PATH.

## License

MIT — see [LICENSE](LICENSE). © 2026 python-anything contributors. Ports and generated code in your repository are yours.

Python Anything is an unofficial parody and is not affiliated with [rust-anything](https://github.com/erkamyaman/rust-anything) or its author.
