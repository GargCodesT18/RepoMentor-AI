"""CLI adapters for the programmatic intelligence services."""

import argparse
from collections.abc import Callable
from pathlib import Path

from repomentor.core.errors import AnalysisError
from repomentor.core.models import AnalysisReport, Record
from repomentor.intelligence.architecture import assess
from repomentor.intelligence.explanations import OpenRouter
from repomentor.intelligence.git_evolution import analyze_evolution
from repomentor.intelligence.impact import simulate
from repomentor.intelligence.investigation import investigate
from repomentor.intelligence.retrieval import build_index
from repomentor.intelligence.retrieval.embedding import BGE
from repomentor.orchestration import Context, answer, guide


def register(add: Callable[..., argparse.ArgumentParser]) -> None:
    def command(name: str, help_text: str) -> argparse.ArgumentParser:
        parser = add(name, help=help_text)
        parser.add_argument("report", type=Path)
        parser.add_argument("--output", type=Path)
        return parser

    impact = command("impact", "Trace reverse dependencies of a change.")
    impact.add_argument("target", nargs="?")
    impact.add_argument("--line", type=int)
    impact.add_argument("--patch", type=Path)
    impact.add_argument("--hops", type=int, default=3)
    command("guide", "Map entry points and reading order.")
    command("architecture", "Rank static architecture risks.")
    evolution = command("evolution", "Measure bounded Git change history.")
    evolution.add_argument("source")
    evolution.add_argument("--limit", type=int, default=40)
    investigation = command("investigate", "Rank candidate causes from an error or traceback.")
    investigation.add_argument("symptom", nargs="?", default="")
    investigation.add_argument("--log-file", type=Path)
    investigation.add_argument("--suspect", action="append", default=[])
    investigation.add_argument("--hops", type=int, default=2)
    for name, help_text in (
        ("retrieve", "Retrieve snapshot-scoped source evidence."),
        ("explain", "Generate an evidence-constrained explanation."),
    ):
        retrieval = command(name, help_text)
        retrieval.add_argument("source")
        retrieval.add_argument("question")
        retrieval.add_argument("--cache-dir", type=Path)
        retrieval.add_argument("--semantic", action="store_true", help="Use local BGE embeddings.")
        retrieval.add_argument("--device", choices=["auto", "cpu", "cuda"], default="auto")
        if name == "retrieve":
            retrieval.add_argument("--top-k", type=int, default=8)
        else:
            retrieval.add_argument(
                "--details",
                action="store_true",
                help="Include the routing trace and local summary.",
            )
            retrieval.add_argument(
                "--llm",
                action="store_true",
                help="Send bounded excerpts to the configured provider.",
            )


def _text(path: Path, maximum: int) -> str:
    with path.open("rb") as stream:
        data = stream.read(maximum + 1)
    if len(data) > maximum:
        raise AnalysisError("Input file exceeds the supported size.")
    try:
        return data.decode("utf-8-sig")
    except UnicodeError:
        raise AnalysisError("Input file must be UTF-8.") from None


def run(args: argparse.Namespace) -> Record:
    report = AnalysisReport.model_validate_json(args.report.read_bytes())
    if args.command == "impact":
        return simulate(
            report,
            args.target,
            line=args.line,
            hops=args.hops,
            patch=_text(args.patch, 1_000_000) if args.patch else None,
        )
    if args.command == "guide":
        return guide(report)
    if args.command == "architecture":
        return assess(report)
    if args.command == "evolution":
        return analyze_evolution(report, args.source, limit=args.limit)
    if args.command == "investigate":
        return investigate(
            report,
            _text(args.log_file, 128_000) if args.log_file else args.symptom,
            suspected=tuple(args.suspect),
            hops=args.hops,
        )
    index = build_index(
        report,
        args.source,
        cache_dir=args.cache_dir,
        embedder=BGE(device=args.device) if args.semantic else None,
    )
    if args.command == "retrieve":
        return index.search(args.question, top_k=args.top_k)
    result = answer(
        Context(report, index),
        args.question,
        provider=OpenRouter.from_environment() if args.llm else None,
    )
    if args.details:
        return result
    assert result.explanation is not None
    return result.explanation
