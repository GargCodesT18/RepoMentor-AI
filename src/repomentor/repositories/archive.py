"""Bounded, read-only access to GitHub codeload ZIP snapshots."""

import hashlib
import http.client
import re
import socket
import ssl
import stat
import struct
import zlib
from collections.abc import Iterator
from contextlib import contextmanager
from functools import partial
from pathlib import Path
from time import monotonic
from zipfile import BadZipFile, ZipFile, ZipInfo

from repomentor.core.config import Settings
from repomentor.core.errors import AnalysisError
from repomentor.core.models import Manifest
from repomentor.repositories.git import github_identity
from repomentor.repositories.inventory import inventory_entries, priority, safe_path
from repomentor.repositories.network import public_addresses


def download(url: str, revision: str | None, path: Path, limit: int, timeout: int) -> None:
    identity = github_identity(url)
    if not identity or (revision is not None and not re.fullmatch(r"[a-fA-F0-9]{40}", revision)):
        raise AnalysisError("Invalid public GitHub archive request.")
    deadline = monotonic() + timeout
    host = "codeload.github.com"
    connection = http.client.HTTPSConnection(host, timeout=min(timeout, 10))
    try:
        # Connect to the checked DNS answer while authenticating the original hostname.
        with socket.create_connection((public_addresses(host)[0], 443), min(timeout, 10)) as raw:
            connection.sock = ssl.create_default_context().wrap_socket(raw, server_hostname=host)
        connection.request(
            "GET",
            f"/{identity.split('/', 1)[1]}/zip/{revision or 'HEAD'}",
            headers={"User-Agent": "RepoMentor"},
        )
        response = connection.getresponse()
        if response.status != 200:
            raise AnalysisError(f"GitHub archive request returned HTTP {response.status}.")
        with path.open("xb") as output:
            while monotonic() < deadline:
                block = response.read(min(65536, limit - output.tell() + 1))
                if not block:
                    return
                if output.tell() + len(block) > limit:
                    raise AnalysisError("GitHub archive exceeds the download budget.")
                output.write(block)
            raise AnalysisError("GitHub archive exceeded its time budget.")
    except (OSError, http.client.HTTPException) as error:
        raise AnalysisError("GitHub archive transfer failed.") from error
    finally:
        connection.close()


@contextmanager
def opened(path: Path, revision: str | None) -> Iterator[tuple[ZipFile, str, str]]:
    # GitHub's ZIP comment identifies the immutable commit. Bound the central
    # directory before ZipFile allocates a Python object for each member.
    try:
        with path.open("rb") as stream:
            stream.seek(-62, 2)
            end = stream.tell()
            sig, disk, directory_disk, local, count, size, offset, length = struct.unpack(
                "<4s4H2IH", stream.read(22)
            )
            sha = stream.read(40).decode("ascii")
            if (
                sig != b"PK\x05\x06"
                or disk
                or directory_disk
                or not 0 < local == count < 65535
                or size > 12_000_000
                or offset + size != end
                or length != 40
                or not re.fullmatch("[0-9a-f]{40}", sha)
                or revision
                and sha != revision.lower()
            ):
                raise AnalysisError("Archive has unsupported metadata or a different Git revision.")
            with ZipFile(stream) as archive:
                if len(archive.infolist()) != count:
                    raise AnalysisError("Archive entry count differs from its directory.")
                prefix, sep, _ = archive.infolist()[0].filename.partition("/")
                if not sep or not safe_path(prefix):
                    raise AnalysisError("Archive has an invalid repository root.")
                yield archive, sha, prefix + "/"
    except (
        BadZipFile,
        EOFError,
        OSError,
        ValueError,
        RuntimeError,
        struct.error,
        zlib.error,
    ) as error:
        raise AnalysisError("GitHub archive could not be verified.") from error


def _read(archive: ZipFile, info: ZipInfo) -> bytes:
    with archive.open(info) as stream:
        return stream.read(info.file_size + 1)


def _files(archive: ZipFile, prefix: str) -> dict[str, ZipInfo]:
    files = {}
    for info in archive.infolist():
        if not info.orig_filename.startswith(prefix):
            raise AnalysisError("Archive contains multiple repository roots.")
        name = info.orig_filename[len(prefix) :]
        kind = stat.S_IFMT(info.external_attr >> 16)
        if info.is_dir() or kind not in {0, stat.S_IFREG} or not safe_path(name):
            continue
        if name in files or info.flag_bits & 1 or info.compress_type not in {0, 8}:
            raise AnalysisError("Archive contains ambiguous or unsupported entries.")
        files[name] = info
    return files


def inventory_archive(
    path: Path,
    repo_id: str,
    revision: str | None,
    settings: Settings,
    *,
    include_text: bool = False,
) -> tuple[Manifest, dict[str, bytes]]:
    notes = ["Source comes from a commit-pinned GitHub archive. Git history is unavailable."]
    with opened(path, revision) as (archive, sha, prefix):
        files = _files(archive, prefix)
        paths = sorted(files, key=priority)
        if len(paths) > settings.max_entries:
            notes.append(
                f"Inventory covers {settings.max_entries} of {len(paths)} eligible archive entries."
            )
        entries = (
            (name, files[name].file_size, partial(_read, archive, files[name]))
            for name in paths[: settings.max_entries]
        )
        return inventory_entries(entries, repo_id, sha, "archive", settings, include_text, notes)


def stored_archive_text(path: Path, manifest: Manifest, settings: Settings) -> dict[str, bytes]:
    # Inventory rules may change while a published archive and its hashes stay immutable.
    records = [file for file in manifest.files if file.status == "included"]
    if (
        len(records) > settings.max_entries
        or sum(file.size_bytes for file in records) > settings.max_total_bytes
        or any(not 0 <= file.size_bytes <= settings.max_file_bytes for file in records)
    ):
        raise AnalysisError("Stored inventory exceeds the source-reading limits.")
    with opened(path, manifest.revision) as (archive, _, prefix):
        files = _files(archive, prefix)
        data = {}
        for record in records:
            info = files.get(record.path)
            if info is None or info.file_size != record.size_bytes:
                raise AnalysisError("Archive source differs from the stored inventory.")
            content = _read(archive, info)
            if hashlib.sha256(content).hexdigest() != record.sha256:
                raise AnalysisError("Archive source content differs from the stored snapshot.")
            data[record.path] = content
        return data


def read_source(path: Path, revision: str | None, name: str, size: int) -> bytes:
    with opened(path, revision) as (archive, _, prefix):
        info = _files(archive, prefix).get(name)
        if info is None or info.file_size != size:
            raise AnalysisError("Archive source size differs from the snapshot.")
        return _read(archive, info)
