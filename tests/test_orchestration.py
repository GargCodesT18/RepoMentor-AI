import json

import pytest

from repomentor.core.errors import AnalysisError
from repomentor.engine import analyze
from repomentor.intelligence.retrieval import build_index
from repomentor.orchestration import Context, answer, guide


@pytest.fixture
def context(tmp_path):
    (tmp_path / "main.py").write_text(
        "from fastapi import FastAPI\nfrom engine import calculate\n"
        "def main():\n    return calculate()\n",
        encoding="utf-8",
    )
    (tmp_path / "engine.py").write_text("def calculate():\n    return 42\n", encoding="utf-8")
    (tmp_path / "README.md").write_text("Example calculator\n", encoding="utf-8")
    (tmp_path / ".env").write_text("PRIVATE=neverinclude", encoding="utf-8")
    report = analyze(tmp_path)
    return Context(report, build_index(report, tmp_path))


def test_reading_order(context):
    result = guide(context.report)
    assert result.technologies == ("FastAPI",)
    assert result.entries[0].line == 3
    assert [row.path for row in result.reading_order] == ["README.md", "main.py", "engine.py"]
    assert result.reading_order[-1].reason == "Imported by 1 module"
    assert ".env" not in result.files


@pytest.mark.parametrize(
    ("question", "route", "path"),
    [
        ("Where should I start?", "guide", "README.md"),
        ("What are the entry points in this repo?", "guide", "README.md"),
        ('  File "engine.py", line 2, in calculate', "investigate", "engine.py"),
        ("impact engine.py", "impact", "main.py"),
        ("impact engine.py:2", "impact", "main.py"),
    ],
)
def test_routing(context, question, route, path):
    result = answer(context, question)
    assert result.trace == (route, "lexical", "provider_unavailable")
    assert path in result.summary
    assert any(e.path == path and e.start_line for e in result.explanation.evidence)


def test_specific_entry_point_question_uses_retrieval(context):
    result = answer(context, "Where does the entry point import calculate?")
    assert result.trace == ("lexical", "provider_unavailable")


def test_snapshot_validation(context, tmp_path):
    (tmp_path / "engine.py").write_text("def changed(): pass", encoding="utf-8")
    other = analyze(tmp_path)
    with pytest.raises(AnalysisError):
        Context(other, context.index)
    foreign = build_index(other, tmp_path).search("changed")
    result = answer(context, "calculate", semantic=lambda: foreign)
    assert result.retrieval.snapshot != foreign.snapshot
    assert result.retrieval.hits and "service budget" in result.retrieval.limitations[-1]


def test_native_main_entry(tmp_path):
    (tmp_path / "launcher.cpp").write_text("int main() { return 0; }", encoding="utf-8")
    assert guide(analyze(tmp_path)).entries[0].path == "launcher.cpp"


def test_local_import_is_not_a_detected_framework(tmp_path):
    (tmp_path / "web.py").write_text("import flask\n", encoding="utf-8")
    (tmp_path / "flask.py").write_text("def local(): pass\n", encoding="utf-8")
    assert "Flask" not in guide(analyze(tmp_path)).technologies


def test_quoted_script_imports_detect_frameworks(tmp_path):
    (tmp_path / "client.tsx").write_text(
        "import React from 'react';\nimport { createRoot } from \"react-dom/client\";\n",
        encoding="utf-8",
    )
    (tmp_path / "server.ts").write_text(
        'import express from "express";\nimport { headers } from "next/headers";\n',
        encoding="utf-8",
    )
    assert guide(analyze(tmp_path)).technologies == ("Express", "Next.js", "React")


def test_provider_budget_keeps_local_evidence_and_rejects_unsent_citation(context, monkeypatch):
    monkeypatch.setenv("REPOMENTOR_LLM_INPUT_BUDGET", "1024")
    question = "Where should I start?"
    local = answer(context, question)
    assert local.explanation is not None

    class Provider:
        def complete(self, system, payload, settings):
            assert excluded not in {row["id"] for row in json.loads(payload)["evidence"]}
            return json.dumps(
                {
                    "claims": [{"statement": "Start here", "citations": [excluded]}],
                    "uncertainty": "Verify in source",
                }
            )

    payloads = []

    class Capture:
        def complete(self, system, payload, settings):
            payloads.append(json.loads(payload))
            return "{}"

    result = answer(context, question, provider=Capture())
    sent = {row["id"] for row in payloads[0]["evidence"]}
    excluded = next(ref.id for ref in local.explanation.evidence if ref.id not in sent)
    assert result.explanation is not None
    assert result.explanation.evidence == local.explanation.evidence
    assert answer(context, question, provider=Provider()).explanation.status == "invalid_response"


def test_timeout_and_no_unrequested_calls(context, monkeypatch):
    calls = []

    class Provider:
        def complete(self, *args):
            calls.append(1)
            raise TimeoutError("secret detail")

    def unavailable():
        raise TimeoutError()

    result = answer(context, "calculate", interpret=False, provider=Provider())
    assert not calls and result.explanation is None
    result = answer(context, "calculate", semantic=unavailable, provider=Provider())
    assert calls == [1] and result.trace == (
        "semantic",
        "semantic_failed",
        "lexical",
        "provider_failed",
    )
    assert result.retrieval.hits and "secret detail" not in result.model_dump_json()
    monkeypatch.setenv("REPOMENTOR_LLM_TIMEOUT", "invalid")
    result = answer(context, "calculate", provider=Provider())
    assert "invalid_provider_settings" in result.trace and calls == [1]
