"""Optional local BGE embeddings with CUDA and CPU execution."""

from collections.abc import Sequence
from importlib.metadata import version
from typing import Any, Protocol

MODEL = "BAAI/bge-small-en-v1.5"
REVISION = "5c38ec7c405ec4b44b94cc5a9bb96e735b38267a"
QUERY_PREFIX = "Represent this sentence for searching relevant passages: "


class Embedder(Protocol):
    @property
    def cache_key(self) -> str: ...

    def encode(self, texts: Sequence[str], *, query: bool = False) -> list[list[float]]: ...


class BGE:
    def __init__(self, *, device: str = "auto", allow_download: bool = False) -> None:
        if device not in {"auto", "cpu", "cuda"}:
            raise ValueError("Use auto, cpu, or cuda.")
        self.device = device
        self.allow_download = allow_download
        self._model: Any = None
        self.actual_device: str | None = None

    @property
    def cache_key(self) -> str:
        return f"{MODEL}@{REVISION}/sentence-transformers-{version('sentence-transformers')}/v1"

    def _load(self, device: str) -> None:
        from sentence_transformers import SentenceTransformer

        self._model = SentenceTransformer(
            MODEL,
            revision=REVISION,
            device=device,
            trust_remote_code=False,
            local_files_only=not self.allow_download,
            token=False,
            model_kwargs={"use_safetensors": True},
        )
        self.actual_device = device

    def encode(self, texts: Sequence[str], *, query: bool = False) -> list[list[float]]:
        import torch

        device = "cuda" if self.device != "cpu" and torch.cuda.is_available() else "cpu"
        values = [QUERY_PREFIX + text for text in texts] if query else list(texts)
        try:
            if self._model is None:
                self._load(device)
            return self._vectors(values)
        except RuntimeError:
            if (self.actual_device or device) != "cuda":
                raise
            self._model = None
            self._load("cpu")
            return self._vectors(values)

    def _vectors(self, values: list[str]) -> list[list[float]]:
        rows = self._model.encode(
            values,
            normalize_embeddings=True,
            show_progress_bar=False,
            batch_size=8,
        )
        return [[float(value) for value in row] for row in rows]
