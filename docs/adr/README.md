# Architecture decision records

These are proposals for maintainer review in the foundation PR. Mark them Accepted only after approval; mark rejected or superseded records rather than rewriting historical decisions. A new ADR should state the context, options, decision, rationale and consequences, plus a link to any record it supersedes.

| Record | Proposed decision | Status |
| --- | --- | --- |
| [0001](0001-use-qdrant.md) | Qdrant for persistent vector retrieval | Accepted |
| [0002](0002-python-reference-engine.md) | Python reference engine; Rust only after measurement | Accepted |
| [0003](0003-separate-inference-services.md) | Separate inference and storage behind interfaces | Accepted |
| [0004](0004-explicit-agent-retrieval.md) | Thin explicit OpenClaw tool adapter | Accepted |

## Decision boundaries

Implementation details such as exact version pins, API field names, container images, chunking parameters and token policy must be verified in the relevant milestone. Changes to foundational decisions require maintainer review; normal parameter tuning can be documented in the experiment or PR.
