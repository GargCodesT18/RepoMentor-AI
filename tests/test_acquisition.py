import stat
import subprocess
import time
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

import pytest
from fastapi.testclient import TestClient
from test_repositories import GIT, git

from apps.api.config import ServerSettings
from apps.api.contracts import Submission
from apps.api.jobs import Supervisor
from apps.api.main import create_app
from apps.api.store import Store
from apps.api.worker import RETRY_ACQUISITION, run_job
from repomentor.core.config import Settings
from repomentor.core.errors import AnalysisError
from repomentor.engine import analyze
from repomentor.intelligence.git_evolution import analyze_evolution
from repomentor.repositories.archive import inventory_archive

URL = "https://github.com/example/repository"
SHA = "1" * 40


def archive_fixture(path: Path) -> None:
    with ZipFile(path, "x", compression=ZIP_DEFLATED) as archive:
        archive.comment = SHA.encode()
        archive.writestr("project/", b"")
        archive.writestr("project/src/main.py", b"def run(): return 2\n")
        archive.writestr("project/README.md", b"# Repository overview\n")
        archive.writestr("project/.env", b"secret")
        archive.writestr("project/../../escape.py", b"forbidden")
        link = ZipInfo("project/link.py")
        link.external_attr = (stat.S_IFLNK | 0o777) << 16
        archive.writestr(link, b"src/main.py")


def test_archive_snapshot_end_to_end(tmp_path: Path, monkeypatch) -> None:
    def download(url, revision, path, limit, timeout):
        assert url == URL and revision == SHA
        archive_fixture(path)

    monkeypatch.setattr("apps.api.worker.download", download)
    config = ServerSettings(data_dir=tmp_path)
    with TestClient(create_app(config, start_workers=False)) as client:
        job = client.post("/api/jobs", json={"url": URL, "revision": SHA}).json()["id"]
        assert Store(tmp_path).claim() == job
        assert run_job(config, job, 2) == 0
        base = f"/api/snapshots/{job}"
        meta = client.get(base).json()
        assert meta["snapshot"]["revision"] == SHA and meta["metrics"]["parsed_modules"] == 1
        assert meta["structure"]["files"] == 2 and meta["evolution"]["commits_compared"] == 0
        assert "archive" in meta["limitations"][0]
        assert client.get(base + "/source", params={"path": "src/main.py"}).json()["lines"] == [
            "def run(): return 2"
        ]
        assert client.post(base + "/retrieve", json={"question": "repository overview"}).json()[
            "retrieval"
        ]["hits"]
        assert client.get(base + "/source", params={"path": "link.py"}).status_code == 404
        assert "archive" in client.get(base + "/export?format=html").text
        assert not (tmp_path / "escape.py").exists()


def test_archive_revision_budget_and_ambiguity(tmp_path: Path) -> None:
    path = tmp_path / "repo"
    archive_fixture(path)
    settings = Settings(partial=True, max_total_bytes=25)
    with pytest.raises(AnalysisError, match="revision"):
        inventory_archive(path, "id", "2" * 40, settings)
    manifest, python = inventory_archive(path, "id", SHA, settings)
    assert not python and [file.status for file in manifest.files] == ["included", "budget"]
    with ZipFile(path, "a") as archive, pytest.warns(UserWarning, match="Duplicate"):
        archive.writestr("project/README.md", b"other")
    with pytest.raises(AnalysisError, match="ambiguous"):
        inventory_archive(path, "id", SHA, settings)


