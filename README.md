# ClawRetrieval

A modular, local-first document retrieval service for AI agents.

**Status:** Milestones through M5 are complete. M1 provides the local Ollama and Qdrant Compose stack. M2–M4 provide a Python embedding adapter, persistent vector storage, and read-only dense retrieval with a synthetic evaluation fixture. M5 adds operator-controlled Text and Markdown ingestion with revision management. The HTTP API and OpenClaw plugin are later milestones. No production security guarantees.

ClawRetrieval is an infrastructure engineering project that explores how an assistant can retrieve reliable, source-linked knowledge from a private document corpus without coupling its knowledge base to a single language model or agent framework.

## Goals

- Index documents through a replaceable embedding provider and persistent Qdrant storage.
- Retrieve relevant passages with verifiable document locations and revision identifiers.
- Deliver evidence through a language-neutral HTTP API and an optional OpenClaw adapter.
- Build and test modules independently, using repeatable containerized dependencies.
- Measure retrieval quality, latency, resource use and failure behavior before optimizing.

## Proposed architecture

```mermaid
flowchart LR
    A["OpenClaw"] --> P["OpenClaw tool plugin (TypeScript)"]
    P --> R["Retrieval API (Python / FastAPI)"]
    X["Other authorized client"] --> R
    R --> E["Ollama / EmbeddingGemma"]
    R --> Q["Qdrant"]
    D["Approved source documents"] --> I["Ingestion worker (Python)"]
    I --> E
    I --> Q
```

The diagram shows the target architecture. M2–M5 run directly through Python interfaces; they do not expose the planned HTTP API or plugin. The embedding service is separate from the vector index, and dense search returns matching records and their provenance metadata, not generated answers.

| Layer | Proposed technology |
| --- | --- |
| Development | Ubuntu on WSL2, VS Code, Codex |
| Runtime | Docker Engine and Compose; NVIDIA Container Toolkit |
| Embeddings | Ollama, initially `embeddinggemma-2:270m` |
| Index | Qdrant |
| Reference engine and ingestion | Python, FastAPI, Pydantic |
| Agent adapter | TypeScript, OpenClaw Plugin SDK |
| API contract | OpenAPI |
| Future comparison | Rust, using the same API contract and corpus |

## First release scope

The initial release is a text-only dense retrieval proof of concept. It will support approved document ingestion, repeatable indexing, source-linked search, explicit read-only agent retrieval, and basic tests and operational checks. A hosted primary model is optional; retrieval itself does not require a generative model.

Hybrid search, reranking, automatic prompt injection, multimodal embeddings, multi-agent production authorization, distributed serving and a Rust implementation are later experiments, not initial release requirements.

## Start here

1. Review [architecture](docs/ARCHITECTURE.md), [roadmap](docs/ROADMAP.md), and [security](docs/SECURITY.md).
2. Review the [architecture decisions](docs/adr/README.md) and [licensing notes](docs/LICENSING.md).
3. Follow the [contribution workflow](CONTRIBUTING.md). AI coding assistants should read [AGENTS.md](AGENTS.md) before work.
4. Follow the [M1 deployment guide](deployment/README.md) to start, validate, and stop the local Ollama and Qdrant stack.
5. Follow the [M2–M5 retrieval engine guide](retrieval-engine/README.md) for Python usage, ingestion, offline tests, and opt-in live acceptance.

## References

[Upstream documentation and verification notes](docs/REFERENCES.md)

## License

Copyright 2026 Gabriel Hughes

Licensed under the Apache License, Version 2.0 (the "License");
you may not use this file except in compliance with the License.
You may obtain a copy of the License at

    http://www.apache.org/licenses/LICENSE-2.0

Unless required by applicable law or agreed to in writing, software
distributed under the License is distributed on an "AS IS" BASIS,
WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
See the License for the specific language governing permissions and
limitations under the License.
