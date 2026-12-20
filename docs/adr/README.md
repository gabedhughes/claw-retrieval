# Architecture decision records

This index records accepted architectural decisions and how they relate to the current milestones. Keep historical decisions intact; record a new ADR when a foundational decision changes. A new ADR should state the context, options, decision, rationale, and consequences, and link to any record it supersedes.

| Record | Decision | Status | Implementation |
| --- | --- | --- | --- |
| [0001](0001-use-qdrant.md) | Qdrant for persistent vector retrieval | Accepted | M3 adds compatible collection setup and record storage; M4 adds cosine nearest-neighbor search. |
| [0002](0002-python-reference-engine.md) | Python reference engine; Rust only after measurement | Accepted | M2–M4 implement and test the internal Python interfaces. The HTTP API is M6. |
| [0003](0003-separate-inference-services.md) | Separate inference and storage behind interfaces | Accepted | M2 uses Ollama through the embedding provider; M3 uses Qdrant through the repository; M4 composes both. |
| [0004](0004-explicit-agent-retrieval.md) | Thin explicit OpenClaw tool adapter | Accepted | The plugin is planned for M7; M4 provides the internal retriever, not the agent tool. |
| [0005](0005-document-ingestion-pipeline.md) | Document ingestion and revision publication | Accepted | M5 adds operator-controlled Text and Markdown ingestion with manifest-backed revision visibility. |

See the [retrieval engine guide](../../retrieval-engine/README.md) for M2–M5
usage, configuration, and validation, and the [roadmap](../ROADMAP.md) for
maintainer acceptance status.

## Decision boundaries

Implementation details such as exact version pins, API field names, container images, chunking parameters and token policy must be verified in the relevant milestone. Changes to foundational decisions require maintainer review; normal parameter tuning can be documented in the experiment or PR.
