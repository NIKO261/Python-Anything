"use strict";

// Tiny fast text toolkit in JavaScript: the "original" project for the
// cross-language demo. The hot path leans on native regex and String methods.

const VOWEL_RE = /[aeiou]/gi;

function countVowels(text) {
  const matches = text.match(VOWEL_RE);
  return matches ? matches.length : 0;
}

function hasAt(text) {
  return text.includes("@");
}

function normalizeSpaces(text) {
  return text.trim().replace(/\s+/g, " ");
}

module.exports = { countVowels, hasAt, normalizeSpaces };
