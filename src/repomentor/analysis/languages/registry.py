"""Language registry shared by inventory and static analysis."""

from pathlib import PurePosixPath

_SUFFIXES = {
    "python": (".py", ".pyi"),
    "javascript": (".js", ".jsx", ".mjs", ".cjs"),
    "typescript": (".ts", ".mts", ".cts"),
    "tsx": (".tsx",),
    "c": (".c",),
    "cpp": (".cpp", ".cc", ".cxx", ".c++", ".hpp", ".hh", ".hxx", ".h++", ".ipp", ".inl", ".tpp"),
    "header": (".h",),
    "java": (".java",),
}
_LABELS = {
    "python": "Python",
    "javascript": "JavaScript",
    "typescript": "TypeScript",
    "tsx": "TypeScript",
    "c": "C",
    "cpp": "C++",
    "header": "C/C++",
    "java": "Java",
}
_GRAMMARS = {suffix: name for name, suffixes in _SUFFIXES.items() for suffix in suffixes}
LANGUAGES = {suffix: _LABELS[name] for suffix, name in _GRAMMARS.items()}
ECMASCRIPT = frozenset({"javascript", "typescript", "tsx"})
NATIVE = frozenset({"c", "cpp", "header"})
SCRIPT_SUFFIXES = _SUFFIXES["typescript"] + _SUFFIXES["tsx"] + _SUFFIXES["javascript"]


def grammar(path: str) -> str | None:
    suffix = PurePosixPath(path).suffix
    return "cpp" if suffix == ".C" else _GRAMMARS.get(suffix.lower())


def config_file(path: str) -> bool:
    name = PurePosixPath(path).name.lower()
    return name == "compile_commands.json" or (
        name.endswith(".json") and name.startswith(("tsconfig", "jsconfig"))
    )
