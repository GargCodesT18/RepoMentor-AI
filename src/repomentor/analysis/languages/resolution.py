"""Conservative links between files and symbols in the same bounded snapshot."""

import json
import posixpath
import re
from collections import defaultdict
from collections.abc import Iterator
from functools import cache
from pathlib import Path, PurePosixPath
from typing import Any

from repomentor.analysis.languages import ECMASCRIPT, NATIVE, SCRIPT_SUFFIXES, grammar
from repomentor.analysis.languages.clang_assist import CompileCommand, clang_calls
from repomentor.analysis.languages.syntax import SyntaxFile
from repomentor.core.models import Manifest, Reference, Relationship, Symbol
from repomentor.repositories.inventory import safe_path

# Separate string tokens before removing JSONC comments and trailing commas.
_JSONC = re.compile(r'"(?:\\.|[^"\\])*"|//[^\n]*|/\*[\s\S]*?\*/')
_TRAILING = re.compile(r'"(?:\\.|[^"\\])*"|,(?=\s*[}\]])')


def config(data: bytes) -> Any:
    try:
        text = data.decode("utf-8-sig")
        text = _JSONC.sub(lambda m: m[0] if m[0].startswith('"') else " ", text)
        return json.loads(_TRAILING.sub(lambda m: "" if m[0] == "," else m[0], text))
    except (ValueError, RecursionError):
        return None


def join(base: str, name: str) -> str | None:
    if not name or name.startswith("/") or "\\" in name or ":" in name:
        return None
    path = posixpath.normpath(posixpath.join(base, name))
    return path if path == "." or safe_path(path) else None


def script_candidates(path: str, *, typescript: bool) -> Iterator[tuple[str, ...]]:
    suffix = PurePosixPath(path).suffix
    substitutions = {
        ".js": (".ts", ".tsx", ".d.ts", ".js", ".jsx"),
        ".jsx": (".tsx", ".d.ts", ".jsx"),
        ".mjs": (".mts", ".d.mts", ".mjs"),
        ".cjs": (".cts", ".d.cts", ".cjs"),
    }
    if typescript and suffix in substitutions:
        for replacement in substitutions[suffix]:
            yield (path[: -len(suffix)] + replacement,)
    elif suffix in SCRIPT_SUFFIXES:
        yield (path,)
    else:
        yield tuple(path + ext for ext in SCRIPT_SUFFIXES)
        yield tuple(posixpath.join(path, "index" + ext) for ext in SCRIPT_SUFFIXES)


def compile_options(base: str, source: str, args: list[str]) -> CompileCommand | None:
    dirs: list[str] = []
    defines: list[str] = []
    standard = None
    values = iter(args[1:])
    for arg in values:
        if arg.startswith("-I"):
            folder = join(base, arg[2:] or next(values, ""))
            if folder is None:
                return None
            dirs.append(folder)
        elif arg.startswith("-std=") and re.fullmatch(
            r"(?:c|gnu)(?:\+\+)?(?:89|90|99|03|11|14|17|18|20|23|2a|2b)", arg[5:]
        ):
            standard = arg[5:]
        elif arg.startswith(("-D", "-U")) and re.fullmatch(
            r"[A-Za-z_]\w*(?:=[^\r\n\x00]*)?", arg[2:]
        ):
            defines.append(arg)
        elif arg == "-o":
            next(values, None)
        elif (
            arg in {"-c", "-g", "-Wall", "-Wextra", "-O0", "-O1", "-O2", "-O3", "-Os"}
            or join(base, arg) == source
        ):
            continue
        else:
            return None
    return CompileCommand(tuple(dirs), standard, tuple(defines))


def compile_commands(data: dict[str, bytes]) -> dict[str, set[CompileCommand]]:
    commands: dict[str, set[CompileCommand]] = defaultdict(set)
    for path, raw in data.items():
        if PurePosixPath(path).name != "compile_commands.json":
            continue
        rows = config(raw)
        if not isinstance(rows, list):
            continue
        for row in rows:
            if not isinstance(row, dict):
                continue
            file, directory, args = (row.get(key) for key in ("file", "directory", "arguments"))
            if not (
                isinstance(file, str)
                and isinstance(directory, str)
                and isinstance(args, list)
                and all(isinstance(arg, str) for arg in args)
            ):
                continue
            base = join(posixpath.dirname(path), directory)
            source = join(base, file) if base is not None else None
            if base is None or not source or grammar(source) not in NATIVE or source not in data:
                continue
            command = compile_options(base, source, args)
            if command is not None:
                commands[source].add(command)
    return commands


