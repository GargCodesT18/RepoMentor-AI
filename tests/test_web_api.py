import json
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from queue import Queue
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from test_repositories import GIT, git

from apps.api.config import ServerSettings
from apps.api.contracts import Question, Submission
from apps.api.jobs import ActiveJob, Supervisor
from apps.api.main import create_app
from apps.api.semantic import SemanticWorker
from apps.api.store import CapacityError, Store
from apps.api.worker import discard_unpublished, run_job
from repomentor.intelligence.evidence import fingerprint

URL = "https://github.com/fixture/api-test"


def test_configured_abuse_limits_and_redacted_events(tmp_path: Path, monkeypatch) -> None:
    seen = []
    monkeypatch.setattr(
        "apps.api.security.event", lambda enabled, name, **fields: seen.append(fields)
    )
    config = ServerSettings(
        data_dir=tmp_path,
        allowed_hosts="testserver",
        submissions_per_minute=1,
        requests_per_minute=2,
        request_body_bytes=1024,
        log_events=True,
    )
    with TestClient(create_app(config, start_workers=False)) as client:
        first = client.post("/api/jobs", json={"url": URL})
        assert first.status_code == 202 and first.headers["x-request-id"]
        assert seen[-1]["job_id"] == first.json()["id"]
        assert client.post("/api/jobs", json={"url": URL}).status_code == 429
        assert (
            client.post("/api/example", content=iter([b"a" * 600, b"a" * 600])).status_code == 413
        )
        assert client.get("/api/jobs?secret=keep-out-of-logs").status_code == 200
        assert client.get("/api/jobs").status_code == 429
        assert client.get("/api/health").status_code == 200
        assert client.get("/api/health", headers={"Host": "unexpected"}).status_code == 400
        assert "keep-out-of-logs" not in str(seen)
        assert URL not in str(seen)


def test_duplicate_submissions_and_single_data_directory_supervisor(tmp_path: Path) -> None:
    store = Store(tmp_path)
    with store.service_lease():
        with (
            pytest.raises(RuntimeError, match="Another API process"),
            Store(tmp_path).service_lease(),
        ):
            pytest.fail("The second lease must be rejected")
        store.setup()
        request = Submission(url=URL)
        with ThreadPoolExecutor(max_workers=4) as pool:
            jobs = list(pool.map(lambda _: store.submit("browser-one", request, 10), range(8)))
        assert len({job.id for job in jobs}) == 1
        another = store.submit("browser-two", request, 10)
        assert another.id != jobs[0].id
        assert store.claim() == jobs[0].id
        assert store.claim() is None
        store.stop(jobs[0].id, "interrupted")
        assert store.claim() == another.id
    with Store(tmp_path).service_lease():
        pass


