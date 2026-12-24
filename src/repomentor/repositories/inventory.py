"""Create a shared file inventory and retain bounded source bytes for analysis."""

import hashlib
import io
import json
import os
import stat
import tokenize
from collections.abc import Callable, Iterable, Iterator
from functools import lru_cache, partial
from pathlib import Path, PurePosixPath
from typing import Literal, TypedDict

from repomentor.analysis.languages import LANGUAGES as PARSER_LANGUAGES
from repomentor.analysis.languages import config_file, grammar
from repomentor.core.config import Settings
from repomentor.core.errors import AnalysisError
from repomentor.core.models import FileRecord, Manifest
from repomentor.repositories.git import Git, github_identity

IGNORED_DIRS = frozenset(
    {
        ".git",
        ".repomentor",
        ".aws",
        ".ssh",
        ".gnupg",
        ".venv",
        "venv",
        "env",
        "__pycache__",
        "node_modules",
        "dist",
        "build",
        ".idea",
        ".vscode",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
        ".tox",
        ".ipynb_checkpoints",
        ".cache",
    }
)
LANGUAGES = {
    **PARSER_LANGUAGES,
    ".ipynb": "Jupyter",
    ".svelte": "Svelte",
    ".vue": "Vue",
    ".astro": "Astro",
    ".razor": "Razor",
    ".dart": "Dart",
    ".mdx": "MDX",
    ".prisma": "Prisma",
    ".cs": "C#",
    ".go": "Go",
    ".rs": "Rust",
    ".kt": "Kotlin",
    ".kts": "Kotlin",
    ".swift": "Swift",
    ".scala": "Scala",
    ".groovy": "Groovy",
    ".gradle": "Gradle",
    ".lua": "Lua",
    ".ex": "Elixir",
    ".exs": "Elixir",
    ".erl": "Erlang",
    ".clj": "Clojure",
    ".hs": "Haskell",
    ".ml": "OCaml",
    ".m": "Objective-C / MATLAB",
    ".mm": "Objective-C++",
    ".zig": "Zig",
    ".sol": "Solidity",
    ".rb": "Ruby",
    ".php": "PHP",
    ".html": "HTML",
    ".css": "CSS",
    ".scss": "SCSS",
    ".sql": "SQL",
    ".r": "R",
    ".sh": "Shell",
    ".ps1": "PowerShell",
    ".bat": "Batch",
    ".cmd": "Batch",
    ".tf": "HCL",
    ".md": "Markdown",
    ".rst": "reStructuredText",
    ".txt": "Text",
    ".json": "JSON",
    ".yaml": "YAML",
    ".yml": "YAML",
    ".xml": "XML",
    ".toml": "TOML",
    ".ini": "INI",
    ".cfg": "INI",
}
BINARY = frozenset(
    {
        ".png",
        ".webp",
        ".woff",
        ".woff2",
        ".ttf",
        ".jpg",
        ".jpeg",
        ".gif",
        ".bmp",
        ".ico",
        ".pkl",
        ".zip",
        ".gz",
        ".pdf",
        ".exe",
        ".dll",
        ".so",
        ".pyc",
        ".whl",
        ".parquet",
        ".bin",
    }
)
CONFIG = frozenset({".json", ".yaml", ".yml", ".xml", ".toml", ".ini", ".cfg"})
SENSITIVE = frozenset(
    {
        ".env",
        ".netrc",
        ".npmrc",
        ".pypirc",
        ".git-credentials",
        "id_rsa",
        "id_ed25519",
        "credentials.json",
        "secrets.json",
        "secrets.yaml",
        "secrets.yml",
        "service-account.json",
    }
)
SENSITIVE_SUFFIXES = frozenset({".pem", ".key", ".p12", ".pfx"})
SourceEntry = tuple[str, int, Callable[[], bytes]]


class FileAttributes(TypedDict):
    path: str
    size_bytes: int
    language: str
    role: str


def safe_path(value: str) -> bool:
    parts = value.split("/")
    if (
        len(value) > 4096
        or any(ord(c) < 32 or ord(c) == 127 for c in value)
        or "\\" in value
        or ":" in value
        or any(part in {"", ".", ".."} for part in parts)
    ):
        return False
    if any(0xD800 <= ord(char) <= 0xDFFF for char in value):
        return False
    if any(part.casefold() in IGNORED_DIRS for part in parts):
        return False
    return all(
        name not in SENSITIVE
        and not name.startswith(".env.")
        and PurePosixPath(name).suffix not in SENSITIVE_SUFFIXES
        for name in map(str.casefold, parts)
    )


