"""Command-line repository analyses, schema inspection, and graph queries."""

import argparse
import json
import logging
import os
import sys
from pathlib import Path
from tempfile import NamedTemporaryFile

from pydantic import ValidationError

from repomentor.analysis.graphs import query_graph
from repomentor.core.config import Settings
from repomentor.core.errors import AnalysisError
from repomentor.core.models import AnalysisReport
from repomentor.engine import analyze


class JsonLog(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        message = {"level": record.levelname.lower(), "event": record.getMessage()}
        if hasattr(record, "file_count"):
            message["file_count"] = record.file_count
        return json.dumps(message)


def _arguments(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="repomentor", description=__doc__)
    parser.add_argument(
        "--verbose", action="store_true", help="Write JSON progress logs to stderr."
    )
    commands = parser.add_subparsers(dest="command", required=True)
    analyze_parser = commands.add_parser("analyze", help="Analyze a local directory or GitHub URL.")
    analyze_parser.add_argument("source")
    analyze_parser.add_argument(
        "--revision", help="Read committed blobs at a Git branch, tag, or SHA."
    )
    analyze_parser.add_argument(
        "--output", type=Path, help="Write JSON to this file instead of stdout."
    )
    analyze_parser.add_argument(
        "--source-root", action="append", help="Override module roots. Repeatable."
    )
    analyze_parser.add_argument(
        "--history-limit", type=int, help="First-parent commits to count. 0 disables."
    )
    query_parser = commands.add_parser("query", help="Query a graph in a saved report.")
    query_parser.add_argument("report", type=Path)
    query_parser.add_argument("node")
    query_parser.add_argument("--graph", choices=["module", "call"], default="module")
    query_parser.add_argument(
        "--direction", choices=["upstream", "downstream"], default="downstream"
    )
    query_parser.add_argument("--transitive", action="store_true")
    commands.add_parser("schema", help="Print the JSON schema for reports.")
    from repomentor.interfaces.cli import intelligence

    intelligence.register(commands.add_parser)
    return parser.parse_args(argv)


def _write(text: str, output: Path | None = None) -> None:
    if output is None:
        # ASCII-safe JSON is portable through Windows console and shell redirection.
        print(json.dumps(json.loads(text), ensure_ascii=True, indent=2))
        return
    temporary: Path | None = None
    try:
        with NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            newline="\n",
            dir=output.parent,
            delete=False,
        ) as stream:
            temporary = Path(stream.name)
            stream.write(text + "\n")
        os.replace(temporary, output)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def main(argv: list[str] | None = None) -> int:
    args = _arguments(argv)
    logger = logging.getLogger("repomentor")
    handler = logging.StreamHandler()
    handler.setFormatter(JsonLog())
    previous = logger.level
    logger.addHandler(handler)
    logger.setLevel(logging.INFO if args.verbose else logging.WARNING)
    try:
        if args.command == "analyze":
            values = Settings.from_environment().model_dump()
            if args.source_root:
                values["source_roots"] = args.source_root
            if args.history_limit is not None:
                values["history_limit"] = args.history_limit
            settings = Settings.model_validate(values)
            report = analyze(args.source, revision=args.revision, settings=settings)
            _write(report.model_dump_json(indent=2), args.output)
        elif args.command == "query":
            report = AnalysisReport.model_validate_json(args.report.read_bytes())
            graph = report.module_graph if args.graph == "module" else report.call_graph
            nodes = query_graph(graph, args.node, args.direction, transitive=args.transitive)
            _write(json.dumps({"nodes": nodes}))
        elif args.command == "schema":
            _write(json.dumps(AnalysisReport.model_json_schema()))
        else:
            from repomentor.interfaces.cli import intelligence

            result = intelligence.run(args)
            _write(result.model_dump_json(indent=2), args.output)
    except ValidationError as error:
        failure = error.errors(include_url=False, include_context=False, include_input=False)[0]
        field = ".".join(map(str, failure["loc"])) or "document"
        print(
            f"repomentor: invalid settings or report at {field} ({failure['type']}).",
            file=sys.stderr,
        )
        return 2
    except AnalysisError as error:
        print(f"repomentor: {error}", file=sys.stderr)
        return 2
    except OSError:
        print(
            "repomentor: a file could not be read or written. Check paths and permissions.",
            file=sys.stderr,
        )
        return 2
    finally:
        logger.removeHandler(handler)
        logger.setLevel(previous)
    return 0
