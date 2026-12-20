# Python retrieval engine

## M2: Text embedding provider

The embedding provider is synchronous and uses only the standard library.
Use Python 3.11 or newer for the M2 tests. The full test suite also needs
the M3 dependencies described below. Run the examples and tests from the
repository root.

## Contract

Depend on [`EmbeddingProvider`](claw_retrieval/embeddings.py), not the Ollama
adapter, in callers:

| Method | Result |
| --- | --- |
| `encode_query(query)` | One immutable vector of finite floats. |
| `encode_documents(inputs)` | One immutable vector per document, in input order, returned together or not at all. Pass a one-item sequence for one document. |
| `describe_model()` | Model name, installed digest, verified output dimensions, and the exact query and document prefixes. |

Pass raw text, not pre-prefixed text. For the M1 model
`embeddinggemma-2:270m`, the [Ollama adapter](claw_retrieval/ollama.py) uses
Google's search-query prompt and untitled-document prompt. It preserves
the supplied text after the prefix. It checks the model name and requires
the expected vector count and dimension on every response. The default
768 dimensions reflect the published model specification; the live test
checks the actual response. `describe_model()` reads the installed digest
from `/api/tags` and checks the dimension with a synthetic query. Ollama
does not report the digest in embedding responses, so keep the installed
model tag stable during an indexing/querying run and compare the descriptor
when changing deployments.

The adapter rejects blank text, batches outside 1–32 documents, and
inputs over 32 KiB of UTF-8 per text after prefixing. The byte limit is
not a token estimate. Every POST to `/api/embed` sends `truncate: false`
so Ollama also rejects text that does not fit its actual token budget.
The adapter does not split, retry, or return partial batches.

| Exception (all derive from `EmbeddingProviderError`) | Meaning |
| --- | --- |
| `EmbeddingConfigurationError` | Invalid URL, model setting, dimension, or timeout. |
| `EmbeddingInputError` | Input fails local validation or Ollama rejects it with HTTP 400 or 413. |
| `EmbeddingTimeoutError` | Reports the connect, write, or read phase, configured timeout, and endpoint; the underlying timeout is preserved as the cause. |
| `EmbeddingUnavailableError` | Transport failure, another non-success status, or model not installed. |
| `EmbeddingResponseError` | Invalid, oversized, or incompatible JSON response. |

## Configuration

Configure the backend explicitly at construction. The adapter does not
read environment variables or the Compose environment file itself. This
example uses the two existing M1 environment variable names if exported:

```bash
PYTHONPATH=retrieval-engine python3 - <<'PY'
import os

from claw_retrieval.embeddings import EmbeddingProvider
from claw_retrieval.ollama import DEFAULT_BASE_URL, DEFAULT_MODEL, OllamaEmbeddingProvider

provider: EmbeddingProvider = OllamaEmbeddingProvider(
    base_url=os.environ.get("OLLAMA_BASE_URL", DEFAULT_BASE_URL),
    model=os.environ.get("EMBEDDING_MODEL", DEFAULT_MODEL),
    connect_timeout=5.0,
    read_timeout=60.0,
    expected_dimensions=768,
)
print(provider.describe_model())
PY
```

The defaults target the M1 loopback endpoint and use separate 5-second
connection and 60-second read timeouts. Increase `read_timeout` if cold
model loading takes longer; this does not extend `connect_timeout`.
The adapter applies the read timeout to socket I/O after connecting,
including waiting for response headers. It is not a total request deadline.
`expected_dimensions` validates the response; it does not request
resized vectors. The model setting selects an installed tag; it does not
switch the prompt format or pull weights.

## Tests and maintainer acceptance

Run the offline suite (three live checks skip by default):

```bash
PYTHONPATH=retrieval-engine python3 -m unittest discover -s tests -p 'test_ollama*.py' -v
```

With Ollama already running and the M1 model already installed (see the
[deployment guide](../deployment/README.md)), opt in to the live tests.
The tests use a 5-second connection timeout and a 120-second read timeout
by default to allow for cold model loading without a warm-up step.
Override either value in seconds with `OLLAMA_CONNECT_TIMEOUT` or
`OLLAMA_READ_TIMEOUT` when running the tests:

