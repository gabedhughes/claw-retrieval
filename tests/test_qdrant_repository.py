"""Qdrant repository unit tests with the official SDK boundary mocked."""

import json
import unittest
from functools import partial
from types import SimpleNamespace
from unittest.mock import patch

from httpx import ConnectError, Headers, MockTransport, ReadTimeout, Request, Response
from qdrant_client import QdrantClient, models
from qdrant_client.http.exceptions import ResponseHandlingException, UnexpectedResponse

from claw_retrieval.qdrant_repository import QdrantVectorRepository
from claw_retrieval.vector_repository import (
    CollectionSchemaError,
    RepositoryBackendError,
    RepositoryConfigurationError,
    RepositoryInputError,
    RepositoryTimeoutError,
    VectorRecord,
    VectorRepository,
)


def collection_info(vectors: models.VectorParams | dict | None) -> SimpleNamespace:
    return SimpleNamespace(config=SimpleNamespace(params=SimpleNamespace(
        vectors=vectors, sparse_vectors=None
    )))


class QdrantRepositoryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client_type = self.enterContext(patch("claw_retrieval.qdrant_repository.QdrantClient"))
        self.client = self.client_type.return_value
        self.settings = {
            "url": "https://qdrant.example.test:6333",
            "api_key": "mock-value",
            "collection": "m3_unit",
            "dimensions": 2,
            "timeout": 7,
        }
        self.repository: VectorRepository = QdrantVectorRepository(**self.settings)
        self.vectors = models.VectorParams(size=2, distance=models.Distance.COSINE)
        self.client.get_collection.return_value = collection_info(self.vectors)
        completed = models.UpdateResult(status=models.UpdateStatus.COMPLETED)
        self.client.upsert.return_value = completed
        self.client.delete.return_value = completed

    def test_constructs_sdk_with_explicit_external_settings(self) -> None:
        self.client_type.assert_called_once_with(
            url=self.settings["url"], api_key=self.settings["api_key"], timeout=7,
            check_compatibility=False, trust_env=False,
        )
        self.assertEqual(self.client.method_calls, [])
        with self.assertRaises(RepositoryConfigurationError):
            QdrantVectorRepository(**{**self.settings, "api_key": ""})
        with self.assertRaises(RepositoryConfigurationError):
            QdrantVectorRepository(**{**self.settings, "timeout": 0})

    def test_create_then_initialize_existing_collection(self) -> None:
        self.client.collection_exists.side_effect = [False, True]
        self.client.create_collection.return_value = True
        self.assertTrue(self.repository.initialize_collection())
        self.assertFalse(self.repository.initialize_collection())
        self.client.create_collection.assert_called_once_with(
            collection_name="m3_unit", vectors_config=self.vectors, timeout=7
        )
        self.assertEqual(self.client.get_collection.call_count, 2)
        self.client.delete_collection.assert_not_called()

    def test_concurrent_creation_checks_existing_schema(self) -> None:
        self.client.collection_exists.return_value = False
        self.client.create_collection.side_effect = UnexpectedResponse(
            409, "conflict", b"fixture", Headers()
        )
        self.assertFalse(self.repository.initialize_collection())
        self.client.get_collection.assert_called_once_with("m3_unit")

    def test_incompatible_schemas_never_mutate_collection(self) -> None:
        self.client.collection_exists.return_value = True
        for vectors in (
            models.VectorParams(size=3, distance=models.Distance.COSINE),
            models.VectorParams(size=2, distance=models.Distance.DOT),
            models.VectorParams(size=2, distance=models.Distance.COSINE, datatype=models.Datatype.UINT8),
            {"named": self.vectors},
            None,
        ):
            with self.subTest(vectors=vectors):
                self.client.get_collection.return_value = collection_info(vectors)
                with self.assertRaises(CollectionSchemaError):
                    self.repository.initialize_collection()
                with self.assertRaises(CollectionSchemaError):
                    self.repository.upsert(VectorRecord(1, (1.0, 0.0)))
        self.client.create_collection.assert_not_called()
        self.client.delete_collection.assert_not_called()
        self.client.upsert.assert_not_called()

    def test_waits_for_single_and_batch_upserts(self) -> None:
        first = VectorRecord(1, (1, 0), {"locator": {"heading": "Fixture"}})
        second = VectorRecord("4F1C37B7-7280-4E95-A147-6C4DAB1D8C31", (0.0, 1.0))
        self.repository.upsert(first)
        self.repository.upsert_batch([first, second])
        payloads = [call.kwargs for call in self.client.upsert.call_args_list]
        self.assertEqual([len(payload["points"]) for payload in payloads], [1, 2])
        self.assertTrue(all(payload["wait"] is True for payload in payloads))
        self.assertTrue(all(payload["timeout"] == 7 for payload in payloads))
        self.assertEqual(payloads[1]["points"][0].payload, first.metadata)
        self.assertEqual(payloads[1]["points"][1].id, second.id.lower())

    def test_retrieves_metadata_and_vector_and_distinguishes_missing_record(self) -> None:
        data = models.Record(id=8, vector=[0.0, 1.0], payload={"tags": ["fixture"]})
        self.client.retrieve.side_effect = [[data], []]
        self.assertEqual(self.repository.get(8), VectorRecord(8, (0.0, 1.0), {"tags": ["fixture"]}))
        self.assertIsNone(self.repository.get(8))
        self.client.retrieve.assert_called_with(
            collection_name="m3_unit", ids=[8], with_payload=True, with_vectors=True
        )

    def test_deletes_only_supplied_id_and_waits(self) -> None:
        self.repository.delete(1)
        self.client.delete.assert_called_once_with(
            collection_name="m3_unit", points_selector=models.PointIdsList(points=[1]), wait=True, timeout=7
        )

    def test_acknowledgment_is_not_completion(self) -> None:
        acknowledged = models.UpdateResult(status=models.UpdateStatus.ACKNOWLEDGED)
        self.client.upsert.return_value = acknowledged
        self.client.delete.return_value = acknowledged
        with self.assertRaises(RepositoryTimeoutError):
            self.repository.upsert(VectorRecord(1, (1.0, 0.0)))
        with self.assertRaises(RepositoryTimeoutError):
            self.repository.delete(1)

    def test_validates_batch_before_sending_any_write(self) -> None:
        valid = VectorRecord(1, (1.0, 0.0))
        for invalid in (
            VectorRecord(2, (1.0,)),
            VectorRecord(2, (float("nan"), 0.0)),
            VectorRecord(2, (float("inf"), 0.0)),
            VectorRecord(2, (True, 0.0)),
            VectorRecord(2, (1e100, 0.0)),
            VectorRecord(2, (1.0, 0.0), {"bad": float("nan")}),
            VectorRecord(-1, (1.0, 0.0)),
            VectorRecord("arbitrary", (1.0, 0.0)),
            valid,
        ):
            with self.subTest(record=invalid), self.assertRaises(RepositoryInputError):
                self.repository.upsert_batch([valid, invalid])
        self.client.get_collection.assert_not_called()
        self.client.upsert.assert_not_called()

    def test_backend_errors_never_return_missing_record_or_expose_response(self) -> None:
        for source, error in (
            (ResponseHandlingException(ReadTimeout("mock-value")), RepositoryTimeoutError),
            (ResponseHandlingException(ConnectError("mock-value")), RepositoryBackendError),
            (UnexpectedResponse(403, "mock-value", b"mock-value", Headers()), RepositoryBackendError),
        ):
            with self.subTest(error=error), self.assertRaises(error) as caught:
                self.client.retrieve.side_effect = source
                self.repository.get(1)
            self.assertNotIn("mock-value", str(caught.exception))

    def test_invalid_stored_vector_is_a_backend_failure(self) -> None:
        self.client.retrieve.return_value = [models.Record(id=1, vector=[1.0])]
        with self.assertRaises(RepositoryBackendError):
            self.repository.get(1)


