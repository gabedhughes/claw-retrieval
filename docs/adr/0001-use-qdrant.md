# ADR-0001: Use Qdrant as the vector database

**Status:** Accepted
Date accepted: 2026-12-19

## Context

ClawRetrieval needs persistent passage retrieval that is independent of the client language, embedding provider and agent framework. Search must support source metadata, corpus filters and eventually hybrid retrieval.

## Decision

Use Qdrant as a separate service, accessed through a typed repository abstraction. Begin with cosine dense search and a versioned collection compatible with one verified embedding configuration. Retain original source files independently; Qdrant is a derived search index, not the sole source of truth.

## Alternatives considered

- OpenClaw's native memory: simpler for conversational recall but tightly coupled to the agent and not intended here as an independently reusable document service.
- SQLite with a vector extension: small deployment and easy backup; an attractive option for minimal single-process prototypes.
- PostgreSQL with pgvector: useful if relational workloads and vector search should share a database; adds a relational stack not otherwise needed for this MVP.
- Qdrant: separate operational service, metadata filtering, vector queries and future multi-stage/hybrid query support.

## Rationale

Qdrant provides the storage/search primitive we want while preserving an HTTP/gRPC boundary. Its query and filtering features fit a passage-level index and subsequent retrieval experiments. Its Rust implementation does not require the caller to be written in Rust.

## Consequences

We must manage a database volume, versioning, credentials, collection compatibility, readiness and backups. Model changes require re-embedding and controlled migration. Every query must be constrained by backend authorization; payload filters alone do not decide permissions. Measure retrieval quality and latency before adding another search engine.

## Verification

M1 and M3 will validate version compatibility, persistence, dimension checking and filtered retrieval. M4 will establish a dense baseline. See [references](../REFERENCES.md).

## Decision history

### 2026-12-19 — Accepted

Approved by: Gabe

Qdrant was selected as it provides several capabilities that will align with the long-term objectives of the this project. These include:
    - Dense vector similarity search
    - Metadata-based filtering
    - Persistent storage
    - Hybrid and multi-stage retreival
    - REST and gRPC interfaces
    - Independent deployment and scaling

If we one day replace EmbeddingGemma with a different embedding model, we can rebuild the index without losing the original data. We accept the trade-off of maintaining a seperate database server in exchange for greater flexibility and independence. 