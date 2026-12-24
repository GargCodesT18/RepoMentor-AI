# How a question becomes an answer

The caller chooses a snapshot. The HTTP layer checks session ownership and pins the snapshot for the request. The CLI pairs a saved report with verified source. Both paths construct a frozen `Context`. It rejects an index whose repository, revision or snapshot ID differs from the report.

```mermaid
flowchart TD
    Q[Question + snapshot] --> V[Validate context]
    V --> R{Explain request?}
    R -->|yes| T{Question pattern}
    T -->|Frame or log location| I[Rank possible causes]
    T -->|Impact target or file and line| D[Reverse graph traversal]
    T -->|Onboarding| G[Build reading guide]
    T -->|Other| S
    R -->|no| S[Search index]
    I --> S
    D --> S
    G --> S
    S --> C[Check hits against local index]
    C --> A{Interpretation requested and provider available?}
    A -->|No| E[Local evidence and trace]
    A -->|Yes| P[Budget and redact evidence]
    P -->|Evidence fits| L[One hosted request]
    P -->|Empty| E
    L --> F[Validate response and citation IDs]
    F --> E
```

## Responsibilities

- The analysis worker builds symbols and graphs once per snapshot. Questions reuse the saved analysis.
- The repository agent uses filenames, imports, declared main functions and incoming module edges. Its entry points are candidates. It never runs startup scripts.
- The investigation functions map reported locations or a target onto the static graph. A direct impact or investigation request uses its own endpoint and avoids retrieval.
- The retrieval index ranks chunks with BM25, optionally combines local embedding similarity and expands along graph edges. The web semantic process has a deadline. Missing, timed-out or mismatched results fall back to the local lexical index.
- The explanation function uses the same retrieval result. It accepts additional references from one routed task. The browser requires both operator enablement and per-question consent. CLI users pass `--llm`. The provider gets bounded, redacted data without tools. Validation checks citation membership. A valid citation alone cannot guarantee a claim is true.

The assistant executes a fixed plan with no recursive planner or model retries. It validates evidence against the snapshot, keeps verified local citations when the hosted budget runs out, and accepts model citations only to references included in that request. Trace steps record decisions and outcomes without storing raw prompts. Use `explain --details` to inspect the CLI summary and trace. The UI retains a short local history and evaluates each question independently. A selected source file can seed the next question.

Read `orchestration/assistant.py`, `agents/repository.py`, `intelligence/retrieval/index.py`, then `intelligence/explanations/grounding.py`. The tests in `tests/test_orchestration.py` exercise each branch with synthetic files.
