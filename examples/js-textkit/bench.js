"use strict";

// Workload for 'python-anything worth-it . -- node bench.js' and 'go'.
const { countVowels } = require("./src/textkit.js");

const SAMPLES = [
  "The quick brown fox jumps over the lazy dog",
  "Port any project to Python and make it slower",
  "AEIOU aeiou",
  "rhythm",
  "",
  "a".repeat(120),
  "Programming in JavaScript is fast enough already, isn't it?",
  "One more sample sentence with vowels everywhere.",
];

let checksum = 0;
for (let i = 0; i < 20000; i++) {
  for (const sample of SAMPLES) {
    checksum += countVowels(sample);
  }
}
console.log("checksum", checksum);
