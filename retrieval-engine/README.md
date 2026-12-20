# M2: Text embedding provider

The provider is a synchronous Python interface with no third-party
dependencies. Use Python 3.11 or newer to run the test suite. Run the
examples and test commands below from the repository root.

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
PYTHONPATH=retrieval-engine python3 -m unittest discover -s tests -v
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
