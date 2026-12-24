"""Run optional embeddings in a reusable, deadline-bound process."""

import os
import re
import subprocess
import sys
from contextlib import redirect_stdout, suppress
from functools import lru_cache
from queue import Empty, Queue
from threading import Thread, Timer

from pydantic import ValidationError

from apps.api.config import ServerSettings
from apps.api.contracts import Question
from apps.api.jobs import terminate_tree, worker_environment
from apps.api.store import Store
from repomentor.core.models import AnalysisReport, Record
from repomentor.intelligence.retrieval import RepositoryIndex, build_index
from repomentor.intelligence.retrieval.embedding import BGE
from repomentor.intelligence.retrieval.models import RetrievalResult

RESPONSE_LIMIT = 180_000
READY = b"ready\n"
UNAVAILABLE = b"unavailable\n"


class InferenceRequest(Record):
    key: str
    question: Question


def exchange(process: subprocess.Popen[bytes], payload: bytes, output: Queue[bytes]) -> None:
    if process.stdin is None or process.stdout is None:
        output.put(b"")
        return
    try:
        process.stdin.write(payload + b"\n")
        process.stdin.flush()
        output.put(process.stdout.readline(RESPONSE_LIMIT + 1))
    except OSError:
        output.put(b"")


class SemanticWorker:
    """Only one API caller uses the pipe at a time, enforced by the workspace."""

    def __init__(self, config: ServerSettings) -> None:
        self.config = config
        self.process: subprocess.Popen[bytes] | None = None
        self.warming: Queue[bytes] | None = None
        self.available = True

    def start(self) -> subprocess.Popen[bytes]:
        env = worker_environment()
        env.setdefault("OMP_NUM_THREADS", "4")
        env.setdefault("MKL_NUM_THREADS", "4")
        return subprocess.Popen(
            [sys.executable, "-m", "apps.api.semantic", self.config.model_dump_json()],
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            start_new_session=os.name != "nt",
            creationflags=int(getattr(subprocess, "CREATE_NO_WINDOW", 0)),
        )

    def close(self) -> None:
        process, self.process = self.process, None
        self.warming = None
        if process is not None:
            terminate_tree(process)
            for stream in (process.stdin, process.stdout):
                if stream is not None:
                    with suppress(OSError):
                        stream.close()

    def prepare(self) -> None:
        self.close()
        try:
            process = self.start()
        except OSError:
            return
        self.process = process
        ready: Queue[bytes] = Queue(maxsize=1)
        self.warming = ready

        def await_ready() -> None:
            try:
                ready.put(process.stdout.readline(32) if process.stdout is not None else b"")
            except (OSError, ValueError):
                ready.put(b"")

        Thread(target=await_ready, daemon=True).start()

    def search(self, key: str, request: Question) -> RetrievalResult | None:
        if not self.available:
            return None
        if self.warming is not None:
            try:
                status = self.warming.get_nowait()
            except Empty:
                return None
            self.warming = None
            if status != READY:
                self.available = status != UNAVAILABLE
                self.close()
                return None
        if self.process is None or self.process.poll() is not None:
            self.prepare()
            return None
        response: Queue[bytes] = Queue(maxsize=1)
        payload = InferenceRequest(key=key, question=request).model_dump_json().encode()
        Thread(target=exchange, args=(self.process, payload, response), daemon=True).start()
        try:
            output = response.get(timeout=self.config.semantic_timeout)
            if not output or len(output) > RESPONSE_LIMIT:
                raise ValueError("Invalid inference response length.")
            return RetrievalResult.model_validate_json(output)
        except (Empty, ValueError, ValidationError):
            self.close()
            return None


def main(config: ServerSettings) -> None:
    store = Store(config.data_dir)
    embedder = BGE()
    deadline = Timer(180, os._exit, args=(1,))
    deadline.daemon = True
    deadline.start()
    try:
        with redirect_stdout(sys.stderr):
            embedder.encode(("Warm the local retrieval model.",), query=True)
    except (ImportError, OSError, RuntimeError, ValueError):
        sys.stdout.buffer.write(UNAVAILABLE)
        sys.stdout.buffer.flush()
        return
    finally:
        deadline.cancel()
    sys.stdout.buffer.write(READY)
    sys.stdout.buffer.flush()

    @lru_cache(maxsize=2)
    def index(key: str, generation: str | None) -> RepositoryIndex:
        row = store.snapshot(key)
        if row is None or not re.fullmatch(r"[a-f0-9]{32}", row["source_id"]):
            raise ValueError("Snapshot source is unavailable.")
        root = store.root / "sources" / row["source_id"]
        report = AnalysisReport.model_validate_json(row["analysis"])
        return build_index(
            report,
            root / "repo",
            cache_dir=root / "index",
            embedder=embedder,
            settings=config.analysis,
        )

    while raw := sys.stdin.buffer.readline(16_000):
        try:
            request = InferenceRequest.model_validate_json(raw)
            with redirect_stdout(sys.stderr):
                result = index(request.key, store.source_id(request.key)).search(
                    request.question.question, top_k=request.question.top_k
                )
            output = result.model_dump_json().encode("utf-8")
        except Exception:
            output = b""
        sys.stdout.buffer.write(output + b"\n")
        sys.stdout.buffer.flush()


if __name__ == "__main__":
    main(ServerSettings.model_validate_json(sys.argv[1]))
