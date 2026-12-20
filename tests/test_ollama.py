"""Mocked tests: no network, model weights, or containers."""

import json
import unittest
from unittest.mock import call, patch

from claw_retrieval.embeddings import (
    EmbeddingConfigurationError,
    EmbeddingInputError,
    EmbeddingProvider,
    EmbeddingResponseError,
    EmbeddingTimeoutError,
    EmbeddingUnavailableError,
)
from claw_retrieval.ollama import DEFAULT_MODEL, OllamaEmbeddingProvider


class OllamaEmbeddingTests(unittest.TestCase):
    def setUp(self) -> None:
        connection_type = self.enterContext(
            patch("claw_retrieval.ollama.http.client.HTTPConnection")
        )
        self.connection_type = connection_type
        self.connection = connection_type.return_value
        self.response = self.connection.getresponse.return_value.__enter__.return_value
        self.response.status = 200
        self.provider: EmbeddingProvider = OllamaEmbeddingProvider(
            expected_dimensions=2, connect_timeout=1.25, read_timeout=9.5
        )

    def respond_with_embeddings(self, embeddings: object) -> None:
        self.response.read.return_value = json.dumps(
            {"model": DEFAULT_MODEL, "embeddings": embeddings}
        ).encode()

    def test_query_sends_single_text_without_truncation(self) -> None:
        self.respond_with_embeddings([[1, -0.25]])
        vector = self.provider.encode_query("Where is Mars?")
        self.assertEqual(vector, (1.0, -0.25))
        self.assertIs(type(vector[0]), float)
        self.connection_type.assert_called_once_with("127.0.0.1", 11434, timeout=1.25)
        self.assertEqual(
            self.connection.mock_calls[:2], [call.connect(), call.sock.settimeout(9.5)]
        )
        args, kwargs = self.connection.request.call_args
        self.assertEqual(args, ("POST", "/api/embed"))
        self.assertEqual(kwargs["headers"]["Content-Type"], "application/json")
        self.assertEqual(
            json.loads(kwargs["body"]),
            {
                "model": DEFAULT_MODEL,
                "input": "task: search result | query: Where is Mars?",
                "truncate": False,
            },
        )
        self.connection.close.assert_called()

    def test_batch_sends_document_prefix_and_preserves_vector_order(self) -> None:
        self.respond_with_embeddings([[1, 2], [3, 4]])
        self.assertEqual(
            self.provider.encode_documents(("Mars", "Vénus")), ((1.0, 2.0), (3.0, 4.0))
        )
        payload = json.loads(self.connection.request.call_args.kwargs["body"])
        self.assertEqual(payload["input"], ["title: none | text: Mars", "title: none | text: Vénus"])
        self.assertIs(payload["truncate"], False)

    def test_rejects_invalid_inputs_before_network_io(self) -> None:
        for texts in ([], ["valid", " "], ["x"] * 33, ["é" * 16384], ["x" * 32768]):
            with self.subTest(item_count=len(texts)), self.assertRaises(EmbeddingInputError):
                self.provider.encode_documents(texts)
        for query in ("", "\ud800"):
            with self.assertRaises(EmbeddingInputError):
                self.provider.encode_query(query)
        with self.assertRaises(EmbeddingInputError):
            self.provider.encode_documents("Not a batch")
        self.connection.connect.assert_not_called()

    def test_rejects_bad_vector_counts_dimensions_and_values(self) -> None:
        for embeddings in (
            None, [], [[1, 2], [3, 4]], [[]], [[1]], [[1, 2, 3]],
            [[True, 1]], [["1", 1]], [[None, 1]], [[10**400, 1]],
            [[float("nan"), 1]], [[float("inf"), 1]], [[-float("inf"), 1]],
        ):
            with self.subTest(embeddings=embeddings), self.assertRaises(EmbeddingResponseError):
                self.respond_with_embeddings(embeddings)
                self.provider.encode_query("Mars")

        self.respond_with_embeddings([[1, 2], [3]])
        with self.assertRaises(EmbeddingResponseError):
            self.provider.encode_documents(["Mars", "Venus"])

    def test_rejects_bad_json_and_unexpected_model(self) -> None:
        for raw in (b"not JSON", b"[]", b'{"embeddings": [[1,2]]}',
                    b'{"model": "other:latest", "embeddings": [[1,2]]}'):
            with self.subTest(raw=raw), self.assertRaises(EmbeddingResponseError):
                self.response.read.return_value = raw
                self.provider.encode_query("Mars")

    def test_rejects_oversized_response(self) -> None:
        self.response.read.return_value = b" " * (8 * 1024 * 1024 + 1)
        with self.assertRaisesRegex(EmbeddingResponseError, "8 MiB"):
            self.provider.encode_query("Mars")
        self.response.read.assert_called_once_with(8 * 1024 * 1024 + 1)

    def test_maps_http_failures_without_returning_backend_error_body(self) -> None:
        for status, error in (
            (400, EmbeddingInputError),
            (413, EmbeddingInputError),
            (404, EmbeddingUnavailableError),
            (503, EmbeddingUnavailableError),
        ):
            with self.subTest(status=status), self.assertRaises(error):
                self.response.status = status
                self.provider.encode_query("Mars")
        self.response.read.assert_not_called()

    def test_reports_timeout_phase_and_budget_and_preserves_cause(self) -> None:
        for operation, phase, budget in (
            (self.connection.connect, "connect", 1.25),
            (self.connection.request, "write", 9.5),
            (self.connection.getresponse, "read", 9.5),
            (self.response.read, "read", 9.5),
        ):
            cause = TimeoutError(f"synthetic {phase} timeout")
            with self.subTest(phase=phase, operation=operation):
                self.connection.close.reset_mock()
                operation.side_effect = cause
                try:
                    with self.assertRaises(EmbeddingTimeoutError) as caught:
                        self.provider.encode_query("Mars")
                finally:
                    operation.side_effect = None
                self.assertIn(f"{phase} timed out after {budget:g}s", str(caught.exception))
                self.assertIn("POST /api/embed", str(caught.exception))
                self.assertIs(caught.exception.__cause__, cause)
                self.connection.close.assert_called_once()

    def test_maps_refused_connection(self) -> None:
        self.connection.connect.side_effect = ConnectionRefusedError
        with self.assertRaises(EmbeddingUnavailableError):
            self.provider.encode_query("Mars")

    def test_describes_installed_model_and_checks_dimension(self) -> None:
        digest = "a" * 64
        self.response.read.side_effect = [
            json.dumps({"models": [{"name": DEFAULT_MODEL, "digest": f"sha256:{digest}"}]}).encode(),
            json.dumps({"model": DEFAULT_MODEL, "embeddings": [[1, 2]]}).encode(),
        ]
        model = self.provider.describe_model()
        self.assertEqual((model.name, model.digest, model.dimensions), (DEFAULT_MODEL, digest, 2))
        self.assertEqual(model.query_prefix, "task: search result | query: ")
        self.assertEqual(model.document_prefix, "title: none | text: ")
        self.assertEqual(self.connection.request.call_args_list[0].args, ("GET", "/api/tags"))

    def test_rejects_missing_model_or_invalid_digest(self) -> None:
        self.response.read.return_value = b'{"models": []}'
        with self.assertRaises(EmbeddingUnavailableError):
            self.provider.describe_model()
        self.response.read.return_value = json.dumps(
            {"models": [{"name": DEFAULT_MODEL, "digest": "not-a-digest"}]}
        ).encode()
        with self.assertRaises(EmbeddingResponseError):
            self.provider.describe_model()
        self.assertEqual(self.connection.request.call_count, 2)

    def test_rejects_invalid_configuration(self) -> None:
        for url in ("localhost:11434", "http://", "http://host:bad", "http://host/path",
                    "http://user:pass@host"):
            with self.subTest(url=url), self.assertRaises(EmbeddingConfigurationError):
                OllamaEmbeddingProvider(base_url=url)
        with self.assertRaises(EmbeddingConfigurationError):
            OllamaEmbeddingProvider(connect_timeout=float("nan"))
        with self.assertRaises(EmbeddingConfigurationError):
            OllamaEmbeddingProvider(read_timeout=0)
        with self.assertRaises(EmbeddingConfigurationError):
            OllamaEmbeddingProvider(expected_dimensions=0)
