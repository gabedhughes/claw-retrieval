# Architecture

This document describes the target architecture. The [retrieval engine guide](../retrieval-engine/README.md) documents the implemented Python interfaces, configuration, and tests.

## Implemented through M5

| Stage | Implemented behavior |
| --- | --- |
| M2 — Embeddings | The provider interface separates query and document encoding from Ollama. The adapter uses the configured EmbeddingGemma model, rejects silent truncation, and validates vector counts, dimensions, and values. |
| M3 — Vector storage | The Qdrant adapter initializes compatible cosine collections idempotently, rejects schema mismatches without modifying data, and waits for upserts and deletes to complete. |
| M4 — Dense retrieval | The retriever checks the query provider against the model descriptor supplied for the index, then searches one collection selected by trusted configuration. Results carry record IDs, raw cosine scores, and stored provenance metadata. Top-k defaults to 5; a minimum score is optional and disabled by default. |
| M5 — Document ingestion | An operator CLI indexes explicitly approved Text and Markdown sources. A local SQLite manifest binds one corpus and embedding descriptor to a dedicated collection and publishes complete revisions. M5 search applies an active-generation filter before ranking. |

The M4 baseline still uses pre-cut synthetic passages and an unfiltered
repository. For ingestion-managed collections, use the M5 manifest-backed
search view: staged and retired points must not reach retrieval. The
manifest is local to the operator and is not an authorization policy or
a service. Neither path sets a calibrated threshold or exposes an external
API. Keep the collection and embedding model stable while a retriever is
in use. For milestone acceptance status, see the [roadmap](ROADMAP.md).

## Context and goals

ClawRetrieval is an independent evidence service for AI agents. It does not own the assistant's personality, conversation history, model routing or final answer generation. OpenClaw retains its native conversational memory; ClawRetrieval indexes explicitly approved knowledge and serves source-linked evidence when requested.

The reference environment is a single Ubuntu WSL2 workstation with an RTX 5060 (assume 8 GB VRAM initially; verify hardware locally), Docker Engine, and existing GPU access. A hosted GPT model through OpenClaw may serve as the primary interaction agent if the installation and account support that authentication mode. This is optional and not part of the retrieval contract. Retrieved text sent to a hosted model leaves the local system.

The architecture should extend to separately hosted Linux services without redesigning the agent tool or knowledge format.

## Logical architecture and trust boundaries

```mermaid
flowchart TB
    U["Maintainer / user"] --> A["OpenClaw (primary assistant)"]
    A -. "optional hosted inference: selected context leaves host" .-> C["External model provider"]
    subgraph local["Local trusted development environment"]
        A --> T["TypeScript retrieval adapter"]
        T -->|"authenticated HTTP / JSON"| R["Python retrieval API"]
        D["Approved source files (read-only mount)"] --> I["Python ingestion worker"]
        I --> E["Ollama (embedding inference)"]
        I --> Q["Qdrant (persistent passage index)"]
        R --> E
        R --> Q
    end
```

The plugin, retrieval API and ingestion worker are distinct logical components; initial development does not require separate containers for every Python module. Ingestion gets restricted write access; querying gets read access. Only the plugin-facing retrieval API is a client-facing interface. Neither Qdrant nor Ollama is exposed directly to agents or the public network.

## Component boundaries

| Component | Responsibility | Explicitly not responsible for |
| --- | --- | --- |
| OpenClaw | Conversation, intent, agent routing, tool calls and answer synthesis | Vector storage or ingestion |
| TypeScript plugin | Tool schemas, trusted request mapping, bounded HTTP client, evidence formatting | Ranking, Qdrant credentials, embedding generation |
| Retrieval API | Validation, authorization, query orchestration, ranking, result packing, error mapping | Final answer generation or source mutation |
| Embedding provider | Document/query encoding, output validation, model identity | Storage, authentication to users |
| Vector repository | Collection validation, index upsert, filtered query, deletion primitives | Agent prompts or permissions decisions |
| Ingestion worker | Approved inputs, parsing, chunking, revisions and index lifecycle | Arbitrarily crawling the host filesystem |
| Qdrant | Persistent vectors, payloads, similarity and filtering | Access policy decisions originating from LLMs |
| Original corpus | Canonical source bytes, independent retention policy and backup | Vector calculation |
| Evaluation | Reproducible fixtures, retrieval metrics and latency tests | Production source data |