def test_pack_overflow_retries_once_then_publishes_archive(tmp_path: Path, monkeypatch) -> None:
    config = ServerSettings(data_dir=tmp_path, max_git_disk_bytes=1_000_000)
    store = Store(tmp_path)
    supervisor = Supervisor(config, store)
    attempts = []

    class Process:
        def __init__(self, code):
            self.code = code

        def poll(self):
            return self.code

    def spawn(job_id, attempt=0):
        attempts.append(attempt)
        work = store.root / "sources" / job_id
        assert not work.exists()
        if attempt == 0:
            pack = work / "repo" / "objects" / "pack"
            pack.mkdir(parents=True)
            with (pack / "tmp_pack").open("wb") as output:
                output.truncate(config.max_git_disk_bytes + 1)
            return Process(None)
        if attempt == 1:
            return Process(RETRY_ACQUISITION)
        return Process(run_job(config, job_id, attempt))

    monkeypatch.setattr(supervisor, "_spawn", spawn)
    monkeypatch.setattr("apps.api.jobs.terminate_tree", lambda process: None)
    monkeypatch.setattr(
        "apps.api.worker.download", lambda url, rev, path, limit, timeout: archive_fixture(path)
    )
    with TestClient(create_app(config, start_workers=False)) as client:
        job = client.post("/api/jobs", json={"url": URL}).json()["id"]
        supervisor.start()
        try:
            deadline = time.monotonic() + 15
            while (
                store.worker_job(job)["status"] in {"running", "queued"}
                and time.monotonic() < deadline
            ):
                time.sleep(0.05)
            assert store.worker_job(job)["status"] == "completed"
            assert attempts == [0, 1, 2]
        finally:
            supervisor.close()


def test_analysis_timeout_stops_worker_and_discards_its_unpublished_source(
    tmp_path: Path, monkeypatch
) -> None:
    config = ServerSettings(data_dir=tmp_path, job_timeout=10)
    store = Store(tmp_path)
    store.setup()
    job = store.submit("local", Submission(url=URL), 4)
    supervisor = Supervisor(config, store)
    work = store.root / "sources" / job.id
    seconds = iter((0, 0, 11))

    class Stalled:
        def poll(self):
            return None

    def spawn(job_id, attempt=0):
        assert (job_id, attempt) == (job.id, 0)
        work.mkdir()
        store.progress(job.id, "mapping", 35)
        return Stalled()

    def terminate(process):
        assert isinstance(process, Stalled)
        supervisor.stopping.set()

    monkeypatch.setattr(supervisor, "_spawn", spawn)
    monkeypatch.setattr("apps.api.jobs.terminate_tree", terminate)
    monkeypatch.setattr("apps.api.jobs.monotonic", lambda: next(seconds, 11))
    supervisor._run()
    failed = store.view(store.worker_job(job.id))
    assert failed.status == "failed"
    assert failed.error and "exceeded the time limit" in failed.error
    assert not work.exists()


@pytest.mark.skipif(GIT is None, reason="Git unavailable")
def test_partial_clone_keeps_history_and_marks_filtered_and_budget_files(tmp_path: Path) -> None:
    origin = tmp_path / "origin"
    origin.mkdir()
    git(origin, "init", "--template=")
    git(origin, "config", "uploadpack.allowFilter", "true")
    git(origin, "config", "user.email", "fixture@example.invalid")
    git(origin, "config", "user.name", "Fixture")
    git(origin, "config", "commit.gpgsign", "false")
    git(origin, "config", "core.autocrlf", "false")
    (origin / "huge.txt").write_bytes(b"x" * 200)
    (origin / "main.py").write_bytes(b"x = 1\n")
    for n in range(3):
        (origin / "more.py").write_bytes(f"value = {n}\n".encode())
        git(origin, "add", ".")
        git(origin, "commit", "-qm", "change")
    root = tmp_path / "repo"
    subprocess.run(
        [
            GIT,
            "clone",
            "--bare",
            "--template=",
            "--depth=2",
            "--filter=blob:limit=32",
            origin.as_uri(),
            str(root),
        ],
        check=True,
        capture_output=True,
    )
    git(root, "remote", "set-url", "origin", URL)
    settings = Settings(partial=True, max_total_bytes=8)
    report = analyze(root, settings=settings)
    assert {f.path: f.status for f in report.manifest.files} == {
        "main.py": "included",
        "more.py": "budget",
        "huge.txt": "filtered",
    }
    assert report.manifest.limitations and report.history.change_frequency == {"more.py": 1}
    assert analyze_evolution(report, root, settings=settings).commits_compared == 1
    limited = analyze(root, settings=Settings(partial=True, max_entries=1))
    assert (
        len(limited.manifest.files) == 1 and "Inventory covers" in limited.manifest.limitations[0]
    )
