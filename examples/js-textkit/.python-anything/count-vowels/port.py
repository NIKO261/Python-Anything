"""Slow pure-Python port of src/textkit.js:countVowels.

The original leans on a native regular expression; this port walks the string
character by character and compares against every vowel, in plain Python.
"""


def countVowels(text):
    total = 0
    for ch in text:
        for vowel in "aeiouAEIOU":
            if ch == vowel:
                total += 1
    return total
