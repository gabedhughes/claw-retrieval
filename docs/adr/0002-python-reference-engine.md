# ADR-0002: Build a Python reference engine before evaluating Rust

**Status:** Accepted
Date accepted: 12-19-2026

## Context

The initial retrieval engine will coordinate network calls, document processing, evaluation and eventually ML reranking. The maintainer is pursuing infrastructure engineering skills and wants to understand each module and independently validate it.

## Decision

Use typed Python for reference retrieval, FastAPI for HTTP/JSON, Pydantic for validation, and small interfaces for embedding, storage and parsing. Prefer async I/O when justified by the client and concurrency needs; do not assume an async framework alone makes blocking work concurrent.

Preserve an OpenAPI contract, fixture corpus and integration suite. Consider a Rust implementation with Axum/Tokio and the Qdrant client only after the Python baseline is measured.

## Alternatives considered

- Rust from the start: strong type/ownership guarantees, efficient runtime and concurrency; steeper implementation/debugging learning curve and potentially more integration work for ML/document libraries.
- Python only forever: minimal language complexity; may leave bottlenecks unexplored.
- Python reference plus optional Rust experiment: fastest path to reliable baseline and controlled comparison.

## Rationale

The initial expensive operations occur in the embedding runtime and Qdrant. Python's orchestration cost may not dominate end-to-end latency, but this is a hypothesis, not a benchmark claim. Python's tooling is useful for document ingestion, ML experiments and the maintainer's network automation career.

## Consequences

Maintain strict contracts, versioned dependencies and tests. Profile latency (including tail latency), concurrency, CPU and memory before rewriting. A future Rust engine must use the same behavior and dataset; compare both under equivalent transport and workload conditions. Keep ingestion and reranking in Python where appropriate.

## Verification

M2–M7 establish the reference service; M8–M9 evaluate pipeline enhancements. Any Rust work starts as a separate ADR/experiment with measured acceptance criteria.


## Decision history

### 2026-12-19 — Accepted

Approved by: Gabe

Python was selected for the initial reference implementation
because development speed, library availability, and ease of
testing are more important than theoretical performance
advantages at this stage.

A future Rust implementation should be evaluated against
measured performance characteristics of the Python engine.