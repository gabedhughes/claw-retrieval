"""Opt-in checks against the running M1 Ollama service."""

import math
import os
import unittest

from claw_retrieval.embeddings import EmbeddingInputError, EmbeddingUnavailableError
from claw_retrieval.ollama import DEFAULT_BASE_URL, DEFAULT_MODEL, OllamaEmbeddingProvider


@unittest.skipUnless(
    os.environ.get("CLAW_RUN_OLLAMA_INTEGRATION") == "1",
    "set CLAW_RUN_OLLAMA_INTEGRATION=1 to test a running Ollama service",
)
class OllamaLiveTests(unittest.TestCase):
    def setUp(self) -> None:
        self.base_url = os.environ.get("OLLAMA_BASE_URL", DEFAULT_BASE_URL)
        self.model = os.environ.get("EMBEDDING_MODEL", DEFAULT_MODEL)
        self.connect_timeout = float(os.environ.get("OLLAMA_CONNECT_TIMEOUT", "5"))
        self.read_timeout = float(os.environ.get("OLLAMA_READ_TIMEOUT", "120"))
        self.provider = self.create_provider(self.model)

    def create_provider(self, model: str) -> OllamaEmbeddingProvider:
        return OllamaEmbeddingProvider(
            base_url=self.base_url,
            model=model,
            connect_timeout=self.connect_timeout,
            read_timeout=self.read_timeout,
        )

    def test_query_and_document_batch(self) -> None:
        query = self.provider.encode_query("Which planet is called the Red Planet?")
        documents = self.provider.encode_documents(
            ["Mars is called the Red Planet.", "Venus is the second planet from the Sun."]
        )
        model = self.provider.describe_model()
        self.assertIn(model.name, (self.model, f"{self.model}:latest"))
        self.assertRegex(model.digest, r"^[0-9a-f]{64}$")
        self.assertEqual(model.dimensions, 768)
        self.assertEqual(len(documents), 2)
        for vector in (query, *documents):
            self.assertEqual(len(vector), model.dimensions)
            self.assertTrue(all(math.isfinite(number) for number in vector))
        print(f"\nOllama model: {model.name}; digest: {model.digest}; dimensions: {model.dimensions}")

    def test_ollama_rejects_over_context_input(self) -> None:
        # Over 8K tokens, but under the adapter's local 32 KiB text limit.
        with self.assertRaisesRegex(EmbeddingInputError, "Ollama rejected"):
            self.provider.encode_query(" x" * 12000)

    def test_missing_model(self) -> None:
        unavailable = self.create_provider("claw-m2-test-model-not-installed:latest")
        with self.assertRaises(EmbeddingUnavailableError):
            unavailable.encode_query("Mars")
