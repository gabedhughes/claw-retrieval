# ADR-0003: Separate embedding inference from retrieval and storage

**Status:** Accepted
Date accepted: 2026-12-19

## Context

Development uses a GPU-enabled WSL2 workstation. Future deployment may include several GPU servers and a separate agent control plane. The knowledge service must not be tied to one GPU, local model or hosted LLM.

## Decision

Run Ollama separately from the retrieval process and Qdrant. Initial text-embedding candidate: `embeddinggemma-2:270m`, verified in the official model catalog; record the actual platform build, tag/digest, query/document formatting and vector dimensions during M1/M2. If unsuitable, change the approved provider configuration and build a new index, documenting the reason.

Containerize infrastructure dependencies with Docker Compose; develop the Python and TypeScript modules directly in Ubuntu initially. Put service endpoints in config; never require the generative agent itself to host an embedding model.

## Alternatives considered

- In-process embedding library: low communication overhead but ties inference libraries and GPU resources to each retrieval process.
- One monolithic application/container: simplest deployment at small scale, but couples database, GPU inference, and orchestration upgrades.
- Separate services: clear resource and operational boundaries with independently replaceable endpoints.

## Rationale

The development machine can dedicate GPU capacity to embeddings and later reranking while the primary agent optionally uses hosted inference. Later deployment can move the embedding service to a utility GPU and scale generation elsewhere without changing the retrieval tool contract.

## Consequences

Network timeouts, health checks, model readiness and API compatibility need explicit handling. Additional services imply operational overhead; avoid needless microservices for every module. A hosted primary model can receive retrieved evidence, so local storage alone does not guarantee data privacy. All model formats and third-party model terms must be verified; project licensing does not relicense them.

## Verification

M1 records service and model pins and tests GPU access; M2 confirms real output shape, query/document formatting and nontruncating behavior. Any model change triggers a new index and measured migration.


## Decision history

### 2026-12-19 — Accepted

Approved by: Gabe

Seperating data retrieval from inference will allow for the flexibility to replace EmbeddingGemma or Ollama entirely in the future without re-designing the entire retreival engine from scratch. The trade-off is the additional complexity that comes from introducing network communication, service dependences, and potential connectivity failures. 

In exchange, we gain:
- Workload isolation.
- Independent hardware allocation.
- Replaceable inference providers.
- Independent upgrades.
- Deployment portability.
- More useful failure isolation.