def test_startup_rejects_unbounded_data_filesystem(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr("apps.api.main.disk_usage", lambda _: SimpleNamespace(total=2**34))
    config = ServerSettings(data_dir=tmp_path, storage_cap_bytes=12 * 1024**3)
    with pytest.raises(RuntimeError, match="filesystem cap"), TestClient(create_app(config)):
        pytest.fail("The service must reject the oversized filesystem")
    assert not (tmp_path / "repomentor.sqlite3").exists()


def test_job_session_origin_and_request_limits(tmp_path: Path) -> None:
    config = ServerSettings(data_dir=tmp_path, queue_limit=1)
    orphan = tmp_path / "sources" / ("f" * 32)
    orphan.mkdir(parents=True)
    (orphan / "unfinished").touch()
    with TestClient(create_app(config, start_workers=False)) as client:
        assert not orphan.exists()
        assert len(list(tmp_path.glob("unclaimed-*/*/unfinished"))) == 1
        assert client.get("/api/ready").json() == {"status": "ready"}
        assert client.post("/api/jobs", json={"url": "http://127.0.0.1/private"}).status_code == 422
        invalid = client.post(
            "/api/jobs", json={"url": "https://person:private-token@github.com/one/two"}
        )
        assert invalid.status_code == 422 and "private-token" not in invalid.text
        assert (
            client.post(
                "/api/jobs", json={"url": URL, "revision": "--upload-pack=unsafe"}
            ).status_code
            == 422
        )
        assert (
            Submission(url=URL, revision="refs/heads/feature/new-api").revision
            == "refs/heads/feature/new-api"
        )
        selected = Submission(url=URL + "/tree/feature/new-api")
        assert selected.url == URL and selected.revision == "feature/new-api"
        assert Submission(url=URL + "/commit/" + "A" * 40).revision == "a" * 40
        assert (
            client.post(
                "/api/jobs", json={"url": URL + "/tree/main", "revision": "other"}
            ).status_code
            == 422
        )
        assert (
            client.post(
                "/api/jobs", json={"url": URL}, headers={"Origin": "https://evil.invalid"}
            ).status_code
            == 403
        )
        assert client.post("/api/jobs", content=b"x" * 512_001).status_code == 413
        first = client.post("/api/jobs", json={"url": URL})
        assert first.status_code == 202
        assert "httponly" in first.headers["set-cookie"].lower()
        job = first.json()
        assert job["status"] == "queued"
        assert client.post("/api/jobs", json={"url": URL}).json()["id"] == job["id"]
        assert client.get(f"/api/snapshots/{job['id']}").status_code == 409
        assert client.post("/api/jobs", json={"url": URL + "-second"}).status_code == 429
        assert client.post(f"/api/jobs/{job['id']}/cancel").json()["status"] == "cancelled"
        assert client.get("/api/jobs").json()[0]["id"] == job["id"]
        client.cookies.clear()
        assert client.get(f"/api/jobs/{job['id']}").status_code == 404
        assert client.get(f"/api/snapshots/{job['id']}/export").status_code == 404


def test_schema_and_restart_recovery(tmp_path: Path) -> None:
    store = Store(tmp_path)
    store.setup()
    with store.connect() as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] >= 1
    first = store.submit("one", Submission(url=URL), 4)
    second = store.submit("two", Submission(url=URL), 4)
    assert store.claim() == first.id
    store.setup()
    assert store.view(store.worker_job(first.id)).status == "failed"
    assert store.view(store.worker_job(second.id)).status == "queued"
    assert store.claim() == second.id
    store.cancel(second.id, "two")
    assert store.view(store.worker_job(second.id)).status == "running"
    store.progress(second.id, "mapping", 35)
    assert store.view(store.worker_job(second.id)).stage == "cancelling"
    assert not store.complete(second.id, "unused", None, 4)
    store.setup()
    cancelled = store.view(store.worker_job(second.id))
    assert (cancelled.status, cancelled.stage, cancelled.error) == ("cancelled", "cancelled", None)


