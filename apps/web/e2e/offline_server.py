"""Playwright-only app. Run the real analyzer synchronously on a synthetic Git repo."""

import subprocess
from pathlib import Path
from unittest.mock import patch

from fastapi import Request

from apps.api.config import ServerSettings
from apps.api.main import create_app
from apps.api.store import Store
from apps.api.worker import run_job

settings = ServerSettings.from_environment()
app = create_app(settings, start_workers=False)


def clone(url: str, destination: Path, *_args, **_kwargs) -> Path:
    assert url == "https://github.com/fixture/demo"
    root = destination / "fixture"
    root.mkdir()

    def git(*args: str) -> None:
        subprocess.run(["git", "-c", "core.hooksPath=", *args], cwd=root, check=True)

    git("init", "--template=")
    git("remote", "add", "origin", url)
    (root / "lib").mkdir()
    (root / "lib" / "pricing.py").write_text("def discount(price):\n    return price / 2\n")
    (root / "main.py").write_text("from lib.pricing import discount\nprint(discount(20))\n")
    git("add", "main.py", "lib/pricing.py")
    git(
        "-c",
        "user.name=Test",
        "-c",
        "user.email=test@example.invalid",
        "commit",
        "--no-gpg-sign",
        "-qm",
        "test fixture",
    )
    repo = destination / "repo"
    git("clone", "--bare", "--local", ".", str(repo))
    return repo


@app.middleware("http")
async def analyze_fixture(request: Request, call_next):
    response = await call_next(request)
    if request.method == "POST" and request.url.path == "/api/jobs" and response.status_code == 202:
        job = Store(settings.data_dir).claim()
        if job:
            with patch("apps.api.worker.clone_public", clone):
                run_job(settings, job)
    return response
