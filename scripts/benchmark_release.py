"""Benchmark one pinned public snapshot via the real API and worker."""

import argparse
import json
import platform
import statistics
import time
from pathlib import Path

from fastapi.testclient import TestClient

from apps.api.config import ServerSettings
from apps.api.main import create_app
from repomentor.intelligence.retrieval.embedding import BGE

REPOS = {
    "tank": (
        "damirdenis-tudor/2d-tank-simulator",
        "a37212b16bb8adce3738db9485a6e40668f1b31c",
        "GitSource/BuilderPattern/Builder/Builder.h",
    ),
    "housing": (
        "lohitsasanapuri/regression_ml_end_to_end",
        "3b0ef64f45fd8b823262726fd7bea94609b1c38c",
        "src/feature_pipeline/process.py",
    ),
    "excalidraw": (
        "excalidraw/excalidraw",
        "2c3dcc06ec807e81ab9437eceb1a8f7a3c590743",
        "examples/with-nextjs/src/excalidrawWrapper.tsx",
    ),
    "cal": (
        "calcom/cal.com",
        "ae027bb70e694e2d2c44569f398d6cbcee0389b1",
        "apps/api/v2/src/app.module.ts",
    ),
}


def peak_mib() -> float:
    if platform.system() != "Windows":
        import resource

        scale = 1024 if platform.system() == "Linux" else 1024**2
        return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / scale

    import ctypes
    from ctypes import wintypes

    class Counters(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("faults", wintypes.DWORD)] + [
            (field, ctypes.c_size_t)
            for field in (
                "peak_working_set",
                "working_set",
                "peak_paged",
                "paged",
                "peak_nonpaged",
                "nonpaged",
                "pagefile",
                "peak_pagefile",
            )
        ]

    counters = Counters()
    counters.size = ctypes.sizeof(counters)
    kernel = ctypes.windll.kernel32
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    psapi = ctypes.windll.psapi
    psapi.GetProcessMemoryInfo.argtypes = (
        wintypes.HANDLE,
        ctypes.POINTER(Counters),
        wintypes.DWORD,
    )
    if not psapi.GetProcessMemoryInfo(
        kernel.GetCurrentProcess(), ctypes.byref(counters), counters.size
    ):
        raise OSError("GetProcessMemoryInfo failed")
    return counters.peak_working_set / 1024**2


def submit(client: TestClient, url: str, revision: str) -> tuple[dict, float]:
    start = time.perf_counter()
    response = client.post("/api/jobs", json={"url": url, "revision": revision})
    response.raise_for_status()
    job = response.json()
    while job["status"] in {"queued", "running"} and time.perf_counter() - start < 200:
        time.sleep(0.4)
        job = client.get("/api/jobs/" + job["id"]).json()
    if job["status"] != "completed":
        raise RuntimeError(f"Benchmark job did not complete ({job['status']}): {job['error']}")
    return job, round(time.perf_counter() - start, 3)


def measure(request, count: int) -> dict:
    times = []
    for _ in range(count):
        start = time.perf_counter()
        response = request()
        response.raise_for_status()
        times.append((time.perf_counter() - start) * 1000)
    return {
        "n": count,
        "median_ms": round(statistics.median(times), 2),
        "min_ms": round(min(times), 2),
        "max_ms": round(max(times), 2),
        "bytes": len(response.content),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workload", choices=[*REPOS, "cpu", "cuda"])
    parser.add_argument("--state", type=Path)
    args = parser.parse_args()
    if args.workload in {"cpu", "cuda"}:
        model = BGE(device=args.workload)
        start = time.perf_counter()
        model.encode(("Find a dependency in the repository.",), query=True)
        cold = time.perf_counter() - start
        times = []
        for _ in range(5):
            start = time.perf_counter()
            model.encode(("Find a dependency in the repository.",), query=True)
            times.append((time.perf_counter() - start) * 1000)
        print(
            json.dumps(
                {
                    "requested_device": args.workload,
                    "actual_device": model.actual_device,
                    "cold_s": round(cold, 3),
                    "warm_n": len(times),
                    "warm_median_ms": round(statistics.median(times), 2),
                    "peak_mib": round(peak_mib(), 2),
                }
            )
        )
        return
    if args.state is None or args.state.exists():
        parser.error("--state must name a new, isolated directory")
    name, sha, target = REPOS[args.workload]
    url = f"https://github.com/{name}"
    config = ServerSettings(data_dir=args.state.resolve())
    with TestClient(create_app(config)) as client:
        first, uncached = submit(client, url, sha)
        second, cached = submit(client, url, sha)
        assert not first["cached"] and second["cached"], (first["cached"], second["cached"])
        base = "/api/snapshots/" + second["id"]
        cold = time.perf_counter()
        response = client.get(base, params={"summary": True})
        response.raise_for_status()
        first_read = time.perf_counter() - cold
        metadata = response.json()
        assert metadata["snapshot"]["revision"] == sha
        print(
            json.dumps(
                {
                    "repo": name,
                    "revision": sha,
                    "python": platform.python_version(),
                    "analysis_settings": config.analysis.model_dump(),
                    "uncached_job_s": uncached,
                    "cached_job_s": cached,
                    "first_overview_s": round(first_read, 3),
                    "files": metadata["structure"]["files"],
                    "module_edges": metadata["module_edges"],
                    "limitations": metadata["limitations"],
                    "overview": measure(lambda: client.get(base, params={"summary": True}), 7),
                    "graph": measure(
                        lambda: client.get(base + "/graph", params={"limit": 80, "offset": 80}), 7
                    ),
                    "impact": measure(
                        lambda: client.post(base + "/impact", json={"target": target}), 5
                    ),
                    "export": measure(lambda: client.get(base + "/export"), 2),
                    "api_peak_mib": round(peak_mib(), 2),
                }
            ),
            flush=True,
        )


if __name__ == "__main__":
    main()