class QdrantRestTests(unittest.TestCase):
    def test_official_sdk_serializes_completed_writes_and_active_search(self) -> None:
        local = QdrantClient(":memory:")
        self.addCleanup(local.close)
        local.create_collection("m3_unit", models.VectorParams(size=2, distance=models.Distance.COSINE))
        info = local.get_collection("m3_unit").model_dump(mode="json")
        operations: list[Request] = []

        def respond(request: Request) -> Response:
            self.assertEqual(request.headers.get("api-key"), "mock-value")
            if request.method == "GET" and request.url.path == "/collections/m3_unit":
                return Response(200, json={"status": "ok", "result": info})
            operations.append(request)
            if request.url.path.endswith("/points/query"):
                return Response(200, json={"status": "ok", "result": {"points": []}})
            return Response(200, json={"status": "ok", "result": {"status": "completed"}})

        with patch("claw_retrieval.qdrant_repository.QdrantClient",
                   new=partial(QdrantClient, transport=MockTransport(respond))):
            repository = QdrantVectorRepository(
                url="https://qdrant.example.test", api_key="mock-value",
                collection="m3_unit", dimensions=2, timeout=7,
            )
        self.addCleanup(repository.close)
        repository.upsert(VectorRecord(1, (1.0, 0.0), {"fixture": True}))
        repository.delete_batch([1, 2])
        self.assertEqual(repository.search_active((1.0, 0.0), limit=5, generations=[]), ())
        self.assertEqual(repository.search_active((1.0, 0.0), limit=5, generations=["fixture"]), ())
        self.assertEqual([(r.method, r.url.path) for r in operations], [
            ("PUT", "/collections/m3_unit/points"),
            ("POST", "/collections/m3_unit/points/delete"),
            ("POST", "/collections/m3_unit/points/query"),
        ])
        upsert, delete, query = operations
        for request in (upsert, delete):
            self.assertEqual(request.url.params["wait"], "true")
            self.assertEqual(request.url.params["timeout"], "7")
        self.assertEqual(json.loads(upsert.content)["points"][0]["payload"], {"fixture": True})
        self.assertEqual(json.loads(delete.content)["points"], [1, 2])
        self.assertEqual(json.loads(query.content)["filter"], {
            "must": [{"key": "ingestion_generation", "match": {"any": ["fixture"]}}],
        })
