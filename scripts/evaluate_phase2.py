"""Evaluate retrieval against labeled paths and exercise the Phase 2 workflow."""

import argparse
import json
from pathlib import Path
from time import perf_counter

from repomentor.core.config import Settings
from repomentor.core.errors import AnalysisError
from repomentor.engine import analyze
from repomentor.intelligence.architecture import assess
from repomentor.intelligence.explanations import explain
from repomentor.intelligence.git_evolution import analyze_evolution
from repomentor.intelligence.impact import simulate
from repomentor.intelligence.investigation import investigate
from repomentor.intelligence.retrieval import build_index
from repomentor.intelligence.retrieval.embedding import BGE
from repomentor.intelligence.retrieval.evaluation import RetrievalCase, evaluate
from repomentor.repositories.git import acquire


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source")
    parser.add_argument("labels", type=Path)
    revision = parser.add_mutually_exclusive_group()
    revision.add_argument("--revision", default="HEAD")
    revision.add_argument("--worktree", action="store_true", help="Evaluate a local source tree.")
    parser.add_argument("--cutoff", type=int, default=3)
    parser.add_argument("--context-bytes", type=int, default=12_000)
    parser.add_argument("--cache-dir", type=Path)
    parser.add_argument("--embedding", choices=["auto", "cpu", "cuda"])
    args = parser.parse_args()
    cases = tuple(
        RetrievalCase.model_validate(row)
        for row in json.loads(args.labels.read_text(encoding="utf-8"))
    )
    target = next((path for case in cases for path in case.relevant_paths), None)
    if target is None:
        parser.error("Supply at least one question with a relevant path.")
    settings = Settings.from_environment()
    revision_value = None if args.worktree else args.revision
    with acquire(args.source, settings, revision=revision_value) as (root, identity):
        if args.worktree and identity:
            parser.error("--worktree requires a local source directory.")
        start = perf_counter()
        report = analyze(root, revision=revision_value, settings=settings)
        analysis_ms = (perf_counter() - start) * 1000
        embedder = BGE(device=args.embedding) if args.embedding else None
        start = perf_counter()
        index = build_index(
            report,
            root,
            cache_dir=args.cache_dir,
            embedder=embedder,
            settings=settings,
        )
        index_ms = (perf_counter() - start) * 1000
        evaluations = {}
        for name, expanded in (("without_graph", False), ("with_graph", True)):
            start = perf_counter()
            try:
                evaluation = evaluate(
                    index,
                    cases,
                    k=args.cutoff,
                    max_context_bytes=args.context_bytes,
                    expand_graph=expanded,
                )
            except AnalysisError as error:
                parser.error(str(error))
            evaluations[name] = {
                **evaluation.model_dump(mode="json"),
                "total_ms": round((perf_counter() - start) * 1000, 2),
            }
        architecture = assess(report)
        impact = simulate(report, target)
        evolution = (
            analyze_evolution(report, root, settings=settings) if report.manifest.revision else None
        )
        incident = investigate(report, f'  File "{target}", line 1, in <module>')
        explanation = explain(index, cases[0].question)
        retrieval = index.search(cases[0].question)
        print(
            json.dumps(
                {
                    "revision": report.manifest.revision,
                    "modules": report.code_metrics.parsed_modules,
                    "retrieval_mode": retrieval.mode,
                    "embedding_device": embedder.actual_device if embedder else None,
                    "indexed_chunks": retrieval.indexed_chunks,
                    "retrieval_limitations": retrieval.limitations,
                    "cache_hit": retrieval.cache_hit,
                    "architecture_findings": len(architecture.findings),
                    "impact_findings": len(impact.affected),
                    "test_candidates": len(impact.tests),
                    "analysis_ms": round(analysis_ms, 2),
                    "index_ms": round(index_ms, 2),
                    "commits_compared": evolution.commits_compared if evolution else 0,
                    "co_change_pairs": len(evolution.co_changes) if evolution else 0,
                    "investigation_candidates": len(incident.findings),
                    "explanation_status": explanation.status,
                    **evaluations,
                },
                indent=2,
                ensure_ascii=True,
            )
        )


if __name__ == "__main__":
    main()
