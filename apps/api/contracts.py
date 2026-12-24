"""Typed request and response contracts for the web workbench."""

from typing import Literal
from urllib.parse import unquote, urlsplit

from pydantic import Field, field_validator, model_validator

from repomentor.core.models import CodeMetrics, Coverage, Location, Record, Structure
from repomentor.intelligence.architecture import ArchitectureResult
from repomentor.intelligence.evidence import Entity, Snapshot
from repomentor.intelligence.git_evolution import EvolutionResult
from repomentor.repositories.git import COMMIT_SHA, github_identity, valid_public_revision


class Submission(Record):
    url: str = Field(min_length=1, max_length=300)
    revision: str | None = Field(default=None, max_length=200)

    @model_validator(mode="before")
    @classmethod
    def github_revision_link(cls, value: object) -> object:
        if not isinstance(value, dict) or not isinstance(value.get("url"), str):
            return value
        url = value["url"].strip()
        try:
            parsed = urlsplit(url)
        except ValueError:
            return value
        if parsed.scheme != "https" or parsed.netloc.casefold() != "github.com":
            return value
        parts = parsed.path.strip("/").split("/", 3)
        if len(parts) == 2:
            return {**value, "url": f"https://github.com/{'/'.join(parts)}"}
        if len(parts) != 4 or parts[2] not in {"tree", "commit"}:
            return value
        revision = unquote(parts[3])
        if parts[2] == "commit" and not COMMIT_SHA.fullmatch(revision):
            raise ValueError("A GitHub commit link must contain a full commit SHA.")
        selected = value.get("revision")
        if selected is not None and selected != revision:
            raise ValueError(
                "Use the revision in the GitHub link or enter a revision with the repository URL."
            )
        return {**value, "url": f"https://github.com/{parts[0]}/{parts[1]}", "revision": revision}

    @field_validator("revision")
    @classmethod
    def public_revision(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if not valid_public_revision(value):
            raise ValueError("Enter a branch, tag, or full Git commit SHA.")
        return value.lower() if COMMIT_SHA.fullmatch(value) else value

    @field_validator("url")
    @classmethod
    def public_https(cls, value: str) -> str:
        identity = github_identity(value.strip())
        if identity is None:
            raise ValueError("Enter a public HTTPS GitHub repository URL.")
        return f"https://{identity}"


JobState = Literal["queued", "running", "completed", "failed", "cancelled"]


class Job(Record):
    id: str
    url: str
    revision: str | None
    status: JobState
    stage: str
    progress: int
    created_at: str
    updated_at: str
    error: str | None
    cancel_requested: bool
    cached: bool


class Metadata(Record):
    limitations: tuple[str, ...] = ()
    owner: str
    name: str
    url: str
    snapshot: Snapshot
    structure: Structure
    schema_version: str = "1.0"
    metrics: CodeMetrics
    analyzer_version: str | None = None
    analysis_current: bool = False
    coverage: Coverage | None = None
    imports: int
    module_edges: int
    call_edges: int
    cycles: int
    architecture: ArchitectureResult
    evolution: EvolutionResult
    hosted_enabled: bool
    semantic_enabled: bool


class Target(Record):
    entity: Entity
    line: int | None = None


class ImpactRequest(Record):
    target: str | None = Field(default=None, max_length=8192)
    line: int | None = Field(default=None, ge=1, le=1_000_000)
    patch: str | None = Field(default=None, max_length=128_000)
    hops: int = Field(default=3, ge=0, le=8)

    @model_validator(mode="after")
    def has_target(self) -> "ImpactRequest":
        if not (self.target or "").strip() and not (self.patch or "").strip():
            raise ValueError("Choose a source target or paste a unified diff.")
        return self


class InvestigationRequest(Record):
    symptom: str = Field(default="", max_length=64_000)
    suspected: tuple[str, ...] = Field(default=(), max_length=12)
    hops: int = Field(default=2, ge=0, le=8)

    @model_validator(mode="after")
    def has_clue(self) -> "InvestigationRequest":
        if not self.symptom.strip() and not self.suspected:
            raise ValueError("Enter an error, traceback, or suspect.")
        if any(not item.strip() or len(item) > 8192 for item in self.suspected):
            raise ValueError("Provide nonempty targets of at most 8192 characters.")
        return self


class Question(Record):
    question: str = Field(min_length=1, max_length=2000)
    semantic: bool = False
    hosted_consent: bool = False
    top_k: int = Field(default=8, ge=1, le=12)

    @field_validator("question")
    @classmethod
    def nonblank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Enter a question about the repository.")
        return value.strip()


class GraphNode(Record):
    entity: Entity
    location: Location
    language: str
    incoming: int
    outgoing: int
    risk: float
    cycle: bool
    bottleneck: float


class SourceExcerpt(Record):
    path: str
    start: int
    end: int
    total: int
    cell: int | None
    lines: tuple[str, ...]
