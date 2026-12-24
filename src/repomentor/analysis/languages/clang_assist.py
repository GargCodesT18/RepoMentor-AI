"""Optional libclang evidence from isolated, repository-relative compile commands."""

import json
import logging
from collections.abc import Iterator
from dataclasses import dataclass
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from tempfile import TemporaryDirectory

from repomentor.analysis.languages import NATIVE
from repomentor.analysis.languages.syntax import SyntaxFile
from repomentor.core.models import Reference, Symbol

LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True)
class CompileCommand:
    include_dirs: tuple[str, ...]
    standard: str | None
    defines: tuple[str, ...]


def clang_version() -> str | None:
    try:
        return version("libclang")
    except PackageNotFoundError:
        return None


def clang_calls(
    sources: dict[str, SyntaxFile],
    data: dict[str, bytes],
    commands: dict[str, set[CompileCommand]],
    scratch: Path | None,
) -> Iterator[tuple[Reference, Symbol]]:
    units = [path for path in sorted(commands) if path in sources and len(commands[path]) == 1]
    if not units or clang_version() is None:
        return
    texts = {path: data[path] for path, src in sources.items() if src.dialect in NATIVE}
    if sum(map(len, texts.values())) > 16_000_000:
        return  # shortcut: keep the compiler's temporary snapshot bounded regardless of CLI limits

    try:
        from clang import cindex
    except ImportError:
        LOGGER.info("libclang unavailable; retaining Tree-sitter analysis")
        return
    try:
        compiler = cindex.Index.create()
    except (cindex.LibclangError, OSError):
        LOGGER.info("libclang unavailable; retaining Tree-sitter analysis")
        return

    try:
        with TemporaryDirectory(prefix="repomentor-clang-", dir=scratch) as directory:
            root = Path(directory).resolve()
            virtual = root / "snapshot"
            overlay = root / "overlay.json"
            mapped = []
            for number, (path, source) in enumerate(texts.items()):
                content = root / f"source-{number}"
                content.write_bytes(source)
                mapped.append(
                    {
                        "type": "file",
                        "name": (virtual / path).as_posix(),
                        "external-contents": content.as_posix(),
                    }
                )
            overlay.write_text(
                json.dumps(
                    {
                        "version": 0,
                        "redirecting-with": "redirect-only",
                        "use-external-names": False,
                        "roots": mapped,
                    }
                ),
                encoding="utf-8",
            )
            prefix = virtual.as_posix() + "/"
            for path in units[:16]:
                src = sources[path]
                refs = {
                    (ref.location.line, ref.location.column): ref
                    for ref in src.references
                    if ref.kind == "call"
                }
                if not refs or src.partial:
                    continue
                is_c = src.dialect == "c"
                command = next(iter(commands[path]))
                standard = command.standard or ("c17" if is_c else "c++17")
                args = [
                    "-x",
                    "c" if is_c else "c++",
                    f"-std={standard}",
                    "-nostdinc",
                    "-fno-modules",
                    "-ferror-limit=12",
                    "-fbracket-depth=128",
                    "-ivfsoverlay",
                    overlay.as_posix(),
                    *("-I" + (virtual / item).as_posix() for item in command.include_dirs),
                    *command.defines,
                ]
                try:
                    unit = compiler.parse((virtual / path).as_posix(), args=args)
                except cindex.TranslationUnitLoadError:
                    continue
                if any(item.severity >= cindex.Diagnostic.Error for item in unit.diagnostics):
                    continue
                pending = [unit.cursor]
                while pending:
                    cursor = pending.pop()
                    pending.extend(cursor.get_children())
                    if cursor.kind != cindex.CursorKind.CALL_EXPR:
                        continue
                    loc = cursor.location
                    if loc.file is None or loc.file.name.replace("\\", "/") != prefix + path:
                        continue
                    ref = refs.get((loc.line, loc.column - 1))
                    target = cursor.referenced
                    if (
                        ref is None
                        or target is None
                        or target.kind
                        not in {
                            cindex.CursorKind.FUNCTION_DECL,
                            cindex.CursorKind.CXX_METHOD,
                            cindex.CursorKind.CONSTRUCTOR,
                        }
                    ):
                        continue
                    if target.kind == cindex.CursorKind.CXX_METHOD and target.is_virtual_method():
                        continue
                    definition = target.get_definition() or target
                    target_loc = definition.location
                    if target_loc.file is None:
                        continue
                    name = target_loc.file.name.replace("\\", "/")
                    target_file = (
                        sources.get(name[len(prefix) :]) if name.startswith(prefix) else None
                    )
                    if target_file is None or target_file.partial:
                        continue
                    # The C-index spelling position lies inside the corresponding syntax span.
                    candidates = [
                        symbol
                        for symbol in target_file.symbols
                        if symbol.kind in {"function", "method", "constructor", "declaration"}
                        and symbol.qualified_name.rsplit("::", 1)[-1] == definition.spelling
                        and (symbol.location.line, symbol.location.column)
                        <= (target_loc.line, target_loc.column - 1)
                        <= (symbol.location.end_line, symbol.location.end_column)
                    ]
                    if len(candidates) == 1:
                        yield ref, candidates[0]
    except OSError:
        LOGGER.info("libclang snapshot could not be opened; retaining Tree-sitter analysis")
