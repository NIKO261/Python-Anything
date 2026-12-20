"use strict";

// Command adapter for python-anything: one JSON request per line on stdin,
// one JSON response per line on stdout (UTF-8). Debug output goes to stderr.
//
//   node bridge.js <functionName>
//
// Response fields: ok, result | error {type, message}.
// Optional: call_ns (time inside the function, used by benchmarks so the JSON
// round-trip is not counted against the original), args_after, kwargs_after,
// stdout.

const readline = require("readline");
const textkit = require("./src/textkit.js");

const fnName = process.argv[2] || "";
const fn = textkit[fnName];

const rl = readline.createInterface({ input: process.stdin, crlfDelay: Infinity });

rl.on("line", (line) => {
  const trimmed = line.trim();
  if (!trimmed) return;
  let response;
  let request;
  try {
    request = JSON.parse(trimmed);
  } catch (err) {
    response = { ok: false, error: { type: "JSONDecodeError", message: String(err) } };
    process.stdout.write(JSON.stringify(response) + "\n");
    return;
  }
  const args = Array.isArray(request.args) ? request.args : [];
  const kwargs = request.kwargs && typeof request.kwargs === "object" ? request.kwargs : {};
  if (typeof fn !== "function") {
    response = {
      ok: false,
      error: { type: "KeyError", message: "unknown function " + JSON.stringify(fnName) },
    };
    process.stdout.write(JSON.stringify(response) + "\n");
    return;
  }
  const started = process.hrtime.bigint();
  try {
    const result = fn(...args, kwargs);
    const callNs = Number(process.hrtime.bigint() - started);
    response = { ok: true, result: result === undefined ? null : result, call_ns: callNs };
  } catch (err) {
    response = {
      ok: false,
      error: { type: (err && err.name) || "Error", message: String((err && err.message) || err) },
    };
  }
  process.stdout.write(JSON.stringify(response) + "\n");
});