@lru_cache(maxsize=8192)
def describe(path: str) -> tuple[str, str]:
    file = PurePosixPath(path.lower())
    suffix = file.suffix
    if file.name.startswith("dockerfile"):
        return "Dockerfile", "configuration"
    if file.name in {".gitignore", ".gitattributes", ".python-version"}:
        return "Text", "configuration"
    if file.name in {"readme", "license", "copying"}:
        return "Text", "documentation"
    language = "C++" if PurePosixPath(path).suffix == ".C" else LANGUAGES.get(suffix, "Other")
    if (
        {"test", "tests"} & set(file.parts[:-1])
        or file.stem.startswith("test_")
        or (file.stem.endswith("_test") or file.stem.endswith((".spec", ".test")))
    ):
        return language, "test"
    if suffix in {".md", ".mdx", ".rst", ".txt"}:
        return language, "documentation"
    if suffix in CONFIG:
        return language, "configuration"
    return language, "source" if language != "Other" else "other"


def _ordinary(path: Path) -> os.stat_result | None:
    info = path.lstat()
    reparse = getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    return None if reparse or stat.S_ISLNK(info.st_mode) else info


def _worktree(root: Path, settings: Settings) -> Iterator[SourceEntry]:
    def read(path: Path) -> bytes:
        before = _ordinary(path)
        if before is None or not stat.S_ISREG(before.st_mode) or path.resolve() != path:
            raise OSError("Path changed during scan.")
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
        flags |= getattr(os, "O_BINARY", 0)
        with open(path, "rb", opener=lambda name, _: os.open(name, flags)) as stream:
            if not os.path.samestat(before, os.fstat(stream.fileno())):
                raise OSError("Path changed during scan.")
            return stream.read(settings.max_file_bytes + 1)

    def walk_error(error: OSError) -> None:
        raise AnalysisError("A repository directory could not be read.") from error

    count = 0
    for directory, dirs, files in os.walk(root, onerror=walk_error):
        count += len(dirs) + len(files)
        if count > settings.max_entries:
            raise AnalysisError("Repository exceeds the entry limit.")
        parent = Path(directory)
        dirs[:] = [
            name
            for name in sorted(dirs)
            if safe_path((parent / name).relative_to(root).as_posix())
            and _ordinary(parent / name) is not None
            and not (parent / name / ".git").exists()
        ]
        for name in sorted(files):
            path = parent / name
            relative = path.relative_to(root).as_posix()
            if safe_path(relative):
                info = _ordinary(path)
                if info is not None and stat.S_ISREG(info.st_mode):
                    yield relative, info.st_size, partial(read, path)


def _eligible(path: str, size: int, settings: Settings) -> bool:
    return describe(path)[0] != "Other" and size <= settings.max_file_bytes


