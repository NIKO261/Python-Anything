"""Workload for 'worth-it', 'go' and the cProfile demo: count_vowels is hot."""
import textkit

SAMPLES = [
    "The quick brown fox jumps over the lazy dog",
    "Port any project to Python and make it slower",
    "AEIOU aeiou",
    "rhythm",
    "",
    "a" * 120,
    "Programming in Python is slow enough already, isn't it?",
    "One more sample sentence with vowels everywhere.",
]


def main():
    checksum = 0
    for _ in range(4000):
        for sample in SAMPLES:
            checksum += textkit.count_vowels(sample)
    print("checksum", checksum)


if __name__ == "__main__":
    main()
