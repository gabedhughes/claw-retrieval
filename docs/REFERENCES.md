# Upstream documentation

Reference review: 2026-12-19. These links support the proposed design, not an executed compatibility test. Upstream documentation can change; pin actual versions and recheck the version-specific docs before each implementation milestone.

| Source | Design use |
| --- | --- |
| [Ollama API documentation — upstream repository](https://github.com/ollama/ollama/blob/main/docs/api.md#generate-embeddings) | Native embedding endpoint supports text/batches; disable silent truncation (`truncate: false`) and verify dimensions and model identity. |
| [Ollama model catalog — EmbeddingGemma 2 270M](https://ollama.com/library/embeddinggemma-2:270m) | Confirmed available text-model tag; verify actual local model digest and runtime behavior. No throughput or memory benchmarks performed. |
| [Ollama model catalog — original EmbeddingGemma](https://ollama.com/library/embeddinggemma) | Alternative baseline; not interchangeable with a different embedding model's index. |
| [Qdrant Query API](https://api.qdrant.tech/master/api-reference/search/query-points) | Filtered vector queries; later prefetch and multi-stage retrieval. Use stable release-specific docs during implementation. |
| [Qdrant filtering](https://qdrant.tech/documentation/search/filtering/) | Payload filters and indexes for corpus/revision policy. |
| [Qdrant hybrid queries](https://qdrant.tech/documentation/search/hybrid-queries/) | Future hybrid retrieval and rank-fusion research. |
| [OpenClaw building plugins / agent tools](https://docs.openclaw.ai/plugins/agent-tools) | Registration, manifest tool declaration, optional exposure and runtime-provided context. Verify the pinned SDK in M7; no speculative TypeScript code in the foundation. |
| [OpenClaw tools overview](https://docs.openclaw.ai/tools) | Tool policy and agent-facing exposure. |
| [Docker Compose GPU access](https://docs.docker.com/compose/how-tos/gpu-support/) | NVIDIA GPU reservation in Compose requires host prerequisites and GPU capability declarations. |
| [NVIDIA CUDA on WSL](https://docs.nvidia.com/cuda/wsl-user-guide/index.html) | Windows supplies the GPU driver; no Linux display driver should be installed in WSL. |
| [VS Code Container Tools](https://code.visualstudio.com/docs/containers/overview) | Container management from the development environment. |
| [Apache Software Foundation — Apache License 2.0](https://www.apache.org/licenses/LICENSE-2.0.html) | Proposed permissive license and authoritative text; pending maintainer approval. |

Additional implementation references to verify at the relevant milestone: FastAPI OpenAPI/schema generation, Python Qdrant SDK, model-specific prefix/tokenizer guidance, Qdrant snapshots and alias operations, and the installed OpenClaw SDK/version and authentication options.

Architecture, endpoints, benchmark methodology and resource budgets in this repository are original design proposals, not claims of upstream defaults or deployed behavior.
