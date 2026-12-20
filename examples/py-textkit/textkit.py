"""A tiny fast text toolkit: the "original" project for the Python demo.

Every function is pure and has a clear behaviour, which makes the module a
good target for 'python-anything analyze', 'worth-it' and 'port'.
"""
import re

VOWELS = "aeiouAEIOU"
WORD_RE = re.compile(r"[A-Za-z']+")


def count_vowels(text):
    """Count vowels using C-speed str.count calls."""
    total = 0
    for ch in VOWELS:
        total += text.count(ch)
    return total


def title_case(text):
    """Capitalise each space-separated word without str.title() surprises."""
    parts = []
    for word in text.split(" "):
        if word:
            parts.append(word[0].upper() + word[1:].lower())
        else:
            parts.append("")
    return " ".join(parts)


def word_frequencies(text):
    """Lower-case word counts, sorted by frequency then alphabetically."""
    freq = {}
    for word in WORD_RE.findall(text.lower()):
        freq[word] = freq.get(word, 0) + 1
    return sorted(freq.items(), key=lambda kv: (-kv[1], kv[0]))


def levenshtein(a, b):
    """Classic dynamic-programming edit distance."""
    if len(a) < len(b):
        a, b = b, a
    previous = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        current = [i]
        for j, cb in enumerate(b, 1):
            insert = current[j - 1] + 1
            delete = previous[j] + 1
            replace = previous[j - 1] + (ca != cb)
            current.append(min(insert, delete, replace))
        previous = current
    return previous[-1]
