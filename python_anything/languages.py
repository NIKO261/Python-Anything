"""Language knowledge: file extensions, extraction patterns, keywords."""
from __future__ import annotations

import re

LANGUAGE_BY_EXT = {
    ".py": "Python",
    ".pyw": "Python",
    ".js": "JavaScript",
    ".mjs": "JavaScript",
    ".cjs": "JavaScript",
    ".jsx": "JavaScript",
    ".ts": "TypeScript",
    ".tsx": "TypeScript",
    ".mts": "TypeScript",
    ".cts": "TypeScript",
    ".rs": "Rust",
    ".go": "Go",
    ".java": "Java",
    ".kt": "Kotlin",
    ".kts": "Kotlin",
    ".cs": "C#",
    ".c": "C",
    ".cc": "C++",
    ".cpp": "C++",
    ".cxx": "C++",
    ".hpp": "C++",
    ".hh": "C++",
    ".rb": "Ruby",
    ".php": "PHP",
    ".swift": "Swift",
    ".scala": "Scala",
    ".sc": "Scala",
    ".lua": "Lua",
    ".dart": "Dart",
    ".ex": "Elixir",
    ".exs": "Elixir",
}

# Languages whose blocks are delimited by braces (enables loop-depth tracking).
BRACE_LANGUAGES = {
    "JavaScript",
    "TypeScript",
    "Rust",
    "Go",
    "Java",
    "Kotlin",
    "C#",
    "C",
    "C++",
    "PHP",
    "Swift",
    "Scala",
    "Dart",
}

# Language name used in adapter protocol examples / TASK.md hints.
LANGUAGE_DISPLAY_ORDER = [
    "Python",
    "JavaScript",
    "TypeScript",
    "Rust",
    "Go",
    "Java",
    "Kotlin",
    "C#",
    "C",
    "C++",
    "Ruby",
    "PHP",
    "Swift",
    "Scala",
    "Lua",
    "Dart",
    "Elixir",
]


def language_for_path(path: str):
    import os

    return LANGUAGE_BY_EXT.get(os.path.splitext(path)[1].lower())


_JS_TS = [
    re.compile(r"^\s*(?:export\s+)?(?:default\s+)?(?:async\s+)?function\s*\*?\s*([A-Za-z_$][\w$]*)\s*\("),
    re.compile(
        r"^\s*(?:export\s+)?(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*(?:async\s+)?(?:function\b|\([^)]*\)\s*=>|[A-Za-z_$][\w$]*\s*=>)"
    ),
    re.compile(
        r"^\s*(?:public\s+|private\s+|protected\s+|static\s+|async\s+|readonly\s+|override\s+|get\s+|set\s+)*"
        r"([A-Za-z_$][\w$]*)\s*\([^;{}]*\)\s*(?::\s*[^{};]+)?\{"
    ),
]

_C_LIKE = [
    re.compile(
        r"^\s*(?:(?:public|private|protected|internal|static|final|abstract|virtual|override|sealed|extern|inline|"
        r"constexpr|const|unsigned|signed|struct|class|template\s*<[^>]*>)\s+)*"
        r"[A-Za-z_][\w<>\[\],.?*&:~]*\s+[*&]*\s*([A-Za-z_]\w*)\s*\([^;{}]*\)\s*"
        r"(?:const\s*)?(?:noexcept\s*)?(?:throws\s+[\w,.\s]+)?(?:->\s*[\w<>\[\],.?*&:]+\s*)?\{"
    )
]

_EXTRACTORS = {
    "JavaScript": _JS_TS,
    "TypeScript": _JS_TS,
    "Rust": [
        re.compile(
            r"^\s*(?:pub(?:\([^)]*\))?\s+)?(?:default\s+)?(?:const\s+)?(?:async\s+)?(?:unsafe\s+)?"
            r'(?:extern\s+"[^"]*"\s+)?fn\s+([A-Za-z_]\w*)'
        )
    ],
    "Go": [re.compile(r"^\s*func\s+(?:\([^)]*\)\s*)?([A-Za-z_]\w*)\s*(?:\[[^\]]*\])?\s*\(")],
    "Java": _C_LIKE,
    "C#": _C_LIKE,
    "C": _C_LIKE,
    "C++": _C_LIKE,
    "Dart": _C_LIKE,
    "Scala": _C_LIKE,
    "Kotlin": [
        re.compile(
            r"^\s*(?:(?:public|private|protected|internal|open|override|suspend|inline|operator|infix|tailrec|"
            r"external|abstract|final|data|sealed|const)\s+)*fun\s+(?:<[^>]*>\s*)?"
            r"(?:[A-Za-z_][\w.<>?, ]*\.)?([A-Za-z_]\w*)\s*\("
        )
    ],
    "Swift": [
        re.compile(
            r"^\s*(?:(?:public|private|fileprivate|internal|open|static|class|override|final|mutating|"
            r"nonmutating|convenience|required)\s+)*func\s+([A-Za-z_]\w*)"
        )
    ],
    "PHP": [
        re.compile(
            r"^\s*(?:(?:public|private|protected|static|final|abstract)\s+)*function\s+&?\s*([A-Za-z_]\w*)\s*\("
        )
    ],
    "Ruby": [re.compile(r"^\s*def\s+(?:self\.)?([A-Za-z_]\w*[!?=]?)")],
    "Lua": [re.compile(r"^\s*(?:local\s+)?function\s+([A-Za-z_][\w.:]*)\s*\(")],
    "Elixir": [re.compile(r"^\s*defp?\s+([a-z_]\w*[!?]?)")],
}

# Method-shaped matches that are really control flow or declarations.
NOT_FUNCTIONS = {
    "if", "else", "elif", "for", "foreach", "while", "switch", "catch", "try", "do", "return", "throw",
    "function", "with", "new", "delete", "sizeof", "typeof", "case", "default", "using", "lock",
    "synchronized", "assert", "constructor", "super", "this", "await", "yield", "match", "when",
    "loop", "select", "defer", "go", "range", "class", "struct", "interface", "enum", "record",
    "namespace", "get", "set", "init", "deinit", "require", "include", "import", "package",
}


def extractor_for(language: str):
    return _EXTRACTORS.get(language, [])


def is_brace_language(language: str) -> bool:
    return language in BRACE_LANGUAGES
