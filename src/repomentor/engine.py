"""Orchestrate one repository analysis."""

import logging
from pathlib import Path, PurePosixPath

from repomentor.analysis import git_history, metrics, structure
from repomentor.analysis.graphs import build_graphs, export_graph
from repomentor.analysis.languages import grammar
from repomentor.analysis.languages.resolution import resolve_languages
from repomentor.analysis.languages.syntax import SyntaxFile, parse_source
from repomentor.analysis.parsing import ParsedModule, parse
from repomentor.analysis.resolution import Resolver, validate_source_roots
from repomentor.core.config import Settings
from repomentor.core.errors import AnalysisError
from repomentor.core.models import ANALYZER_VERSION, AnalysisReport, History, Manifest, ParseIssue
from repomentor.repositories.git import acquire, detect_git
from repomentor.repositories.inventory import inventory

LOGGER = logging.getLogger(__name__)


def analyze(
    source: str | Path,
    *,
    revision: str | None = None,
    settings: Settings | None = None,
    scratch: Path | None = None,
) -> AnalysisReport:
    settings = settings or Settings.from_environment()
    if not validate_source_roots(settings.source_roots):
        raise AnalysisError("Source roots must be repository-relative POSIX paths.")
    with acquire(source, settings, revision=revision) as (root, identity):
        if identity is not None:
            settings = settings.model_copy(update={"partial": True})
        git = detect_git(root, settings)
        bare = git is not None and not (root / ".git").exists()
        committed = revision is not None or bare
        if committed and git is None:
            raise AnalysisError("Revision selection requires a Git repository root.")
        commit = None
        if git is not None:
            if committed:
                commit = git.revision(
                    revision if revision is not None and identity is None else "HEAD"
                )
            else:
                git.run("rev-parse", "--git-dir")
                commit = git.run("rev-parse", "--verify", "HEAD", optional=True).decode().strip()
                commit = commit or None
        manifest, analysis_files = inventory(root, git, commit, committed, identity, settings)
        history = (
            git_history.analyze(git, commit, settings.history_limit) if git and commit else None
        )
        return analyze_inventory(manifest, analysis_files, settings, history, scratch=scratch)


def analyze_inventory(
    manifest: Manifest,
    analysis_files: dict[str, bytes],
    settings: Settings,
    history: History | None = None,
    *,
    scratch: Path | None = None,
) -> AnalysisReport:
    LOGGER.info("inventory_complete", extra={"file_count": len(manifest.files)})
    modules: list[ParsedModule] = []
    other_modules: dict[str, SyntaxFile] = {}
    issues: list[ParseIssue] = []
    projects = {
        PurePosixPath(item.path).parent
        for item in manifest.files
        if PurePosixPath(item.path).name in {"pyproject.toml", "setup.py", "setup.cfg"}
    }
    inferred = {root for project in projects for root in (project, project / "src")}
    for path, data in analysis_files.items():
        language = grammar(path)
        if language != "python":
            if language is not None:
                source, issue = parse_source(path, data, language)
                if source is not None:
                    other_modules[path] = source
                if issue is not None:
                    issues.append(issue)
            continue
        roots = settings.source_roots
        if roots == ("src", "."):
            roots = (
                *roots,
                *(
                    str(parent)
                    for parent in PurePosixPath(path).parents
                    if parent in inferred and str(parent) not in roots
                ),
            )
        module, issue = parse(path, data, roots)
        if module is not None:
            modules.append(module)
        if issue is not None:
            issues.append(issue)
    symbols = tuple(
        sorted(
            (
                *(scope.symbol for module in modules for scope in module.scopes.values()),
                *(symbol for module in other_modules.values() for symbol in module.symbols),
            ),
            key=lambda item: (
                item.location.path,
                item.location.line,
                item.location.column,
                item.kind != "module",
                item.id,
            ),
        )
    )
    relationships = (
        *Resolver(modules).resolve(),
        *resolve_languages(other_modules, analysis_files, manifest, scratch),
    )
    module_graph, call_graph = build_graphs(symbols, relationships)
    return AnalysisReport(
        analyzer_version=ANALYZER_VERSION,
        coverage=metrics.coverage(manifest, symbols, relationships, tuple(issues)),
        manifest=manifest,
        structure=structure.summarize(manifest.files),
        symbols=symbols,
        relationships=relationships,
        parse_issues=tuple(issues),
        code_metrics=metrics.summarize(symbols, relationships, tuple(issues)),
        module_graph=export_graph(module_graph),
        call_graph=export_graph(call_graph),
        history=history,
    )
