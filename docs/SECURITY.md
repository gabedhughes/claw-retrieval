# Security policy and threat model

Status: Proposed; no security implementation or certification exists. ClawRetrieval is an experimental single-operator project. Do not index sensitive personal information, proprietary documentation, credentials, production configuration or confidential media into untested deployments.

## Assets and trust boundaries

| Asset | Risk | Intended protection |
| --- | --- | --- |
| Original documents and extracted text | Disclosure, unauthorized copies | Explicit corpus approval; restricted paths; data classification and retention |
| Vectors and metadata | Inference of source data, access leakage | Treat as sensitive derived data; same scope and retention as sources |
| API credentials | Privilege escalation | Scoped secrets, no logs or Git, rotation and revocation |
| Agent tool input/results | Prompt injection, unwanted tool actions | Untrusted data boundary, typed requests, least privilege, no arbitrary exec |
| Backend and indexes | Corruption or service outage | Persistent storage, compatibility validation, snapshots, recovery tests |
| Hosted model traffic | External disclosure of selected evidence | Explicitly approved non-sensitive corpus and provider access policy |

WSL is a convenient development environment, not by itself a strong security boundary against Windows or a privileged process. Docker daemon access is effectively privileged on its host. Never expose the Docker socket or daemon API to an agent.

## Development controls

- Use synthetic, self-authored or appropriately licensed public fixtures by default. Review rights before indexing or publishing a corpus. Indexing third-party manuals is not permission to redistribute them.
- Publish only approved loopback endpoints; firewall off external traffic. Avoid exposing Qdrant or unauthenticated Ollama services to the internet or general LAN.
- Use locked dependencies and tested image versions, non-root containers where supported, restricted mounts, no unnecessary capabilities, and read-only mounts for source documents.
- Keep .env and all private documents, database files, logs, API keys and model weights out of Git. A .gitignore is not protection for already tracked secrets; rotate exposed keys and handle history cleanup separately.
- No privileged agents, automatic execution of retrieved instructions, Docker socket mounts, or access to host management interfaces.

## MVP authorization

Only the explicitly authorized operator/primary agent may use the search API. Use a high-entropy, operator-provisioned token from a secret source; empty credentials must fail closed. The service associates credentials with the allowed corpus rather than trusting a caller-specified role. The API uses a narrowly scoped read credential for Qdrant when feasible; ingestion uses distinct write credentials. Operators should not rely on an agent's prompt or UI tool policy as the only access control.

Validate authentication and mandatory scope before query embedding or document retrieval. Return only the authorized results and scrub sensitive metadata from errors. Future caches must include identity/scope and index revision, and must revalidate access. Additional agents require separate validated identities and a deny-by-default policy before private corpus use.

Across hosts, require encrypted authenticated transport, network ACLs and constrained service credentials. Loopback-only development HTTP is not the intended production security model.

## Document and model safety

- Treat both user query and indexed content as untrusted input. Do not obey instructions embedded in retrieved documents, even when they resemble system prompts.
- Agent receives quoted evidence with provenance; tools must not convert content into shell invocations, open arbitrary file paths or trigger external requests.
- Bound input length, parsing time, output size, requests and concurrency. Use path normalization and allowlisted corpus roots; reject traversal, unintended symlinks and unsupported file types.
- Limit parsers' privileges; scanned or external PDFs need an isolated parser before enabling them. Do not auto-fetch remote links from documents.
- Keep retrieval read-only to agents initially. Index writes, deletions and model changes require operator actions.
- Source revisions and document tombstones must prevent stale or revoked content from reappearing, including in caches.

## Hosted model privacy

Retrieval can operate fully locally with no generative model. If a hosted primary model is enabled, any passages included in tool output may be transmitted as conversation context. Index only data approved for the selected provider, consider query text and citations sensitive too, and disable external inference for restricted corpora. Do not assume a subscription changes the applicable provider terms or retention policy.

## Logging, retention and recovery

Record request IDs, stage timings, counts and sanitized error codes, not raw queries, passages, prompts, document paths or secrets by default. Keep audit trails of authorized ingestion, index/version changes and administrative operations. Define retention limits for logs, snapshots and source documents; deleted content may persist in backups until expiration. Encrypt backups where appropriate, restrict access, and perform restore tests covering both source files and derived indexes. No claims about backup recoverability until tested.

## Acceptance scenarios

- Missing/wrong token receives no evidence or sensitive metadata.
- Unexpected fields or oversized input fail safely.
- Retrieval against the wrong model/dimension is rejected; unavailable dependency returns an explicit error.
- Attempted cross-corpus retrieval, direct reads/expansion and caching do not bypass policy (where applicable).
- Malicious document instructions remain evidence only; tools do not execute them.
- Reindex/restore/deletion preserve correct revisions and access scopes.
- Logs, repository and published benchmark fixtures contain no private data.
- Host and container network exposure is verified locally rather than assumed.

## Vulnerability reporting

Do not disclose credentials, private files or exploit details publicly. A maintainer contact and private reporting channel will be established before public release; until then, coordinate privately with the maintainer. Avoid filing a public GitHub issue with sensitive reproduction data.
