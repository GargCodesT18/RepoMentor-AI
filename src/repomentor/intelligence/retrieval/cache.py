"""Bounded JSON cache for validated chunks and embeddings."""

import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from .models import Chunk

CACHE_VERSION = 1
MAX_CACHE_BYTES = 96_000_000


def read_cache(path: Path, signature: str, chunks: tuple[Chunk, ...]) -> list[list[float]] | None:
    with path.open("rb") as stream:
        data = stream.read(MAX_CACHE_BYTES + 1)
    if len(data) > MAX_CACHE_BYTES:
        raise ValueError("Oversize index cache.")
    payload = json.loads(data)
    expected = [chunk.model_dump(mode="json") for chunk in chunks]
    if payload["signature"] != signature or payload["chunks"] != expected:
        raise ValueError("Index cache integrity check failed.")
    return payload["vectors"]  # type: ignore[no-any-return]


def write_cache(
    path: Path,
    signature: str,
    chunks: tuple[Chunk, ...],
    vectors: tuple[tuple[float, ...], ...] | None,
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary: Path | None = None
    try:
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as file:
            temporary = Path(file.name)
            json.dump(
                {
                    "signature": signature,
                    "chunks": [chunk.model_dump(mode="json") for chunk in chunks],
                    "vectors": vectors,
                },
                file,
                ensure_ascii=False,
                separators=(",", ":"),
                allow_nan=False,
            )
        if temporary.stat().st_size <= MAX_CACHE_BYTES:
            os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