def _committed(
    git: Git, revision: str, settings: Settings, notes: list[str]
) -> Iterator[SourceEntry]:
    raw, truncated = git.prefix(
        "ls-tree", "-r", "-z", revision, limit=min(32_000_000, settings.max_entries * 1024)
    )
    rows = raw.split(b"\0")[:-1]
    if truncated or len(rows) > settings.max_entries:
        if not settings.partial:
            raise AnalysisError("Committed tree exceeds the entry limit.")
        notes.append(
            f"Inventory covers a selection of up to {settings.max_entries} entries from the Git tree."
        )
    candidates = []
    for row in rows:
        metadata, raw_path = row.split(b"\t", 1)
        mode, _, oid = metadata.split()
        path = os.fsdecode(raw_path)
        if mode in {b"100644", b"100755"} and safe_path(path):
            candidates.append((path, oid))
    candidates.sort(key=lambda item: priority(item[0]))
    candidates = candidates[: settings.max_entries]
    ids = list(dict.fromkeys(oid for _, oid in candidates))
    sizes: dict[bytes, int] = {}
    if ids:
        checks = git.run(
            "cat-file",
            "--batch-check=%(objectname) %(objecttype) %(objectsize)",
            payload=b"\n".join(ids) + b"\n",
        ).splitlines()
        if len(checks) != len(ids):
            raise AnalysisError("Git returned incomplete blob metadata.")
        promisor = (
            b" missing" in b"\n".join(checks)
            and git.run("config", "--get", "remote.origin.promisor", optional=True).strip()
            == b"true"
        )
        for oid, result in zip(ids, checks, strict=True):
            fields = result.split()
            if fields == [oid, b"missing"] and promisor:
                sizes[oid] = -1
            elif len(fields) == 3 and fields[:2] == [oid, b"blob"]:
                sizes[oid] = int(fields[2])
            else:
                raise AnalysisError("Git returned an unexpected object.")
    entries = [(path, sizes[oid], oid) for path, oid in candidates]
    blob_sizes: dict[bytes, int] = {}
    total = 0
    for path, size, oid in entries:
        if size >= 0 and _eligible(path, size, settings):
            if total + size > settings.max_total_bytes:
                if not settings.partial:
                    raise AnalysisError("Repository exceeds the total readable-byte limit.")
                continue
            total += size
            blob_sizes[oid] = size

    blobs = _batch_blobs(git, blob_sizes)
    for path, size, oid in entries:
        yield path, size, partial(blobs.__getitem__, oid)


def _batch_blobs(git: Git, blob_sizes: dict[bytes, int]) -> dict[bytes, bytes]:
    blobs: dict[bytes, bytes] = {}
    if blob_sizes:
        batch = io.BytesIO(git.run("cat-file", "--batch", payload=b"\n".join(blob_sizes) + b"\n"))
        for oid, size in blob_sizes.items():
            if batch.readline().split() != [oid, b"blob", str(size).encode()]:
                raise AnalysisError("Git returned an unexpected blob.")
            content = batch.read(size)
            if len(content) != size or batch.read(1) != b"\n":
                raise AnalysisError("Git returned an incomplete blob.")
            blobs[oid] = content
    return blobs


def stored_commit_text(git: Git, manifest: Manifest, settings: Settings) -> dict[str, bytes]:
    """Read a published inventory against its immutable tree, including legacy inventories."""
    records = [file for file in manifest.files if file.status == "included"]
    if (
        len(records) > settings.max_entries
        or sum(file.size_bytes for file in records) > settings.max_total_bytes
        or any(
            not safe_path(file.path) or not 0 <= file.size_bytes <= settings.max_file_bytes
            for file in records
        )
    ):
        raise AnalysisError("Stored inventory exceeds the source-reading limits.")
    if not records:
        return {}
    names = [f"{manifest.revision}:{file.path}".encode() for file in records]
    checks = git.run("cat-file", "--batch-check", payload=b"\n".join(names) + b"\n").splitlines()
    if len(checks) != len(records):
        raise AnalysisError("Git returned incomplete source metadata.")
    sizes = {}
    ids = []
    for file, line in zip(records, checks, strict=True):
        fields = line.split()
        if len(fields) != 3 or fields[1:] != [b"blob", str(file.size_bytes).encode()]:
            raise AnalysisError("Git source size differs from the stored snapshot.")
        ids.append(fields[0])
        sizes[fields[0]] = file.size_bytes
    blobs = _batch_blobs(git, sizes)
    data = {}
    for file, oid in zip(records, ids, strict=True):
        content = blobs[oid]
        if hashlib.sha256(content).hexdigest() != file.sha256:
            raise AnalysisError("Git source content differs from the stored snapshot.")
        data[file.path] = content
    return data


def decode_text(data: bytes, language: str) -> str:
    encoding = (
        tokenize.detect_encoding(io.BytesIO(data).readline)[0]
        if language == "Python"
        else "utf-8-sig"
    )
    return data.decode(encoding)


def source_lines(text: str) -> list[str]:
    normalized = text.replace("\r\n", "\n").replace("\r", "\n").removesuffix("\n")
    return normalized.split("\n") if text else []


