# ADR-0005: Document Ingestion Pipeline

## Status

Accepted

## Context

ClawRetrieval provides backend-independent embedding generation,
persistent vector storage, and dense semantic retrieval.

A document ingestion pipeline is required to transform source
documents into searchable knowledge while preserving provenance,
maintaining document identity, and supporting repeatable updates.

The ingestion architecture must remain independent of specific
embedding providers and vector database implementations.

## Decision

Implement a modular document ingestion pipeline consisting of:

1. Document parsing
2. Text chunking
3. Embedding generation
4. Vector persistence
5. Revision publication

### Document Parsing

Define a parser abstraction with one initial implementation for
UTF-8 Markdown and plain-text documents. Parse explicitly approved sources
under a corpus root. Do not crawl directories or follow links.

Additional formats can use new parser implementations without changing
the embedding or publication stages. Each format still needs an explicit
source allowlist and size policy.

### Chunking

Use deterministic, paragraph-aware text chunking with configurable
chunk size and overlap.

Segment accepted text before embedding. Prefer paragraph boundaries,
then whitespace, then character boundaries. Reject sources beyond
ingestion limits and surface embedding model limits rather than
silently truncating content.

### Document Identity

Maintain separate identifiers for documents, revisions, and chunks.

- Document IDs are stable for a corpus ID and corpus-relative source
  path. A rename requires explicitly deleting the old source entry
  and ingesting the new path.
- Revision IDs are SHA-256 hashes of the exact source bytes.
- Logical chunk IDs are deterministic given the document ID, source
  revision, parser and chunking versions, chunk policy, embedding
  descriptor, and chunk position.
- Physical vector point IDs are scoped to the publication attempt.
  Delayed writes or deletes for an earlier attempt cannot target a
  later attempt's points, even for the same logical chunk.

A chunking configuration change rebuilds the affected source on
re-ingestion. An embedding descriptor change requires a new dedicated
collection and manifest so that incompatible vectors are not mixed.

### Provenance

Indexed chunks preserve the corpus-relative source path, revision,
document and chunk IDs, title, heading path where present, and the
source text range. Locators apply to the exact source revision.

This metadata will support source citations and future
context-expansion capabilities.

### Re-ingestion and Revision Publication

Document ingestion must be idempotent.

Re-ingesting unchanged content with unchanged ingestion
configuration must not create duplicate records.

A local SQLite manifest binds one corpus and one embedding descriptor to
a dedicated vector collection. The manifest records a staged generation
before vector writes. After all replacement chunks have been embedded
and the vector repository confirms their writes, a single manifest
transaction publishes the new generation and retires the previous one.

Search of an ingestion-managed collection must use the manifest's
active generations as a filter before ranking. Readers see the complete
previous generation or the complete new generation, not a mixture.
Raw vector repository search bypasses this guarantee. This is atomic
search visibility, not a distributed transaction between SQLite and the
vector store.

Cleanup removes retired points after publication. If a failure occurs
before publication, the previous generation remains searchable. If
cleanup fails after publication, the new generation stays visible and
retrying the operation can finish cleanup. Explicit deletion unpublishes
the source before removing its points and does not remove the source
file. M5 assumes one operator writer and a shared local manifest for
all readers and writers of its collection.

### Infrastructure Independence

The ingestion pipeline consumes the existing embedding provider and
vector repository abstractions. Revision-aware repositories add
generation-filtered search and batched point deletion. The current
deployment uses SQLite for the manifest and Qdrant for the vectors.

No direct dependency on Ollama or Qdrant should exist within
document parsing, chunking, or ingestion orchestration logic.

## Alternatives Considered

### Fixed-size chunking

Rejected as the sole chunking strategy because arbitrary boundaries
may disrupt semantic context and document structure.

### Random chunk identifiers

Rejected for logical chunk identity because it must be reproducible
for provenance and idempotent ingestion. Physical point identity is
separately scoped to each attempt for safe retries.

### Full collection re-indexing

Rejected as the default update mechanism because individual
document changes should not require re-embedding unrelated content.

### Unfiltered revision replacement

Rejected because writing new points before deleting old ones could expose
duplicates or a partial revision. Deleting old points first could remove
working evidence when a write fails. Neither meets the M5 acceptance gate.

### Distributed revision transactions

Deferred. A local manifest provides the required search visibility without
a cross-store transaction. Multi-host writers and coordinated backup and
restore require a separate decision.

## Rationale

A modular and deterministic ingestion pipeline provides:

- Independent testing of parsing and chunking behavior.
- Extensibility for additional document formats.
- Consistent embedding generation.
- Reliable document identity and duplicate prevention.
- Recoverable ingestion operations.
- Preserved source provenance.
- Compatibility with existing retrieval architecture.

This approach prioritizes correctness, maintainability, and
operational simplicity over premature optimization.

## Consequences

### Positive

- Documents can be repeatedly ingested without unnecessary
  duplication.
- Changed documents can be updated independently.
- Retrieved content can be associated with its original source.
- Additional parsers and chunking strategies can be introduced
  without redesigning the embedding or publication stages.
- Existing embedding and storage abstractions remain reusable.

### Negative

- The operator must keep the local manifest and its dedicated collection
  together across restarts. If either is lost, rebuild into a new pair.
- Retrieval must go through the manifest-backed path. This is not a
  corpus authorization layer.
- Delayed writes that apply after cleanup may leave unsearchable orphan
  points. Background garbage collection is not part of M5.
- Initial format support is limited to Markdown and plain text.
- Retrieval quality will depend partly on chunking configuration.

## Verification

Offline tests cover provenance, idempotency, and recovery from failed
embedding, partial writes, and failed cleanup. The maintainer reported
that the M5 live tests passed and accepted the milestone on 2026-12-19.
See the [retrieval engine guide](../../retrieval-engine/README.md) for the
lifecycle and restart checks.

## Related ADRs

- [ADR-0001: Use Qdrant](0001-use-qdrant.md)
- [ADR-0002: Python Reference Engine](0002-python-reference-engine.md)
- [ADR-0003: Separate Inference Services](0003-separate-inference-services.md)
- [ADR-0004: Explicit Agent Retrieval](0004-explicit-agent-retrieval.md)
