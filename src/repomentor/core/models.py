"""Versioned, JSON-serializable repository and analysis contracts."""

from typing import Literal

from pydantic import BaseModel, ConfigDict

ANALYZER_VERSION = "multilingual-2"
DEPENDENCY_KINDS = frozenset({"import", "from_import", "export", "include"})
ReferenceKind = Literal["import", "from_import", "export", "include", "call", "inheritance"]


class Record(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Location(Record):
    path: str
    line: int
    column: int
    end_line: int
    end_column: int


class FileRecord(Record):
    path: str
    size_bytes: int
    language: str
    role: str
    status: Literal[
        "included", "binary", "unsupported", "oversize", "unreadable", "filtered", "budget"
    ]
    sha256: str | None = None
    lines: int | None = None


class Manifest(Record):
    repository_id: str
    snapshot_id: str
    mode: Literal["worktree", "commit", "archive"]
    revision: str | None
    files: tuple[FileRecord, ...]
    limitations: tuple[str, ...] = ()


class Parameter(Record):
    name: str
    kind: Literal["positional_only", "positional", "vararg", "keyword_only", "kwarg"]
    has_default: bool = False
    has_annotation: bool = False


class Symbol(Record):
    id: str
    qualified_name: str
    kind: Literal[
        "module",
        "class",
        "function",
        "method",
        "lambda",
        "comprehension",
        "namespace",
        "constructor",
        "declaration",
    ]
    parent_id: str | None
    location: Location
    is_async: bool = False
    parameters: tuple[Parameter, ...] = ()
    decorators: tuple[str, ...] = ()
    bases: tuple[str, ...] = ()
    decision_points: int = 0


class Reference(Record):
    kind: ReferenceKind
    owner_id: str
    location: Location
    expression: str
    name: str | None = None
    alias: str | None = None
    level: int = 0
    conditional: bool = False


class Resolution(Record):
    status: Literal["resolved", "unresolved", "ambiguous"]
    targets: tuple[str, ...] = ()
    reason: str


class Relationship(Resolution):
    reference: Reference
    imported_member: Resolution | None = None


class ParseIssue(Record):
    path: str
    line: int | None
    reason: str


class Structure(Record):
    files: int
    directories: int
    total_bytes: int
    counted_text_lines: int
    languages: dict[str, int]
    roles: dict[str, int]
    file_status: dict[str, int]
    max_depth: int


class CodeMetrics(Record):
    parsed_modules: int
    parse_issues: int
    symbols_by_kind: dict[str, int]
    relationships_by_status: dict[str, int]
    decision_points: int


class LanguageCoverage(Record):
    supported: int = 0
    parsed: int = 0
    partial: int = 0
    failed: int = 0
    excluded: int = 0


class Coverage(Record):
    by_language: dict[str, LanguageCoverage]
    excluded_files: int
    unresolved_dependencies: int
    ambiguous_dependencies: int


class Edge(Record):
    source: str
    target: str
    evidence: tuple[Reference, ...]


class Centrality(Record):
    node: str
    in_degree: int
    out_degree: int
    degree_centrality: float


class GraphReport(Record):
    nodes: tuple[str, ...]
    edges: tuple[Edge, ...]
    strongly_connected_components: tuple[tuple[str, ...], ...]
    cyclic_components: tuple[tuple[str, ...], ...]
    centrality: tuple[Centrality, ...]


class History(Record):
    limitations: tuple[str, ...] = ()
    commits_analyzed: int
    shallow: bool
    change_frequency: dict[str, int]


class AnalysisReport(Record):
    schema_version: Literal["1.0"] = "1.0"
    analyzer_version: str | None = None
    coverage: Coverage | None = None
    manifest: Manifest
    structure: Structure
    symbols: tuple[Symbol, ...]
    relationships: tuple[Relationship, ...]
    parse_issues: tuple[ParseIssue, ...]
    code_metrics: CodeMetrics
    module_graph: GraphReport
    call_graph: GraphReport
    history: History | None
