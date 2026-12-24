"""Issue and validate snapshot-bound references and graph records."""

import hashlib
import json
from typing import Literal

from pydantic import Field

from repomentor.core.errors import AnalysisError
from repomentor.core.models import AnalysisReport, Record, ReferenceKind
from repomentor.repositories.inventory import safe_path


def fingerprint(*values: object) -> str:
    return hashlib.sha256(
        json.dumps(values, sort_keys=True, ensure_ascii=True).encode()
    ).hexdigest()


class Snapshot(Record):
    repository_id: str
    snapshot_id: str
    revision: str | None

    @classmethod
    def from_report(cls, report: AnalysisReport) -> "Snapshot":
        manifest = report.manifest
        return cls(
            repository_id=manifest.repository_id,
            snapshot_id=manifest.snapshot_id,
            revision=manifest.revision,
        )


class IntelligenceResult(Record):
    schema_version: Literal["2.0"] = "2.0"
    snapshot: Snapshot
    limitations: tuple[str, ...] = ()


EvidenceKind = ReferenceKind | Literal["source", "metric", "history", "traceback"]


class EvidenceReference(Record):
    readable: bool = True
    id: str
    snapshot: Snapshot
    path: str
    start_line: int | None = Field(default=None, ge=1)
    end_line: int | None = Field(default=None, ge=1)
    cell: int | None = Field(default=None, ge=1)
    kind: EvidenceKind
    detail: str


class Entity(Record):
    id: str
    name: str
    path: str
    kind: str


StepKind = Literal["dependency", "call", "file_scope"]


class Step(Record):
    source: str
    target: str
    relation: StepKind
    evidence: tuple[EvidenceReference, ...]
    conditional: bool = False


class GraphPath(Record):
    root: str
    steps: tuple[Step, ...] = ()


class Walk(Record):
    paths: dict[str, GraphPath]
    truncated: bool


class EvidenceCatalog:
    """Issue evidence against a manifest and track exact notebook cell anchors."""

    def __init__(
        self,
        report: AnalysisReport,
        cells: dict[tuple[str, int], int] | None = None,
    ) -> None:
        self.snapshot = Snapshot.from_report(report)
        self._snapshot_fields = self.snapshot.model_dump(mode="json")
        self.files = {file.path: file for file in report.manifest.files}
        # Many edges share a source file. Validate its path once per snapshot.
        self._safe_paths = frozenset(path for path in self.files if safe_path(path))
        self.cells = cells or {}

    def reference(
        self,
        path: str,
        kind: EvidenceKind,
        detail: str,
        start: int | None = None,
        end: int | None = None,
        *,
        cell: int | None = None,
    ) -> EvidenceReference:
        file = self.files.get(path)
        evidence = EvidenceReference(
            readable=bool(file and file.status == "included"),
            id=fingerprint(self._snapshot_fields, path, kind, detail, start, end, cell),
            snapshot=self.snapshot,
            path=path,
            kind=kind,
            detail=detail,
            start_line=start,
            end_line=end,
            cell=cell,
        )
        if not self._valid_location(evidence):
            raise AnalysisError("Evidence location does not exist in the selected snapshot.")
        return evidence

    def accepts(self, evidence: EvidenceReference) -> bool:
        if evidence.snapshot != self.snapshot or not self._valid_location(evidence):
            return False
        return evidence.id == fingerprint(
            self._snapshot_fields,
            evidence.path,
            evidence.kind,
            evidence.detail,
            evidence.start_line,
            evidence.end_line,
            evidence.cell,
        )

    def _valid_location(self, evidence: EvidenceReference) -> bool:
        file = self.files.get(evidence.path)
        if file is None or evidence.path not in self._safe_paths:
            return False
        if evidence.readable != (file.status == "included"):
            return False
        start, end = evidence.start_line, evidence.end_line
        if start is None or end is None:
            return start is end and evidence.cell is None
        if file.status != "included":
            return False
        limit = self.cells.get((file.path, evidence.cell)) if evidence.cell else file.lines
        return limit is not None and 1 <= start <= end <= limit