@pytest.mark.skipif(GIT is None, reason="Git unavailable")
def test_snapshots_graph_source_intelligence_and_cache(tmp_path: Path, monkeypatch) -> None:
    fixture = tmp_path / "fixture"
    fixture.mkdir()
    git(fixture, "init", "--template=")
    git(fixture, "remote", "add", "origin", URL)
    (fixture / "leaf.py").write_text("def leaf():\n    return 23\n", encoding="utf-8")
    (fixture / "main.py").write_text(
        "from leaf import leaf\ndef run():\n    return leaf()\n", encoding="utf-8"
    )
    (fixture / "leaf.ts").write_text("export function answer() { return 42; }\n", encoding="utf-8")
    (fixture / "screen.tsx").write_text(
        'import { answer } from "./leaf";\nexport function Screen() {return <p>{answer()}</p>;}\n',
        encoding="utf-8",
    )
    (fixture / ".env").write_text("API_KEY=forbidden", encoding="utf-8")
    (fixture / "tank.cpp").write_text('#include "tank.h"\n', encoding="utf-8")
    (fixture / "tank.h").write_text("int size();\n", encoding="utf-8")
    (fixture / "demo.ipynb").write_text(
        '{"cells":[{"source":["# example","\\nreturn 4"]}]}', encoding="utf-8"
    )
    git(fixture, "add", ".")
    git(
        fixture,
        "-c",
        "user.name=Test",
        "-c",
        "user.email=test@example.invalid",
        "-c",
        "commit.gpgsign=false",
        "commit",
        "-qm",
        "fixture",
    )

    def clone(url, destination, settings, **kwargs):
        assert url == URL
        repo = destination / "repo"
        shutil.copytree(fixture / ".git", repo)
        subprocess.run([GIT, "--git-dir", str(repo), "config", "core.bare", "true"], check=True)
        return repo

    monkeypatch.setattr("apps.api.worker.clone_public", clone)
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    config = ServerSettings(data_dir=tmp_path / "state", allow_semantic=True)
    store = Store(config.data_dir)
    with TestClient(create_app(config, start_workers=False)) as client:
        job = client.post("/api/jobs", json={"url": URL}).json()
        assert store.claim() == job["id"]
        run_job(config, job["id"])
        ready = client.get(f"/api/jobs/{job['id']}").json()
        assert ready["status"] == "completed" and ready["progress"] == 100
        base = f"/api/snapshots/{job['id']}"
        metadata = client.get(base).json()
        assert metadata["name"] == "api-test" and metadata["module_edges"] == 3
        assert metadata["analysis_current"] is True
        assert metadata["coverage"]["by_language"]["TypeScript"]["parsed"] == 2
        assert metadata["evolution"]["commits_compared"] == 1
        guide = client.get(base + "/guide").json()
        assert "main.py" in guide["files"] and ".env" not in guide["files"]
        assert guide["entries"][0]["path"] == "main.py"
        assert guide["reading_order"]
        assert client.get(base + "/graph").json()["edges"][0]["target"] == "leaf.py::<module>"
        ts_graph = client.get(
            base + "/graph",
            params={
                "language": "TypeScript",
                "relationship": "import",
                "focus": "leaf.ts::<module>",
            },
        ).json()
        assert ts_graph["nodes"][0]["incoming"] == 1
        assert ts_graph["incident"][0]["source"] == "screen.tsx::<module>"
        tail = client.get(
            base + "/graph",
            params={"focus": "leaf.ts::<module>", "edge_offset": 1, "incident_offset": 1},
        ).json()
        assert tail["incident_total"] == tail["total_edges"] == 1
        assert tail["incident"] == tail["edges"] == []
        assert (
            client.get(
                base + "/graph",
                params={
                    "language": "Python",
                    "focus": "leaf.ts::<module>",
                },
            ).json()["nodes"]
            == []
        )
        assert client.get(base + "/graph", params={"offset": 1, "limit": 1}).json()["total"] == 6
        for language in ("C++", "C/C++"):
            filters = {"language": language, "relationship": "include", "related_languages": True}
            bridge = client.get(base + "/graph", params=filters).json()
            assert {node["language"] for node in bridge["nodes"]} == {"C++", "C/C++"}
            assert bridge["edges"][0]["source"] == "tank.cpp::<module>"
            assert bridge["edges"][0]["target"] == "tank.h::<module>"
            assert bridge["matching_edges"] == 1
            search = client.get(base + "/graph", params={**filters, "q": "tank.h"}).json()
            assert search["edges"] == [] and search["matching_edges"] == 1
            focus = client.get(
                base + "/graph", params={**filters, "focus": "tank.h::<module>"}
            ).json()
            assert focus["nodes"][0]["incoming"] == 1
            assert focus["incident"] == bridge["edges"]
        assert client.get(base + "/targets", params={"q": "leaf"}).json()
        decoded = client.get(
            base + "/source", params={"path": "leaf.py", "start": 2, "end": 2}
        ).json()
        assert decoded["lines"] == ["    return 23"]
        cell = client.get(
            base + "/source", params={"path": "demo.ipynb", "cell": 1, "end": 2}
        ).json()
        assert cell["lines"] == ["# example", "return 4"]
        for path in ("../fixture/leaf.py", ".env", "/etc/passwd", "C:/Windows/win.ini"):
            assert client.get(base + "/source", params={"path": path}).status_code == 404
        result = client.post(base + "/impact", json={"target": "leaf.leaf"}).json()
        assert result["affected"][0]["entity"]["name"] == "main.run"
        result = client.post(base + "/impact", json={"target": "leaf.ts"}).json()
        assert any(item["entity"]["path"] == "screen.tsx" for item in result["affected"])
        result = client.post(
            base + "/investigate", json={"symptom": '  File "leaf.py", line 2, in leaf'}
        ).json()
        assert result["findings"][0]["entity"]["name"] == "leaf.leaf"
        response = client.post(
            base + "/explain", json={"question": "return leaf", "hosted_consent": True}
        ).json()
        assert response["retrieval"]["hits"]
        assert response["explanation"]["status"] == "provider_unavailable"
        monkeypatch.setattr(SemanticWorker, "search", lambda *_args: None)
        fallback = client.post(
            base + "/explain", json={"question": "return leaf", "semantic": True}
        ).json()
        assert fallback["retrieval"]["mode"] == "lexical"
        assert "service budget" in fallback["retrieval"]["limitations"][-1]
        assert fallback["explanation"]["evidence"]
        exported = client.get(base + "/export")
        assert "attachment" in exported.headers["content-disposition"]
        assert exported.json()["analysis"]["schema_version"] == "1.0"
        assert "<table>" in client.get(base + "/export?format=html").text
        repeated = client.post("/api/jobs", json={"url": URL}).json()
        assert store.claim() == repeated["id"]
        run_job(config, repeated["id"])
        assert client.get(f"/api/jobs/{repeated['id']}").json()["cached"]
        assert len(list((store.root / "sources").iterdir())) == 1
        source = store.snapshot(store.worker_job(job["id"])["snapshot_key"])
        assert source is not None
        legacy = exported.json()["analysis"]
        legacy.pop("coverage")
        legacy.pop("analyzer_version")
        legacy_key = fingerprint(
            "web-snapshot-v3",
            sys.version_info[:2],
            0,
            metadata["snapshot"]["repository_id"],
            metadata["snapshot"]["revision"],
            config.analysis.model_dump(mode="json"),
            "lexical-index-v2",
            config.allow_semantic,
        )
        old = client.post("/api/jobs", json={"url": URL}).json()
        assert store.claim() == old["id"]
        assert store.complete(
            old["id"],
            legacy_key,
            (source["source_id"], json.dumps(legacy), source["architecture"], source["evolution"]),
            config.snapshot_limit,
        )
        saved = client.get(f"/api/snapshots/{old['id']}").json()
        assert saved["coverage"] is None and saved["analysis_current"] is False
        fresh = client.post("/api/jobs", json={"url": URL}).json()
        assert store.claim() == fresh["id"]
        run_job(config, fresh["id"])
        assert store.worker_job(fresh["id"])["snapshot_key"] != legacy_key
        assert (
            client.get(f"/api/snapshots/{fresh['id']}").json()["coverage"] == metadata["coverage"]
        )
        client.cookies.clear()
        assert client.get(base + "/source", params={"path": "leaf.py"}).status_code == 404