def relationship(ref: Reference, targets: tuple[str, ...], reason: str) -> Relationship:
    return Relationship(
        reference=ref,
        status="resolved" if len(targets) == 1 else "ambiguous" if targets else "unresolved",
        targets=targets,
        reason=reason,
    )


def resolve_languages(
    sources: dict[str, SyntaxFile],
    data: dict[str, bytes],
    manifest: Manifest,
    scratch: Path | None = None,
) -> Iterator[Relationship]:
    files = {file.path for file in manifest.files}
    java_types: dict[str, set[str]] = defaultdict(set)
    definitions: dict[str, dict[str, list[Symbol]]] = {}
    for path, source in sources.items():
        by_id = {symbol.id: symbol for symbol in source.symbols}
        by_name = definitions[path] = defaultdict(list)
        for symbol in source.symbols[1:]:
            if source.dialect == "java" and symbol.kind == "class":
                parent = by_id.get(symbol.parent_id or "")
                if parent and parent.kind in {"class", "module"}:
                    java_types[symbol.qualified_name].add(path)
            elif source.dialect in NATIVE:
                if symbol.kind in {"function", "method", "constructor", "declaration"}:
                    by_name[symbol.qualified_name.removeprefix(f"{path}::")].append(symbol)
            elif source.dialect in ECMASCRIPT and symbol.parent_id == source.symbols[0].id:
                by_name[symbol.qualified_name.removeprefix(f"{path}.")].append(symbol)
    commands = compile_commands(data)

    @cache
    def compiler_options(path: str, chain: tuple[str, ...] = ()) -> tuple[str, dict[str, Any]]:
        base = posixpath.dirname(path)
        root = base
        aliases: dict[str, Any] = {}
        raw = config(data[path])
        if not isinstance(raw, dict):
            return root, aliases
        parent = raw.get("extends")
        if isinstance(parent, str) and parent.startswith(("./", "../")) and len(chain) < 8:
            candidate = join(base, parent if parent.endswith(".json") else parent + ".json")
            if candidate and candidate in data and candidate not in (*chain, path):
                root, aliases = compiler_options(candidate, (*chain, path))
        options = raw.get("compilerOptions")
        if isinstance(options, dict):
            alias_root = options.get("baseUrl")
            if isinstance(alias_root, str):
                root = join(base, alias_root) or ""
            if isinstance(options.get("paths"), dict):
                aliases = (
                    options["paths"]
                    if not isinstance(alias_root, str) or join(base, alias_root)
                    else {}
                )
        return root, aliases

    @cache
    def aliases_for(directory: str) -> tuple[str, dict[str, Any]]:
        for parent in (PurePosixPath(directory), *PurePosixPath(directory).parents):
            for name in ("tsconfig.json", "jsconfig.json"):
                candidate = str(parent / name)
                if candidate in data:
                    return compiler_options(candidate)
        return "", {}

    @cache
    def script_paths(path: str, name: str) -> tuple[str, ...]:
        folder = posixpath.dirname(path)
        patterns: tuple[str, ...]
        if name.startswith(("./", "../")):
            target = join(folder, name)
            patterns = (target,) if target else ()
        else:
            base, aliases = aliases_for(folder)
            matches: list[tuple[int, int, str, str]] = []
            for pattern in aliases:
                if pattern == name:
                    matches.append((1, len(pattern), pattern, ""))
                elif pattern.count("*") == 1:
                    prefix, _, suffix = pattern.partition("*")
                    if (
                        name.startswith(prefix)
                        and name.endswith(suffix)
                        and len(name) >= len(prefix + suffix)
                    ):
                        matches.append(
                            (0, len(prefix), pattern, name[len(prefix) : len(name) - len(suffix)])
                        )
            if not matches:
                return ()
            _, _, chosen, star = max(matches, key=lambda match: match[:2])
            values = aliases[chosen]
            patterns = (
                tuple(
                    candidate
                    for value in values
                    if isinstance(value, str)
                    and value.count("*") <= 1
                    and (candidate := join(base, value.replace("*", star))) is not None
                )
                if isinstance(values, list)
                else ()
            )
        for pattern in patterns:
            for candidates in script_candidates(
                pattern, typescript=sources[path].dialect != "javascript"
            ):
                found = tuple(item for item in candidates if item in files)
                if found:
                    return found
        return ()

    def native_paths(path: str, name: str, quoted: bool) -> tuple[str, ...]:
        local = join(posixpath.dirname(path), name) if quoted else None
        if local in files and local is not None and grammar(local) in NATIVE:
            return (local,)
        choices = set()
        configurations = commands.get(path, set())
        for command in configurations:
            for folder in command.include_dirs:
                candidate = join(folder, name)
                if candidate and candidate in files and grammar(candidate) in NATIVE:
                    choices.add(candidate)
                    break
        if len(choices) == 1 and len(configurations) > 1:
            return ()  # A different compile command may select a missing or external header.
        return tuple(sorted(choices))

    def dependencies(path: str, src: SyntaxFile, ref: Reference) -> Relationship:
        name = ref.name
        if name is None:
            return relationship(ref, (), "dynamic, wildcard, or unsupported dependency syntax")
        if src.dialect in ECMASCRIPT:
            if ref.alias == "require" and (
                src.uses["require"] or "require" in src.imports or src.dynamic_scope
            ):
                return relationship(ref, (), "require may be shadowed")
            candidates = script_paths(path, name)
        elif src.dialect in NATIVE:
            candidates = native_paths(path, name, ref.expression.startswith('"'))
        else:
            candidates = tuple(sorted(java_types[name]))
        if len(candidates) == 1 and candidates[0] not in sources:
            return relationship(ref, (), "matching source was excluded or could not be parsed")
        if len(candidates) > 1:
            return relationship(
                ref,
                tuple(sources[item].symbols[0].id for item in candidates if item in sources),
                "multiple plausible in-repository source files",
            ).model_copy(update={"status": "ambiguous"})
        return relationship(
            ref,
            tuple(sources[item].symbols[0].id for item in candidates),
            "static in-repository dependency" if candidates else "no verified in-repository target",
        )

    dependency_map: dict[Reference, Relationship] = {}
    native_headers: dict[str, set[str]] = defaultdict(set)
    for path, source in sources.items():
        for ref in source.references:
            if ref.kind != "call":
                dep = dependencies(path, source, ref)
                dependency_map[ref] = dep
                if ref.kind == "include" and dep.status == "resolved":
                    native_headers[path].add(dep.targets[0].removesuffix("::<module>"))
    yield from dependency_map.values()
    clang_targets: dict[Reference, set[str]] = defaultdict(set)
    for ref, target in clang_calls(sources, data, commands, scratch):
        clang_targets[ref].add(target.id)

    def exported(path: str, name: str, seen: frozenset[tuple[str, str]]) -> tuple[str, ...]:
        if (path, name) in seen or len(seen) >= 16 or sources[path].partial:
            return ()
        source = sources[path]
        redirect = source.exported_from.get(name) or source.imports.get(
            source.exports.get(name, "")
        )
        if redirect:
            ref, member = redirect
            resolved = dependency_map[ref]
            if resolved.status == "resolved":
                return exported(
                    resolved.targets[0].removesuffix("::<module>"),
                    member,
                    seen | {(path, name)},
                )
        elif name in source.exports:
            return tuple(
                symbol.id
                for symbol in definitions[path].get(source.exports[name], ())
                if symbol.kind == "function"
            )
        return ()

    for path, source in sources.items():
        for ref in source.references:
            if ref.kind != "call":
                continue
            name = ref.name
            targets: tuple[str, ...] = ()
            reason = "dispatch, binding, or target is not statically proven"
            if ref in clang_targets:
                targets = tuple(sorted(clang_targets[ref]))
                reason = "libclang linked the call within a snapshot-only translation unit"
            elif name and not source.partial and not source.dynamic_scope:
                if (
                    source.dialect in ECMASCRIPT
                    and name in source.imports
                    and not source.uses[name]
                ):
                    dependency, member = source.imports[name]
                    resolved = dependency_map[dependency]
                    if resolved.status == "resolved":
                        targets = exported(
                            resolved.targets[0].removesuffix("::<module>"), member, frozenset()
                        )
                        if targets:
                            reason = "unshadowed imported callable with an explicit export"
                elif source.dialect in ECMASCRIPT and source.uses[name] == 1:
                    local = definitions[path].get(name, ())
                    if len(local) == 1 and local[0].kind == "function":
                        targets = (local[0].id,)
                        reason = "single top-level callable binding"
                elif source.dialect in NATIVE and (name.startswith("::") or source.dialect == "c"):
                    spelling = name.removeprefix("::")
                    visible = (path, *sorted(native_headers[path]))
                    local = definitions[path].get(spelling, ())
                    if not any(
                        spelling.rsplit("::", 1)[-1] in sources[item].macros for item in visible
                    ) and (name.startswith("::") or source.uses[name] <= len(local)):
                        targets = tuple(
                            symbol.id
                            for item in visible
                            if not sources[item].partial
                            for symbol in definitions[item].get(spelling, ())
                        )
                        if targets:
                            reason = "direct name lookup in the source and its resolved immediate includes"
            yield relationship(ref, targets, reason)