```bash
CLAW_RUN_OLLAMA_INTEGRATION=1 PYTHONPATH=retrieval-engine \
  python3 -m unittest discover -s tests -p test_ollama_live.py -v
docker compose --env-file .env -f deployment/compose.yaml exec -T ollama ollama ps
```

Expect three passing tests: a query and two document vectors each have
768 finite values, over-context input is rejected by Ollama, and a
missing model reports unavailability. Record the printed model digest
and check the `PROCESSOR` column while the model is still loaded to
observe GPU/CPU placement. Connection and I/O timeouts are tested with
mocks; the live suite does not modify services or inject a network fault.

References: [Ollama embedding endpoint](https://docs.ollama.com/api/embed),
[Ollama model list](https://docs.ollama.com/api/tags), and
[Google's EmbeddingGemma 2 model card](https://ai.google.dev/gemma/docs/embeddinggemma/model_card_2).

## M3: Vector repository

Use the backend-neutral [`VectorRepository`](claw_retrieval/vector_repository.py)
for storing precomputed vectors. The [Qdrant adapter](claw_retrieval/qdrant_repository.py)
uses the official SDK over REST and does not call the embedding provider.
M3 covers record storage and lifecycle; M4 adds the read-only similarity
search described below.

| Operation | Behavior |
| --- | --- |
| `initialize_collection()` | Create if missing, otherwise validate without changing it. Return `True` only if this call created it. |
| `validate_collection()` | Require one unnamed dense float32 cosine vector of the configured dimension, with no sparse or multivector schema. |
| `upsert(record)`, `upsert_batch(records)` | Insert or replace a record by stable ID, including its metadata. Validate the entire batch first. Return only after Qdrant reports completion. |
| `get(id)` | Return the stored vector and metadata, or `None` for a missing ID. Backend failures raise an exception, not `None`. |
| `delete(id)` | Delete only the specified ID. Wait for completion; a missing ID is a no-op. |

Record IDs are unsigned 64-bit integers or UUID strings. Each batch accepts
1–128 distinct IDs, and each metadata object is limited to 64 KiB of JSON.
Vectors must contain finite float32-compatible values and match the expected
dimension. Qdrant normalizes cosine vectors on upload, so the vector read
from storage can differ from the original by normalization and float32
rounding. JSON metadata is not normalized.

The repository checks the collection before record operations. It never
deletes or alters a mismatched collection. Use a different versioned
collection when changing vector dimensions or embedding identity; M3
checks storage schema, not the model identity of a vector. The repository
does not retry mutations after a timeout; the server may still apply them.
Check the affected IDs before deciding whether to retry.

| Exception | Meaning |
| --- | --- |
| `RepositoryConfigurationError` | Invalid endpoint, key, collection name, dimension, or timeout. |
| `RepositoryInputError` | Invalid ID, vector, metadata, or batch. |
| `CollectionSchemaError` | Existing collection has an incompatible schema. |
| `RepositoryTimeoutError` | Request timed out or a write did not report completion. |
| `RepositoryBackendError` | Backend or response failure. Messages omit raw server bodies and credentials. |

### Installation and configuration

The direct dependency pins are in [requirements.txt](requirements.txt),
with a resolved [Python 3.14 lock](requirements-py314.lock) for the local
Linux environment. The M1 image digest is the index digest published for
[Qdrant v1.20.4](https://hub.docker.com/layers/qdrant/qdrant/v1.20.4/images/sha256-4868e8a12c0bd99dff4bf3f532ae52b5137f9a905901f50b5de15b3b9c8cfa82).
The pinned SDK, `qdrant-client==1.20.1`, is on the same minor release line.
To install with that interpreter:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r retrieval-engine/requirements-py314.lock
```

The repository takes explicit constructor arguments. A caller can reuse
the settings in [the environment template](../.env.example):

| Environment variable | Value |
| --- | --- |
| `QDRANT_URL` | M1 REST endpoint, normally `http://127.0.0.1:6333`. Use HTTPS for remote access. |
| `QDRANT_API_KEY` | Required; supply the M1 key from the operator's environment or secret source. |
| `QDRANT_COLLECTION` | Operator-selected, versioned collection name. Live tests ignore it. |
| `QDRANT_TIMEOUT` | Positive number of seconds; the examples and repository default to 5. This bounds individual SDK requests, not a multi-request repository operation. |

For M1, export the key in your current Bash session without putting it in
shell history. Use a synthetic collection for the first example:

```bash
read -r -s -p 'M1 Qdrant API key: ' QDRANT_API_KEY
printf '\n'
export QDRANT_API_KEY
PYTHONPATH=retrieval-engine .venv/bin/python - <<'PY'
import os
from uuid import uuid4
from claw_retrieval.qdrant_repository import QdrantVectorRepository
from claw_retrieval.vector_repository import VectorRecord

name = f"claw_m3_manual_{uuid4().hex}"
repo = QdrantVectorRepository(
    url=os.environ.get("QDRANT_URL", "http://127.0.0.1:6333"),
    api_key=os.environ["QDRANT_API_KEY"],
    collection=name,
    dimensions=2,
    timeout=int(os.environ.get("QDRANT_TIMEOUT", "5")),
)
try:
    if not repo.initialize_collection():
        raise RuntimeError("Expected to create a new fixture collection")
    repo.upsert(VectorRecord(1, (1.0, 0.0), {"fixture": True}))
    print(name, repo.get(1))
finally:
    repo.close()
PY
```

Expect one synthetic record and note the generated collection name for the
restart check. In an application, pass the configured collection and the
expected vector dimension. Close the adapter when done.

### Tests and maintainer acceptance

```bash
PYTHONPATH=retrieval-engine .venv/bin/python -m unittest discover -s tests -v
CLAW_RUN_QDRANT_INTEGRATION=1 PYTHONPATH=retrieval-engine \
  .venv/bin/python -m unittest discover -s tests -p test_qdrant_live.py -v
```

The first command runs offline tests without a service by default. With the M1 service
already running and the API key exported, the second command prints the
server and SDK versions and checks that their major versions match and
their minor versions differ by at most one (the
[SDK compatibility rule](https://github.com/qdrant/qdrant-client/blob/v1.20.1/qdrant_client/common/version_check.py)).
It also checks collection initialization, immediate reads, batch replay,
metadata, incompatible dimension rejection, and deletion. The test can
only clean up the randomly named collection it created; it never uses the
configured application collection. The exact record count must remain
two after replay and after the incompatible initialization attempt.

For a guided persistence check, enable the interactive test:

```bash
CLAW_RUN_QDRANT_INTEGRATION=1 CLAW_QDRANT_MANUAL_RESTART=1 PYTHONPATH=retrieval-engine \
  .venv/bin/python -m unittest discover -s tests -p test_qdrant_live.py -v \
  -k test_persists_across_operator_restart
```

When the test pauses, run these commands in another terminal from the
repository root. Do not remove the volume:

```bash
docker compose --env-file .env -f deployment/compose.yaml restart qdrant
curl --fail --max-time 5 http://127.0.0.1:6333/readyz
```

Once readiness succeeds, press Enter in the test terminal. Expect one
passing test: a new repository client reads the exact vector and metadata
written before restart, and teardown deletes the fixture collection and
checks that it no longer exists.

To check persistence and service loss, use the generated fixture name from
the usage example. Stop only Qdrant using the
[M1 Compose setup](../deployment/README.md):

```bash
docker compose --env-file .env -f deployment/compose.yaml stop qdrant
```

Export the generated name as `M3_FIXTURE_COLLECTION` and run the check
below. While stopped, expect `RepositoryBackendError` (connection
refused) or `RepositoryTimeoutError`, not `None`. Start Qdrant without
removing its volume, wait for readiness, and repeat the same read.

```bash
export M3_FIXTURE_COLLECTION=claw_m3_manual_REPLACE_WITH_GENERATED_SUFFIX
PYTHONPATH=retrieval-engine .venv/bin/python - <<'PY'
import os
from claw_retrieval.qdrant_repository import QdrantVectorRepository

repo = QdrantVectorRepository(
    url=os.environ.get("QDRANT_URL", "http://127.0.0.1:6333"),
    api_key=os.environ["QDRANT_API_KEY"],
    collection=os.environ["M3_FIXTURE_COLLECTION"],
    dimensions=2,
    timeout=int(os.environ.get("QDRANT_TIMEOUT", "5")),
)
try:
    print(repo.get(1))
finally:
    repo.close()
PY
```

```bash
docker compose --env-file .env -f deployment/compose.yaml start qdrant
curl --fail --max-time 5 http://127.0.0.1:6333/readyz
```

After readiness and a repeated read, expect the same vector and
`{"fixture": True}` metadata. Remove only your generated manual fixture
collection when finished; the repository has no collection deletion API.
Keep the root `.env` ignored and untracked. Do not print the resolved
Compose environment or enable shell tracing while handling the API key.
Unset `QDRANT_API_KEY` in the shell when no longer needed.

## M4: Dense retrieval

Inject an [embedding provider](claw_retrieval/embeddings.py) and a
[vector repository](claw_retrieval/vector_repository.py) into
[`DenseRetriever`](claw_retrieval/retrieval.py). Supply the model descriptor
captured when the selected collection was populated, not one freshly read
from the query provider for an existing index:

```python
retriever = DenseRetriever(provider, repository, indexed_model=indexed_model)
matches = retriever.search("Which protocol shares routing information?", top_k=5)
```

Startup checks the model name, digest, dimensions, and both encoding
prefixes. The index producer must store and supply that descriptor;
M4 does not persist it in Qdrant or detect later model-tag changes.
Treat the tag and collection as stable for the lifetime of the retriever.
Do not mix corpora or trust a query to select the collection. This
milestone has no metadata filters or multi-corpus authorization.

Each read-only search returns ranked `VectorMatch` values with record ID,
raw cosine similarity, and the original metadata. Scores are **not**
confidence probabilities. The default `top_k` is 5 (allowed range: 1–20).
An optional `min_score` from −1 to 1 keeps scores at or above that cutoff;
it is disabled by default. There is no calibrated production cutoff.
Queries must be nonblank UTF-8 text at most 32 KiB; the model may have a
smaller token budget. Invalid input, mismatched models, embedding failures,
and storage failures raise separate `RetrievalError` subtypes. An empty
index or a threshold that removes all matches returns an empty tuple.

### Baseline acceptance

Run the mocked and deterministic local tests from the repository root:

```bash
PYTHONPATH=retrieval-engine .venv/bin/python -m unittest discover -s tests -p test_retrieval.py -v
```

With M1 already running, the M2 model installed, and `QDRANT_API_KEY`
exported as described above, run the opt-in baseline:

```bash
CLAW_RUN_RETRIEVAL_INTEGRATION=1 PYTHONPATH=retrieval-engine \
  .venv/bin/python -m unittest discover -s tests -p test_retrieval_live.py -v
```

The baseline creates and removes its own randomly named collection. It
uses [synthetic fixtures](../evaluation/m4_fixtures.json) with fixed
passage IDs, source locators, and relevance labels. Expect the relevant
passage in the top two for each of four paraphrases (Recall@2 of 1.0),
preserved provenance, no results from the empty collection, and no
results for the unanswerable fixture at the explicit 1.0 cutoff. That
cutoff exercises the no-evidence path, not a production relevance policy.

The report includes the fixture version, installed model digest, Qdrant
version, macro Recall@2, MRR@2, and p50/p95 end-to-end query latency in
milliseconds. MRR@2 counts a miss as zero. Timings are warm because the
model was already used to build the fixture collection. Four queries
give a smoke baseline, not a stable latency benchmark or a tuned cutoff.
