# Five-minute walkthrough

1. Open the workbench and submit a small public Python GitHub repository. Record the exact commit and review omissions. For a network-free example use the CLI commands in the README.
2. Show the suggested starting files and explain why an entry point is only a candidate. Open a source file, focus its graph node and follow an import to its evidence.
3. Choose a frequently imported file for impact analysis. Show a path back to a dependent. Paste a matching `path.py:LINE` into investigation and compare the resulting candidates.
4. Ask “Where should I start?” and open a cited line. Then ask about a specific symbol. Explain the trace, missing provider behavior and the consent control.
5. Show a JSON export. Point out unresolved references, conditional edges and the difference between snapshot identity and analyzer version.

## Questions worth practicing

**Why use a modular monolith?** The engine works without HTTP. One SQLite transaction publishes a report and job status, and worker processes can be stopped on timeout. A single service lease limits horizontal scaling.

**How do you find cycles?** Group nodes by mutual reachability. A component with multiple members or one node with a self-edge is cyclic. Strongly connected components take linear time in nodes plus edges.

**Why can impact miss a caller?** Reverse traversal only sees resolved edges. Reflection, runtime imports and dynamic dispatch can hide paths. File-level edges can also overestimate impact.

**Why combine retrieval methods?** BM25 rewards exact identifiers. Embeddings can match related language. Graph expansion can connect a definition to a caller. Compare ranked file recall and reciprocal rank with expansion enabled and disabled.

**What keeps answers grounded?** Source digests, snapshot identity, evidence IDs, line spans, bounded context and response validation. The user can inspect the underlying code. Semantic correctness still needs review.

**How do you handle untrusted input?** Read files as data, restrict acquisition and paths, bound resources, isolate background jobs, and avoid model tools. Redaction is best effort. A subprocess alone cannot provide full isolation.

**What happens at capacity?** A transaction selects eligible least-recently-used snapshots. Active readers and jobs protect their data. Expired handles return HTTP 410. If every slot is protected, publication fails with a retryable capacity message.