## Proposed physical deployment

| Service | Initial deployment | Local access |
| --- | --- | --- |
| OpenClaw | Native WSL, added at M7 | Its separately configured loopback gateway |
| Ollama | GPU-enabled Docker container | TCP 11434, loopback if publishing |
| Qdrant | Docker container, named volume | TCP 6333 REST; 6334 gRPC optional, private |
| Retrieval API | WSL Python process first; container after contract stabilizes | TCP 8080, loopback |
| Ingestion | Local CLI/worker, no public port | Read-only approved source directory; scoped index write access |

Within Compose, clients use internal service names; a container must not resolve another container via its own localhost. Publish only ports required by local processes and bind them to loopback. GPU support is needed for Ollama; Qdrant does not need GPU access. Pin tested dependency versions, image tags/digests and model digests in the infrastructure milestone. Do not invent pin values in the documentation PR.

For future deployment, put agent, inference, database and storage services on separately controlled interfaces or networks. Use authenticated and encrypted transport across machines. Keep the API contract unchanged when moving hosts or switching from Ollama to another embedding server.

## Data flow

### Index

1. The operator selects an approved file; compute source identity, content hash and revision.
2. Parse structure, split into bounded passages, preserve headings and locators. Start with Markdown and plain text; introduce PDF extraction as an explicitly reviewed expansion.
3. Generate document embeddings via the provider using the documented model-specific input format. Reject empty, nonfinite or inconsistent-dimensional vectors, and prevent silent truncation.
4. Upsert points with metadata into a versioned Qdrant collection. Reingesting the identical revision is idempotent.
5. Publish a revision only after successful indexing. Search must never expose mixed partial revisions. The MVP may use a serialized ingestion and search window plus a staging collection and alias switch; do not assume independent upserts are atomic across documents.
6. Retain or delete outdated indexes according to explicit policy. Preserve canonical source bytes independently from derived indexes.

### Retrieve

1. The client requests evidence via an explicit search tool.
2. The service authenticates the caller, validates query/limits, and determines the authorized corpus from policy, not untrusted parameters.
3. The embedding module encodes the query with the same model identity and compatible format as the indexed collection.
4. Qdrant retrieves bounded nearest-neighbor candidates using cosine similarity and applicable filters.
5. The engine selects relevant passages, de-duplicates, attaches provenance and enforces an evidence budget. Do not treat a raw similarity score as calibrated confidence.
6. The adapter returns evidence to the agent, which cites the relevant sources and identifies missing or conflicting information.

Search, storage and model execution remain independently measurable.

## Proposed internal interfaces

The entries below describe the target interfaces. For the implemented M2–M5
interfaces, see the [retrieval engine guide](../retrieval-engine/README.md).
M5 supports active-generation filtering and operator-controlled deletion
for ingestion-managed collections, not the general authorization filter
or scoped revision-deletion interface proposed below.

- **EmbeddingProvider:** encode_documents(inputs), encode_query(query), describe_model(). The descriptor includes model name, tested digest, dimensions and encoding/prefix configuration.
- **VectorRepository:** validate_collection(descriptor), upsert_passages(batch), query(vector, mandatory_filter, limit), delete_revision(scope). Deletion is administrative, never an agent tool in MVP.
- **DocumentParser:** parse(source) -> structured sections and provenance.
- **Chunker:** split(sections, policy) -> deterministic bounded passages.
- **Retriever:** search(request, trusted_principal) -> ordered EvidenceResult with bounded context.

All networked modules use explicit connect/read timeouts, cancellation where available, and bounded retries for transient operations where safe. Retries must not repeat non-idempotent changes. Fail closed if identity, model compatibility or authorization is uncertain.

## Proposed API contract

The HTTP/JSON contract is independent of Python and Rust implementations. Formal OpenAPI schemas and validation tests belong to M6; the following schema sketch is not executable.

| Method | Route | Semantics |
| --- | --- | --- |
| GET | /healthz | Process liveness; no dependency details or sensitive data |
| GET | /readyz | Essential dependency and model/index compatibility readiness |
| POST | /v1/search | Authenticated explicit retrieval; no mutation |

Ingestion is operator-controlled CLI/worker in MVP. Direct document read, expansion and catalog endpoints are deferred until authorization and revision lookup are designed.

