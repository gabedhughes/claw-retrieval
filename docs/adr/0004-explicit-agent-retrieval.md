# ADR-0004: Expose explicit evidence retrieval through a thin agent adapter

**Status:** Accepted
Date accepted: 2026-12-19

## Context

OpenClaw is the initial consumer. We want one primary, user-facing agent with the option of later specialist agents, while keeping knowledge independent of OpenClaw's native memory and of any underlying generative model.

## Decision

Expose a small, authenticated HTTP/JSON search contract. Implement a TypeScript OpenClaw plugin offering an explicit read-only `knowledge_search` tool in M7. The agent calls it deliberately and receives bounded evidence with citations.

Keep embedding, authorization, ranking, provenance and storage access in the retrieval service, not the agent adapter. Register the tool using the installed SDK and manifest contracts verified at implementation time. Prefer an optional tool that the operator explicitly enables.

## Alternatives considered

- Patch or replace OpenClaw's built-in memory implementation: deeper automatic recall but tighter coupling to internal lifecycle and compatibility changes.
- Let the agent query Qdrant directly: fewer components but exposes low-level database operations and storage credentials.
- Pre-generation automatic retrieval: possible smoother recall but harder to control context, relevance, privacy and latency.
- Standalone explicit tool: simple to test, observable, and reusable by alternative clients.

## Rationale

A stable contract gives a clean integration boundary and allows testing retrieval without a generative model. Explicit calls isolate quality and latency problems; source citations survive delegation and synthesis. A future client, MCP adapter or Rust engine can reuse the same API.

## Consequences

The assistant must learn when to search, and may miss relevant knowledge. Revisit adaptive retrieval only after the explicit baseline and authorization are tested. The primary agent is the only authorized agent in the first demonstration, with non-sensitive fixtures. Future agents must be independently scoped by trusted identities; never trust an LLM-generated role.

## Verification

M6 validates service authentication and HTTP behavior independently. M7 verifies actual tool availability, search output, error handling and evidence fidelity against a pinned OpenClaw release. No plugin compatibility is claimed until then.


## Decision history

### 2026-12-19 — Accepted

Approved by: Gabe

Explicit retrieval allows us to independently observe when the agent requests documents, what query it generates, which passages are retrieved, how long retrieval takes, whether retrieved evidence actually impoves the output, and whether the agent is correctly citing its sources. The main trade-off is that the agent could fail to retrieve relevent information when it does exist, but this could be addressed later with automatic retrieval once explicit retrival is confirmed to be reliable. 