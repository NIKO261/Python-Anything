# Examples

Two small projects show the whole workflow. Both keep their generated
workspaces (`.python-anything/`) next to the code so you can inspect the
recorded cases, the port and the report without running anything first.

## `py-textkit` — automatic slow rewrite (Python)

```sh
# from the repository root
python -m python_anything analyze examples/py-textkit
python -m python_anything worth-it examples/py-textkit -- python bench.py
python -m python_anything port examples/py-textkit --function "textkit.py:count_vowels" --target 1.5
# -> rewrites the function, records 24 cases, diffs, benchmarks, gates and writes REPORT.md
```

- `.python-anything/count_vowels/port.py` — generated slow port (boundary copy + generator-wrapped loop).
- `.python-anything/count_vowels/REPORT.md` — gate result and benchmark table.
- `.python-anything/TASK.md` — port task written by `go`.

Other functions in `textkit.py` exercise more of the porter: `word_frequencies`
needs `re` and `WORD_RE` copied, `levenshtein` uses nested loops and `min`, and
`title_case` uses `len` and `if` tests.

## `js-textkit` — any language through a command adapter (Node.js)

```sh
python -m python_anything worth-it examples/js-textkit -- node bench.js
node examples/js-textkit/bench.js          # the workload itself

cd examples/js-textkit
python -m python_anything init . --name count-vowels --callable countVowels ^
  --command "node bridge.js countVowels" --params "text:str" --target 1.5 --force
# --force reuses the workspace that already ships here; write the port into
# .python-anything/count-vowels/port.py (already done here)
python -m python_anything record .python-anything/count-vowels --count 24
python -m python_anything diff   .python-anything/count-vowels
python -m python_anything bench  .python-anything/count-vowels
python -m python_anything gate   .python-anything/count-vowels
python -m python_anything report .python-anything/count-vowels
```

- `bridge.js` — a complete JSON-lines command adapter (reports `call_ns`, so
  benchmarks compare the function itself, not the JSON round-trip).
- `.python-anything/count-vowels/port.py` — the hand-written slow port
  (character-by-character nested loop instead of the original's native regex).
- `.python-anything/count-vowels/REPORT.md` — gate result and benchmark table.
- `.python-anything/TASK.md` — port task written by `go`.

The shell examples use `python -m python_anything`; with `pip install .` you can
type `python-anything` instead.