Example request (proposed):
```json
{
  "query": "Which routing protocol connects the two buildings?",
  "limit": 5,
  "max_evidence_tokens": 2048
}
```

Example response (synthetic evidence, not generated by a running service):
```json
{
  "retrieval_id": "example-search-001",
  "results": [
    {
      "citation_id": "example-doc-42",
      "document_id": "sample-network-design",
      "revision_id": "example-revision-hash",
      "passage_id": "sample-routing-01",
      "title": "Example network design",
      "section_path": ["Routing", "Inter-building"],
      "locator": {"kind": "markdown_heading", "value": "inter-building"},
      "source_ref": "fixture:network-design.md",
      "text": "The lab uses OSPF for inter-building routing.",
      "score": 0.81
    }
  ],
  "evidence_tokens_estimated": 74,
  "truncated": false
}
```

Do not expose raw host paths or restricted metadata. Citation IDs must be resolvable to the exact source revision and passage independently of transient search ranking. Unmatched requests return an empty results array, not a fabricated passage. Backend failures must not be reported as no matches.

Proposed status mapping: 400/422 invalid request, 401 missing/invalid credential, 403 unauthorized, 429 throttled, 503 unavailable dependency, 504 timeout. Give callers a safe machine-readable error code and request ID without stack traces. Enforce server-side limits; initial candidate maximum 20 returned passages and 8192 estimated evidence tokens, configurable downward and validated against the client context. The requested budget is a ceiling, including formatting and metadata. An exact generation-model tokenizer and dynamic available-context support are later work.

## Storage and provenance

Each point represents one passage of one document revision. Required logical fields:

| Field | Purpose |
| --- | --- |
| document_id, revision_id, passage_id | Stable identity, content-based revision, deterministic passage key |
| title, section_path, locator | Human-readable citation and source position |
| source_ref | Opaque, authorized reference into original corpus |
| text | Exact searchable extracted evidence |
| corpus_id | Server-assigned data scope |
| chunk_index, chunking_version | Repeatable ordering and processing identity |
| embedding_identity | Model digest, dimensions and encoding version; also tracked at collection level |

Use UUID-compatible or integer IDs for Qdrant points, e.g. deterministic UUID derived from normalized document identity, revision and chunk identity. Do not use arbitrary strings as point IDs. Index payload fields used in filtering. Preserve table/heading associations when supporting rich files.

One collection generation contains one compatible embedding configuration. Start with a named development collection and measured dimension from the actual API. Validate the installed model and output size rather than hard-coding a guessed dimension. When the model or embedding format changes, build a new collection from the sources, validate retrieval quality, switch only after acceptance and retain a rollback strategy. Vectors from incompatible models cannot be mixed.

## OpenClaw adapter

The MVP uses explicit, read-only `knowledge_search`. Register with the installed version's documented SDK and declare the tool in the plugin manifest. Use OpenClaw's tool policy to limit exposure. Plugin credentials are operator-managed; do not use model-supplied identity as authority. Only an approved primary agent gets access in the first demonstration.

Later `knowledge_read`, `knowledge_expand`, `knowledge_catalog` and related tools can progressively retrieve context. Explicit retrieval first makes latency, evidence budgets and security behavior easier to observe. No automatic context injection, vector-store replacement for native memory or OpenClaw deep lifecycle hooks in MVP.

## Performance and reliability

Capture embedding, index and packing latency separately. Define health and readiness, bounded timeouts, errors, retry behavior and resource limits early. Benchmark cold and warm execution separately, and report concurrency and model residency conditions. Use synthetic/public fixtures, not confidential files. No target performance numbers are claimed yet.

## Evolution

- Add lexical/sparse retrieval and RRF after the dense baseline is evaluated.
- Add cross-encoder reranking and parent-child expansion, one measured change at a time.
- Add independently scoped agent identities, document-level controls and read/expand APIs before sharing private corpora across agents.
- Extend to automated ingestion and multimodal inputs only after source fidelity and supported modality APIs are verified.
- Evaluate Rust as a second implementation against the same API, tests and corpus. Do not rewrite solely because Qdrant is written in Rust.
- Migrate services to independently scalable Linux hosts, keeping storage, inference and orchestration separate.

See [roadmap](ROADMAP.md), [security](SECURITY.md), and [decision records](adr/README.md).