def test_semantic_deadline_terminates_worker(tmp_path: Path, monkeypatch) -> None:
    class Stalled:
        stdin = None
        stdout = None

        def poll(self):
            return None

    process = Stalled()
    terminated = []
    monkeypatch.setattr(SemanticWorker, "start", lambda _self: process)
    monkeypatch.setattr("apps.api.semantic.exchange", lambda *_args: None)
    monkeypatch.setattr("apps.api.semantic.terminate_tree", terminated.append)
    config = ServerSettings(data_dir=tmp_path, allow_semantic=True, semantic_timeout=5)
    worker = SemanticWorker(config)
    worker.process = process
    warming = Queue()
    worker.warming = warming
    assert worker.search("snapshot", Question(question="how?")) is None
    assert terminated == []
    warming.put(b"ready\n")
    assert worker.search("snapshot", Question(question="how?")) is None
    assert terminated == [process]


def test_retention_respects_pins_and_shared_sources(tmp_path: Path) -> None:
    store = Store(tmp_path)
    store.setup()

    def start():
        job = store.submit("owner", Submission(url=URL), 2)
        assert store.claim() == job.id
        return job.id

    first = start()
    work = tmp_path / "sources" / first
    (work / "repo").mkdir(parents=True)
    discard_unpublished(store, first)
    assert work.is_dir()
    data = (first, "{}", "{}", "{}")
    assert store.complete(first, "one", data, 2)
    second = start()
    assert store.complete(second, "two", data, 2)
    third = start()
    retired = []
    with store.pin("owner", first):
        with store.pin("owner", second), pytest.raises(CapacityError):
            store.complete(third, "three", data, 2, retired)
        assert not retired and store.source_id("two") == first
        assert store.complete(third, "three", data, 2, retired)
    assert retired == [first]
    assert store.worker_job(second)["stage"] == "expired"
    assert store.source_id("one") == first
    discard_unpublished(store, first)
    assert work.is_dir()
    fourth = start()
    assert store.complete(fourth, "four", (fourth, "{}", "{}", "{}"), 1)
    discard_unpublished(store, first)
    assert not work.exists()
    assert store.worker_job(first)["snapshot_key"] is None


