import subprocess
from pathlib import Path

import pytest
from test_repositories import GIT, git

from repomentor.core.errors import AnalysisError
from repomentor.engine import analyze
from repomentor.intelligence.architecture import RiskWeights, assess
from repomentor.intelligence.git_evolution import analyze_evolution
from repomentor.intelligence.impact import simulate
from repomentor.intelligence.investigation import investigate


def write(root: Path, name: str, text: str) -> None:
    path = root / name
    path.parent.mkdir(exist_ok=True, parents=True)
    path.write_text(text, encoding="utf-8")


def test_reverse_impact_paths_and_bounds(tmp_path: Path) -> None:
    write(tmp_path, "core.py", "def leaf():\n    return 7\n")
    write(tmp_path, "service.py", "from core import leaf\ndef service():\n    return leaf()\n")
    write(
        tmp_path,
        "tests/test_api.py",
        "from service import service\ndef test_api():\n    return service()\n",
    )
    report = analyze(tmp_path)
    result = simulate(report, "core.py", line=2, hops=2)
    assert result.changed[0].name == "core.leaf"
    assert result.affected[0].entity.name == "service.service"
    test = next(row for row in result.tests if row.entity.name.endswith(".test_api"))
    assert test.distance == 2
    assert [step.relation for step in test.path.steps] == ["call", "call"]
    assert [step.evidence[0].path for step in test.path.steps] == [
        "service.py",
        "tests/test_api.py",
    ]
    assert all(row.distance == 1 for row in simulate(report, "core.leaf", hops=1).affected)
    assert simulate(report, "core.leaf", max_nodes=1).truncated
    assert not simulate(report, "tests.test_api.test_api").tests


def test_ambiguity_is_uncertainty_and_no_fabricated_path(tmp_path: Path) -> None:
    write(tmp_path, "dupe.py", "def work(): pass\n")
    write(tmp_path, "src/dupe.py", "def work(): pass\n")
    write(tmp_path, "entry.py", "import dupe\ndef entry():\n    dupe.work()\n")
    write(tmp_path, "caller.py", "from entry import entry\ndef caller():\n    entry()\n")
    report = analyze(tmp_path)
    result = simulate(report, "entry.entry")
    assert not any(row.entity.path.endswith("dupe.py") for row in result.affected)
    assert result.affected[0].entity.name == "caller.caller"
    assert result.affected[0].confidence == "limited"
    assert result.uncertain_by_changed_id[result.changed[0].id] >= 1


def test_patch_ignores_context_and_maps_innermost_function(tmp_path: Path) -> None:
    write(
        tmp_path, "a.py", "def outer():\n    def inner():\n        return 2\n    return inner()\n"
    )
    diff = "--- a/a.py\n+++ b/a.py\n@@ -1,4 +1,4 @@\n def outer():\n     def inner():\n-        return 1\n+        return 2\n     return inner()\n"
    result = simulate(analyze(tmp_path), patch=diff)
    assert {row.name for row in result.changed} == {"a", "a.outer.inner"}
    assert result.affected[0].entity.name == "a.outer"


def test_architecture_risk_cycles_and_weights(tmp_path: Path) -> None:
    write(tmp_path, "a.py", "import b\n")
    write(tmp_path, "b.py", "import a\n")
    write(tmp_path, "c.py", "def main(v):\n    if v:\n        return 1\n")
    report = analyze(tmp_path)
    result = assess(report)
    assert result.model_dump_json() == assess(report).model_dump_json()
    a, b, c = result.findings
    assert a.cycle == b.cycle == ("a.py", "b.py")
    assert a.imports == 1 and a.reverse_dependencies == 1
    assert a.dependency_concentration == 0.5
    assert c.decision_points == 1
    weighted = assess(
        report, weights=RiskWeights(cycle=0, coupling=0, dependents=0, bottleneck=0, complexity=10)
    )
    assert weighted.findings[0].path == "c.py"


def test_class_change_reaches_method_callers(tmp_path: Path) -> None:
    write(tmp_path, "a.py", "class Target:\n    def update(self):\n        return 1\n")
    write(
        tmp_path,
        "b.py",
        "from a import Target\ndef execute(target):\n    return Target.update(target)\n",
    )
    result = simulate(analyze(tmp_path), "a.Target")
    assert {item.name for item in result.changed} == {"a.Target", "a.Target.update"}
    assert result.affected[0].entity.name == "b.execute"
    assert result.affected[0].path.steps[0].evidence[0].start_line == 3


def test_stack_frames_and_candidate_paths(tmp_path: Path) -> None:
    write(tmp_path, "src/job.py", "def decode():\n    return 1\ndef run():\n    decode()\n")
    report = analyze(tmp_path)
    result = investigate(
        report, '  File "C:\\work\\src\\job.py", line 4, in run\nValueError: failure'
    )
    assert result.findings[0].entity.name == "job.run"
    linked = next(row for row in result.findings if row.entity.name == "job.decode")
    assert linked.path.steps[0].relation == "call"
    assert result.observations[0].start_line == 4
    assert investigate(report, '  File "src/../src/job.py", line 4, in run').unmatched_frames == 1
    assert investigate(report, '  File "src/job.py", line 99, in run').unmatched_frames == 1
    assert investigate(report, "ValueError: decode value").findings[0].entity.name == "job.decode"


@pytest.mark.skipif(GIT is None, reason="Git unavailable")
def test_git_evolution_cochanges_and_shallow_boundary(tmp_path: Path) -> None:
    root = tmp_path / "project"
    root.mkdir()
    git(root, "init", "--template=")
    options = (
        "-c",
        "user.name=RepoMentor Test",
        "-c",
        "user.email=test@example.invalid",
        "-c",
        "commit.gpgsign=false",
    )
    for value in (1, 2, 3):
        write(root, "a.py", f"if {value}:\n    pass\n")
        write(root, "b.py", f"x = {value}\n")
        git(root, "add", ".")
        git(root, *options, "commit", "-qm", "update")
    report = analyze(root, revision="HEAD")
    results = analyze_evolution(report, root)
    assert results.commits_compared == 3
    assert results.hotspots[0].path == "a.py"
    assert sum(results.monthly_commits.values()) == 3
    assert results.co_changes[0].commits == 3
    shallow = tmp_path / "shallow"
    subprocess.run(
        [GIT, "clone", "--depth", "2", "--template=", root.as_uri(), str(shallow)],
        check=True,
        capture_output=True,
    )
    thin = analyze_evolution(analyze(shallow, revision="HEAD"), shallow)
    assert thin.shallow and thin.commits_seen == 2 and thin.commits_compared == 1
    assert thin.co_changes == ()
    with pytest.raises(AnalysisError, match="does not match"):
        analyze_evolution(report, shallow)
