"""Limits shared by acquisition, inventory, and analysis."""

import os

from pydantic import BaseModel, ConfigDict, Field


class Settings(BaseModel):
    model_config = ConfigDict(frozen=True)

    max_file_bytes: int = Field(default=512_000, gt=0, le=16_000_000)
    max_total_bytes: int = Field(default=50_000_000, gt=0, le=1_000_000_000)
    max_entries: int = Field(default=30_000, gt=0, le=250_000)
    git_timeout: int = Field(default=30, gt=0, le=300)
    clone_timeout: int = Field(default=90, gt=0, le=600)
    clone_depth: int = Field(default=50, gt=0, le=10_000)
    history_limit: int = Field(default=100, ge=0, le=10_000)
    source_roots: tuple[str, ...] = ("src", ".")
    partial: bool = False

    @classmethod
    def from_environment(cls) -> "Settings":
        values = {
            name: os.environ[f"REPOMENTOR_{name.upper()}"]
            for name in cls.model_fields
            if name != "source_roots" and f"REPOMENTOR_{name.upper()}" in os.environ
        }
        return cls.model_validate(values)