def test_expired_job_reports_gone(tmp_path: Path) -> None:
    config = ServerSettings(data_dir=tmp_path, snapshot_limit=1)
    store = Store(tmp_path)
    with TestClient(create_app(config, start_workers=False)) as client:
        for key in ("one", "two"):
            job_id = client.post("/api/jobs", json={"url": URL}).json()["id"]
            assert store.claim() == job_id
            assert store.complete(job_id, key, (job_id, "{}", "{}", "{}"), 1)
            if key == "one":
                old = job_id
        assert client.get(f"/api/snapshots/{old}").status_code == 410
        client.cookies.clear()
        assert client.get(f"/api/snapshots/{old}").status_code == 404


def test_source_repair_keeps_a_pinned_generation(tmp_path: Path) -> None:
    store = Store(tmp_path)
    store.setup()
    original = store.submit("owner", Submission(url=URL), 4)
    assert store.claim() == original.id
    assert store.complete(original.id, "snapshot", (original.id, "{}", "{}", "{}"), 4)
    repair = store.submit("owner", Submission(url=URL), 4)
    assert store.claim() == repair.id

    with store.pin("owner", original.id):
        with pytest.raises(CapacityError, match="repair is busy"):
            store.complete(repair.id, "snapshot", (repair.id, "{}", "{}", "{}"), 4)
        assert store.source_id("snapshot") == original.id

    assert store.complete(repair.id, "snapshot", (repair.id, "{}", "{}", "{}"), 4)
    assert store.source_id("snapshot") == repair.id


def test_supervisor_retries_then_stops_at_deadline(tmp_path: Path, monkeypatch) -> None:
    config = ServerSettings(data_dir=tmp_path, job_timeout=20)
    store = Store(tmp_path)
    store.setup()
    supervisor = Supervisor(config, store)
    job = store.submit("owner", Submission(url=URL), 1)
    assert store.claim() == job.id
    work = tmp_path / "sources" / job.id
    work.mkdir()
    terminated = []
    process = SimpleNamespace(poll=lambda: None)
    monkeypatch.setattr("apps.api.jobs.terminate_tree", terminated.append)
    monkeypatch.setattr("apps.api.jobs.monotonic", lambda: 6)
    monkeypatch.setattr(supervisor, "_spawn", lambda *_: process)
    retry = supervisor._poll(job.id, ActiveJob(process, 0, 0))
    assert retry.attempt == 1 and not work.exists()
    assert store.worker_job(job.id)["stage"] == "retrying"
    monkeypatch.setattr("apps.api.jobs.monotonic", lambda: 21)
    assert supervisor._poll(job.id, retry) is None
    assert terminated == [process, process]
    assert store.worker_job(job.id)["status"] == "failed"
    assert "time limit" in store.worker_job(job.id)["error"]
    assert store.submit("owner", Submission(url=URL), 1).status == "queued"


def test_shutdown_preserves_workspace_of_unconfirmed_exit(tmp_path, monkeypatch):
    store = Store(tmp_path)
    store.setup()
    supervisor = Supervisor(ServerSettings(data_dir=tmp_path), store)
    job = store.submit("owner", Submission(url=URL), 1)
    assert store.claim() == job.id
    work = tmp_path / "sources" / job.id
    work.mkdir()

    def unavailable(*args):
        raise OSError()

    monkeypatch.setattr("apps.api.jobs.terminate_tree", unavailable)
    supervisor._shutdown_worker(job.id, SimpleNamespace(kill=unavailable, poll=lambda: None))
    assert work.is_dir()
    assert store.worker_job(job.id)["status"] == "failed"
