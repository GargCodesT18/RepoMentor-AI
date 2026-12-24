"""Deployment settings and operating limits."""

import os
from pathlib import Path

from pydantic import Field

from repomentor.core.config import Settings
from repomentor.core.models import Record


class ServerSettings(Record):
    data_dir: Path = Path(".repomentor")
    dist_dir: Path = Path("apps/web/dist")
    workers: int = Field(default=1, ge=1, le=4)
    queue_limit: int = Field(default=12, ge=1, le=100)
    job_timeout: int = Field(default=180, ge=10, le=600)
    snapshot_limit: int = Field(default=40, ge=1, le=1000)
    max_git_disk_bytes: int = Field(default=128_000_000, ge=1_000_000, le=2_000_000_000)
    storage_cap_bytes: int = Field(default=0, ge=0, le=10**13)
    allowed_origins: str = "http://127.0.0.1:5173,http://localhost:5173"
    secure_cookie: bool = False
    allowed_hosts: str = ""
    requests_per_minute: int = Field(default=160, ge=1, le=100_000)
    submissions_per_minute: int = Field(default=8, ge=1, le=10_000)
    global_requests_per_minute: int = Field(default=1200, ge=1, le=100_000)
    request_body_bytes: int = Field(default=512_000, ge=1024, le=2_000_000)
    log_events: bool = False
    allow_hosted: bool = False
    allow_semantic: bool = False
    semantic_timeout: int = Field(default=75, ge=5, le=120)

    @property
    def analysis(self) -> Settings:
        return Settings(
            partial=True,
            max_file_bytes=384_000,
            max_total_bytes=12_000_000,
            max_entries=5000,
            git_timeout=15,
            clone_timeout=60,
            clone_depth=35,
            history_limit=30,
        )

    @classmethod
    def from_environment(cls) -> "ServerSettings":
        values = {
            name: os.environ[f"REPOMENTOR_WEB_{name.upper()}"]
            for name in cls.model_fields
            if f"REPOMENTOR_WEB_{name.upper()}" in os.environ
        }
        return cls.model_validate(values)
