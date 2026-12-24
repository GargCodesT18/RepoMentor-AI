"""One isolated analysis process, invoked by the bounded local supervisor."""

import logging
import re
import shutil
import stat
import sys
from collections.abc import Callable
from pathlib import Path
from tempfile import mkdtemp
from time import monotonic

from apps.api.config import ServerSettings
from apps.api.store import CacheMiss, CapacityError, Store
from apps.api.telemetry import event
from repomentor.analysis.languages.clang_assist import clang_version
from repomentor.core.errors import AnalysisError
from repomentor.core.models import ANALYZER_VERSION
from repomentor.engine import analyze, analyze_inventory
from repomentor.intelligence.architecture import assess
from repomentor.intelligence.evidence import fingerprint
from repomentor.intelligence.git_evolution import analyze_evolution
from repomentor.intelligence.retrieval import build_index
from repomentor.repositories.archive import download, inventory_archive
from repomentor.repositories.git import (
    Git,
    RevisionError,
    clone_public,
    github_identity,
    remote_commit,
)
from repomentor.repositories.inventory import repository_id

LOGGER = logging.getLogger(__name__)


def retry_readonly(
    remove: Callable[[str], object], name: str, error: tuple[object, BaseException, object]
) -> None:
    if sys.platform != "win32" or not isinstance(error[1], PermissionError):
        raise error[1]
    Path(name).chmod(stat.S_IREAD | stat.S_IWRITE)
    remove(name)


def over_disk_limit(work: Path, limit: int) -> bool:
    total = 0
    # Packs dominate clone size. Include both completed and in-flight pack files.
    for path in (work / "repo" / "objects" / "pack").glob("*"):
        try:
            total += path.stat().st_size
        except FileNotFoundError:
            continue
        if total > limit:
            return True
    return False


def discard_unpublished(store: Store, job_id: str, *, retry: bool = False) -> None:
    sources = store.root / "sources"
    path = sources / job_id
    if (
        re.fullmatch(r"[a-f0-9]{32}", job_id)
        and path.resolve() == path
        and path.is_dir()
        and not store.protected(job_id, retry=retry)
    ):
        try:
            if not store.known_job(job_id):
                # A restored or empty database cannot prove ownership of these files.
                quarantine = Path(mkdtemp(dir=store.root, prefix="unclaimed-"))
                path.rename(quarantine / job_id)
                LOGGER.warning("Preserved an unrecognized source in an unclaimed directory.")
                return
            shutil.rmtree(path, onerror=retry_readonly)
        except OSError:
            LOGGER.warning("An unpublished Git clone could not be removed.")


# Exit status reserved for a recoverable acquisition failure, before publication.
RETRY_ACQUISITION = 75
STRATEGIES = ("connecting", "retrying", "archive", "tree")


def run_job(config: ServerSettings, job_id: str, attempt: int = 0) -> int:
    store = Store(config.data_dir)
    job = store.worker_job(job_id)
    work = store.root / "sources" / job_id
    if job["status"] != "running" or job["cancel_requested"]:
        store.stop(job_id, "Job cancelled.")
        return 0
    settings = config.analysis
    started = monotonic()
    retired: list[str] = []
    try:
        work.mkdir(exist_ok=False)
        root = work / "repo"
        archive = attempt == 2
        manifest = None
        repo_id = repository_id(root, None, github_identity(job["url"]))
        try:
            if archive:
                sha = (
                    remote_commit(work, settings.git_timeout, job["url"], job["revision"])
                    if job["revision"]
                    else None
                )
                download(
                    job["url"],
                    sha,
                    root,
                    config.max_git_disk_bytes,
                    settings.clone_timeout,
                )
                manifest, analysis_files = inventory_archive(root, repo_id, sha, settings)
                revision = manifest.revision
            else:
                depth = settings.clone_depth if attempt == 0 else min(settings.clone_depth, 5)
                blob_limit = {0: settings.max_file_bytes + 1, 1: 8192, 3: 0}[attempt]
                clone_public(
                    job["url"],
                    work,
                    settings.model_copy(update={"clone_depth": depth}),
                    revision=job["revision"],
                    blob_limit=blob_limit,
                )
                if over_disk_limit(work, config.max_git_disk_bytes):
                    raise AnalysisError("Git transfer exceeded the pack budget.")
                git = Git(root, settings.git_timeout)
                revision = git.revision("HEAD")
        except RevisionError:
            raise
        except AnalysisError:
            if attempt + 1 < len(STRATEGIES):
                return RETRY_ACQUISITION
            raise
        key = fingerprint(
            "web-snapshot-v3",
            ANALYZER_VERSION,
            clang_version(),
            sys.version_info[:2],
            attempt,
            repo_id,
            revision,
            settings.model_dump(mode="json"),
            "lexical-index-v2",
            config.allow_semantic,
        )
        try:
            store.complete(job_id, key, None, config.snapshot_limit)
            return 0
        except CacheMiss:
            pass
        store.progress(job_id, "mapping", 35)
        mapping = monotonic()
        event(
            config.log_events,
            "acquisition_complete",
            job_id=job_id,
            attempt=attempt,
            duration_ms=round((mapping - started) * 1000, 2),
        )
        report = (
            analyze_inventory(manifest, analysis_files, settings, scratch=work)
            if manifest is not None
            else analyze(root, revision=revision, settings=settings, scratch=work)
        )
        event(
            config.log_events,
            "graph_built",
            job_id=job_id,
            duration_ms=round((monotonic() - mapping) * 1000, 2),
            files=report.structure.files,
            module_edges=len(report.module_graph.edges),
            call_edges=len(report.call_graph.edges),
        )
        store.progress(job_id, "measuring", 66)
        architecture = assess(report)
        history = analyze_evolution(report, root, settings=settings, limit=settings.history_limit)
        store.progress(job_id, "indexing", 85)
        indexing = monotonic()
        build_index(report, root, cache_dir=work / "index", settings=settings)
        event(
            config.log_events,
            "index_built",
            job_id=job_id,
            duration_ms=round((monotonic() - indexing) * 1000, 2),
        )
        store.complete(
            job_id,
            key,
            (
                job_id,
                report.model_dump_json(),
                architecture.model_dump_json(),
                history.model_dump_json(),
            ),
            config.snapshot_limit,
            retired,
        )
    except (AnalysisError, CapacityError) as error:
        store.stop(job_id, str(error))
    except (OSError, ImportError) as error:
        event(config.log_events, "worker_error", job_id=job_id, reason=type(error).__name__)
        store.stop(job_id, "Check analysis dependencies, storage permissions and available space.")
    finally:
        for source_id in retired:
            discard_unpublished(store, source_id)
        discard_unpublished(store, job_id)

    return 0


if __name__ == "__main__":
    sys.exit(
        run_job(ServerSettings.model_validate_json(sys.argv[1]), sys.argv[2], int(sys.argv[3]))
    )