def _record(
    path: str, size: int, read: Callable[[], bytes], settings: Settings
) -> tuple[FileRecord, bytes | None]:
    language, role = describe(path)
    attributes = FileAttributes(path=path, size_bytes=size, language=language, role=role)
    if PurePosixPath(path.lower()).suffix in BINARY:
        return FileRecord(**attributes, status="binary"), None
    if language == "Other":
        return FileRecord(**attributes, status="unsupported"), None
    if size > settings.max_file_bytes:
        return FileRecord(**attributes, status="oversize"), None
    try:
        data = read()
        if len(data) > settings.max_file_bytes or len(data) != size:
            raise OSError("File size changed during scan.")
        if b"\0" in data:
            return FileRecord(**attributes, status="binary"), None
        text = decode_text(data, language)
    except (OSError, ValueError, SyntaxError, LookupError, OverflowError):
        return FileRecord(**attributes, status="unreadable"), None
    return FileRecord(
        **attributes,
        status="included",
        sha256=hashlib.sha256(data).hexdigest(),
        lines=text.count("\n")
        + text.count("\r")
        - text.count("\r\n")
        + int(bool(text) and not text.endswith(("\n", "\r"))),
    ), data


def repository_id(root: Path, git: Git | None, identity: str | None = None) -> str:
    if identity is None and git is not None:
        origin = git.run("config", "--local", "--get", "remote.origin.url", optional=True)
        identity = github_identity(origin.decode("utf-8", "replace").strip())
    return hashlib.sha256((identity or os.path.normcase(str(root))).encode()).hexdigest()


def inventory(
    root: Path,
    git: Git | None,
    revision: str | None,
    committed: bool,
    identity: str | None,
    settings: Settings,
    *,
    include_text: bool = False,
) -> tuple[Manifest, dict[str, bytes]]:
    notes: list[str] = []
    entries: Iterable[SourceEntry]
    if committed:
        assert git is not None and revision is not None
        entries = _committed(git, revision, settings, notes)
    else:
        entries = _worktree(root, settings)
    return inventory_entries(
        entries,
        repository_id(root, git, identity),
        revision,
        "commit" if committed else "worktree",
        settings,
        include_text,
        notes,
    )


def priority(path: str) -> tuple[int, str]:
    _, role = describe(path)
    name = PurePosixPath(path).name.lower()
    rank = (
        0
        if name.startswith("readme")
        or name in {"pyproject.toml", "setup.py", "setup.cfg"}
        or config_file(path)
        else (1 if grammar(path) else 2 if role in {"source", "documentation"} else 3)
    )
    return rank, path


def inventory_entries(
    entries: Iterable[SourceEntry],
    repo_id: str,
    revision: str | None,
    mode: Literal["worktree", "commit", "archive"],
    settings: Settings,
    include_text: bool,
    notes: list[str],
) -> tuple[Manifest, dict[str, bytes]]:
    files = []
    readable_files = {}
    total = 0
    for path, size, read in sorted(entries, key=lambda item: priority(item[0])):
        language, role = describe(path)
        if size < 0 or (
            _eligible(path, size, settings) and total + size > settings.max_total_bytes
        ):
            if size >= 0 and not settings.partial:
                raise AnalysisError("Repository exceeds the total readable-byte limit.")
            record = FileRecord(
                path=path,
                size_bytes=max(size, 0),
                language=language,
                role=role,
                status="filtered" if size < 0 else "budget",
            )
            data = None
        else:
            if _eligible(path, size, settings):
                total += size
            record, data = _record(path, size, read, settings)
        files.append(record)
        if data is not None and (include_text or grammar(path) is not None or config_file(path)):
            readable_files[path] = data
    files.sort(key=lambda file: file.path)
    readable_files = dict(sorted(readable_files.items()))
    filtered = sum(file.status == "filtered" for file in files)
    budget = sum(file.status == "budget" for file in files)
    if filtered:
        notes.append(
            f"Git omitted content for {filtered} filtered files. Their sizes are excluded from byte totals."
        )
    if budget:
        notes.append(f"The readable-byte budget excluded content for {budget} inventoried files.")
    payload: list[object] = [repo_id, revision, mode, [file.model_dump() for file in files]]
    if notes:
        payload.append(notes)
    snapshot = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
    return Manifest(
        repository_id=repo_id,
        snapshot_id=snapshot,
        revision=revision,
        limitations=tuple(notes),
        mode=mode,
        files=tuple(files),
    ), readable_files
