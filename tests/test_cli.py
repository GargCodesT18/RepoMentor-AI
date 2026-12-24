import json
import subprocess
import sys
from pathlib import Path

import pytest

from repomentor.core.models import AnalysisReport


def cli(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "repomentor", *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )


def test_cli_analysis_queries_and_errors(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "a.py").write_bytes(b"import b\n")
    (repo / "b.py").touch()
    report = tmp_path / "report.json"
    result = cli("--verbose", "analyze", str(repo), "--output", str(report))
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stderr)["event"] == "inventory_complete"
    assert result.stdout == ""
    assert AnalysisReport.model_validate_json(report.read_bytes()).schema_version == "1.0"
    result = cli("query", str(report), "a.py::<module>", "--transitive")
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == {"nodes": ["b.py::<module>"]}
    result = cli("query", str(report), "missing")
    assert result.returncode == 2 and "exact node ID" in result.stderr
    result = cli("analyze", str(repo), "--history-limit", "-1")
    assert result.returncode == 2 and "history_limit" in result.stderr
    assert json.loads(cli("schema").stdout)["properties"]["schema_version"]["const"] == "1.0"


def test_included_sample(tmp_path: Path) -> None:
    sample = Path(__file__).resolve().parents[1] / "data" / "raw" / "regression_ml_end_to_end"
    if not (sample / ".git").exists():
        pytest.skip("Optional local sample checkout is absent.")
    report = tmp_path / "sample.json"
    result = cli("analyze", str(sample), "--revision", "HEAD", "--output", str(report))
    assert result.returncode == 0, result.stderr
    analyzed = AnalysisReport.model_validate_json(report.read_bytes())
    assert analyzed.manifest.mode == "commit"
    assert analyzed.code_metrics.parsed_modules == 16
    assert analyzed.code_metrics.symbols_by_kind["function"] == 44
    assert not analyzed.parse_issues
    assert analyzed.history is not None
    assert analyzed.module_graph.edges
    assert analyzed.call_graph.edges
