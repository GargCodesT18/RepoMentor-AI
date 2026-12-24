"""Bounded subprocess lifecycle for durable local jobs."""

import os
import signal
import sqlite3
import subprocess
import sys
from contextlib import suppress
from dataclasses import dataclass
from threading import Event, Thread
from time import monotonic

from apps.api.config import ServerSettings
from apps.api.store import Store
from apps.api.telemetry import event
from apps.api.worker import RETRY_ACQUISITION, STRATEGIES, discard_unpublished, over_disk_limit


def terminate_tree(process: subprocess.Popen[bytes]) -> None:
    if process.poll() is not None:
        return
    if sys.platform == "win32":
        taskkill = os.path.join(
            os.environ.get("SYSTEMROOT", r"C:\Windows"), "System32", "taskkill.exe"
        )
        with suppress(OSError, subprocess.TimeoutExpired):
            subprocess.run(
                [taskkill, "/PID", str(process.pid), "/T", "/F"],
                capture_output=True,
                check=False,
                timeout=5,
            )
        if process.poll() is None:
            process.kill()
    else:
        with suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGKILL)
    process.wait(timeout=10)


def worker_environment() -> dict[str, str]:
    allowed = {
        "PATH",
        "PATHEXT",
        "COMSPEC",
        "SYSTEMROOT",
        "WINDIR",
        "TEMP",
        "TMP",
        "TMPDIR",
        "HOME",
        "USERPROFILE",
        "HOMEDRIVE",
        "HOMEPATH",
        "APPDATA",
        "LOCALAPPDATA",
        "LANG",
        "LC_ALL",
        "PYTHONIOENCODING",
        "PYTHONPATH",
        "CUDA_VISIBLE_DEVICES",
        "HF_HOME",
        "HF_HUB_CACHE",
        "SENTENCE_TRANSFORMERS_HOME",
        "OMP_NUM_THREADS",
        "MKL_NUM_THREADS",
        "HF_HUB_DISABLE_PROGRESS_BARS",
    }
    return {key: value for key, value in os.environ.items() if key.upper() in allowed}


@dataclass
class ActiveJob:
    process: subprocess.Popen[bytes]
    started: float
    attempt_started: float
    attempt: int = 0


class Supervisor:
    def __init__(self, config: ServerSettings, store: Store) -> None:
        self.config = config
        self.store = store
        self.stopping = Event()
        self.thread = Thread(target=self._run, daemon=True)

    def start(self) -> None:
        self.thread.start()

    def close(self) -> None:
        self.stopping.set()
        # Hold the data-directory lease until all bounded shutdown attempts finish.
        self.thread.join()

    def _spawn(self, job_id: str, attempt: int = 0) -> subprocess.Popen[bytes]:
        flags = int(getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return subprocess.Popen(
            [
                sys.executable,
                "-m",
                "apps.api.worker",
                self.config.model_dump_json(),
                job_id,
                str(attempt),
            ],
            env=worker_environment(),
            stdin=subprocess.DEVNULL,
            start_new_session=os.name != "nt",
            creationflags=flags,
        )

    def _poll(self, job_id: str, running: ActiveJob) -> ActiveJob | None:
        process, started = running.process, running.started
        attempt_started, attempt = running.attempt_started, running.attempt
        job = self.store.worker_job(job_id)
        timeout = monotonic() - started >= self.config.job_timeout
        acquiring = job["stage"] in STRATEGIES
        elapsed = monotonic() - attempt_started
        transfer_timeout = acquiring and elapsed >= min(
            self.config.analysis.clone_timeout, self.config.job_timeout / 4
        )
        oversized = acquiring and over_disk_limit(
            self.store.root / "sources" / job_id, self.config.max_git_disk_bytes
        )
        code = process.poll()
        if code is None and not (
            timeout or transfer_timeout or oversized or job["cancel_requested"]
        ):
            return running
        terminate_tree(process)
        if (
            job["status"] == "running"
            and not job["cancel_requested"]
            and not timeout
            and attempt + 1 < len(STRATEGIES)
            and (oversized or transfer_timeout or code == RETRY_ACQUISITION)
        ):
            event(
                self.config.log_events,
                "acquisition_fallback",
                job_id=job_id,
                attempt=attempt,
                next_strategy=STRATEGIES[attempt + 1],
                disk_limited=oversized,
                timed_out=transfer_timeout,
            )
            discard_unpublished(self.store, job_id, retry=True)
            attempt += 1
            self.store.progress(job_id, STRATEGIES[attempt], 6 + attempt * 4)
            try:
                return ActiveJob(
                    self._spawn(job_id, attempt),
                    started,
                    monotonic(),
                    attempt,
                )
            except OSError:
                pass
        if timeout or transfer_timeout:
            error = (
                "Repository acquisition exceeded the time limit. Check the GitHub URL and try again."
                if acquiring
                else "Analysis exceeded the time limit. Try a smaller revision or raise the server job timeout."
            )
        elif oversized:
            error = "Even the metadata-only Git transfer exceeded the resource budget."
        else:
            error = "Analysis worker exited before publishing. Retry the analysis or check the server logs."
        self.store.stop(job_id, error)
        discard_unpublished(self.store, job_id)
        final = self.store.worker_job(job_id)
        event(
            self.config.log_events,
            "job_finished",
            job_id=job_id,
            status=final["status"],
            duration_ms=round((monotonic() - started) * 1000, 2),
            cache_hit=bool(final["cached"]),
            attempt=attempt,
            exit_code=code,
            cancelled=bool(final["cancel_requested"]),
            timed_out=timeout or transfer_timeout,
            disk_limited=oversized,
        )
        return None

    def _run(self) -> None:
        active: dict[str, ActiveJob] = {}
        try:
            while not self.stopping.is_set():
                try:
                    for job_id, running in tuple(active.items()):
                        pending = self._poll(job_id, running)
                        if pending is None:
                            del active[job_id]
                        else:
                            active[job_id] = pending
                    while len(active) < self.config.workers and not self.stopping.is_set():
                        next_job = self.store.claim()
                        if next_job is None:
                            break
                        try:
                            active[next_job] = ActiveJob(
                                self._spawn(next_job), monotonic(), monotonic()
                            )
                            if self.config.log_events:
                                event(
                                    True,
                                    "job_started",
                                    job_id=next_job,
                                    queue_depth=self.store.queue_depth(),
                                )
                        except OSError:
                            self.store.stop(next_job, "Analysis worker could not start.")
                except (sqlite3.OperationalError, OSError, subprocess.TimeoutExpired) as error:
                    # Keep ownership of active processes and retry transient failures.
                    event(self.config.log_events, "supervisor_retry", reason=type(error).__name__)
                self.stopping.wait(0.25)
        finally:
            for job_id, running in active.items():
                self._shutdown_worker(job_id, running.process)

    def _shutdown_worker(self, job_id: str, process: subprocess.Popen[bytes]) -> None:
        try:
            terminate_tree(process)
        except (OSError, subprocess.TimeoutExpired):
            # Do not remove a workspace if the worker may still be writing to it.
            with suppress(OSError, subprocess.TimeoutExpired):
                process.kill()
                process.wait(timeout=5)
        try:
            self.store.stop(
                job_id, "Server stopped before analysis completed. Submit the repository again."
            )
            if process.poll() is not None:
                discard_unpublished(self.store, job_id)
            else:
                event(True, "worker_shutdown_incomplete", job_id=job_id)
        except (sqlite3.Error, OSError) as error:
            event(True, "worker_cleanup_failed", job_id=job_id, reason=type(error).__name__)
