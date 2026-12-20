# Development roadmap

Each milestone is a proposed, independently reviewable slice. Dates and performance targets are intentionally not fixed until baseline measurements exist.

## Phase A — foundation and core modules

| Milestone | Scope / deliverable | Maintainer acceptance gate | Status | Completed | Issue |
| --- | --- | --- | --- | --- | --- |
| M0 | Documentation-only PR, ADR review, developer environment | Review architecture, security model, scope, license decision and staged diff. Confirm WSL/Docker/GPU preflight. No application code. | Complete | 2026-12-19 | #2 | 
| M1 | Docker Compose infrastructure: Ollama and Qdrant | Verify GPU access, health endpoints, persistent volume survives restart, ports are not exposed beyond intended local interfaces, record exact image/model versions and digests. | Complete | 2026-12-19 | #3 |
| M2 | Typed embedding provider interface and Ollama adapter | Real document/query embeddings are finite, nonempty and same expected dimension; inspect GPU/CPU use; reject overly long inputs; confirm timeout and model unavailable paths. | Complete | 2026-12-19 | #4 |
| M3 | Backend-independent vector repository with a Qdrant adapter | Verify idempotent collection setup, non-destructive schema rejection, completed single and batch upserts without duplicate IDs, reads and deletion by ID, and vector and metadata persistence across a Qdrant restart. Verify bounded service-loss errors and cleanup of isolated test collections. | Complete | 2026-12-19 | #5 |
| M4 | Dense retrieval and baseline evaluation | Index a small permitted fixture corpus; return relevant passages for paraphrased questions; report Recall@K, MRR and latency; verify provenance and an unanswerable query returns no evidence when threshold policy warrants it. | Complete | 2026-12-19 | #6 |
| M5 | Text/Markdown ingestion, chunks, revisions | Reindex identical fixture without duplication; modified and deleted sources behave as documented; failed indexing never activates a partial revision; locators resolve; credential and traversal exclusions verified. | Complete | 2026-12-19 | #7 |

## Phase B — independently usable MVP

| Milestone | Scope / deliverable | Maintainer acceptance gate | Status | Completed | Issue |
| --- | --- | --- | --- | --- | --- |
| M6 | FastAPI retrieval service, OpenAPI contract, basic token auth | Search via curl with valid token; invalid/missing auth, bounds, backend timeout and readiness tested. Evidence is bounded and citations resolve to the expected fixture revision. | Planned | — | — |
| M7 | OpenClaw TypeScript adapter | Register a version-verified optional read-only search tool, call against live API from an approved primary agent, verify the returned evidence and citations. Test denied access, malformed input, unavailable backend; confirm no direct Qdrant/host access. | Planned | — | — |

M7 is the MVP exit: a local-first text retrieval service and a working explicit OpenClaw search tool. Use synthetic/public data only until security controls appropriate to the chosen deployment are validated. A standalone API can be useful even if agent authentication compatibility is still being investigated.

## Phase C — measured retrieval improvements

| Milestone | Scope / deliverable | Maintainer acceptance gate | Status | Completed | Issue |
| --- | --- | --- | --- | --- | --- |
| M8 | Keyword/sparse retrieval and rank fusion | Compare dense-only vs hybrid on fixed semantic and exact-term questions; report accuracy and latency differences with no invented normalization. | Planned | — | — |
| M9 | Cross-encoder reranking | Measure relevance improvement over M8 and GPU memory/latency on the RTX 5060; document when to bypass reranking. | Planned | — | — |
| M10 | Structured documents, hierarchical chunks, read/expand | Verify heading, table, page and section fidelity; expansions preserve provenance and enforce the same authorization as search. | Planned | — | — |
| M11 | Agent-specific authentication, domain ACLs, revision history | Deny unauthorized search, direct read, expansion and cached results; test valid role scopes, revocation and prohibited cross-agent transfers. | Planned | — | — |
| M12 | Operational readiness: metrics, backups, deployment, CI | Observe meaningful failures in metrics, restore a snapshot and original corpus, compare recovered results, rerun integration tests, document runbooks and secrets rotation. | Planned | — | — |

## Phase D — research / future extensions

- Adaptive retrieval with bounded iterations, latency and context budgets.
- Automatically maintained corpora, supported multimodal indexing, image/OCR/audio provenance.
- Rust retrieval API implementing the same contract, with Python document/ML tooling retained where useful.
- Distributed deployments and specialist-agent authorization; migration and rollback rehearsals.
- Optional MCP client/server adapter after the core contract stabilizes.

## Evaluation protocol

Keep a versioned, synthetic or appropriately licensed corpus and query set with human-judged relevant passage/revision labels. Include paraphrases, exact error codes, misleading near-matches, questions with no supporting evidence, duplicate/stale revisions, and authorization negatives once access policy is introduced.

Measure:
- Recall@K, MRR, optionally nDCG for graded relevance.
- Citation correctness and relevance per consumed evidence token.
- Index throughput, per-stage latency, end-to-end p50/p95/p99 where meaningful, errors and memory usage.
- Cold versus warm execution, repeated runs, model digest, Qdrant settings, corpus size and hardware.
- Unauthorized evidence exposure (must be zero in tested cases, not a general guarantee).

Use the same corpus, query labels, environment, metric definitions and model identities when comparing pipelines. Freeze a test set separate from tuning examples; document changes. Do not report benchmark measurements that haven't been run.

## First issues after foundation approval

1. M1: Create a small GPU-enabled Compose stack, record version pins and verify end-to-end health.
2. M2: Implement the embedding provider interface and live acceptance instructions.
3. M3: Implement the Qdrant vector repository against controlled fixtures.

Keep each issue small. Codex can implement a scoped module and unit tests; the maintainer owns final integration tests and PR acceptance, as defined in [AGENTS.md](../AGENTS.md).
