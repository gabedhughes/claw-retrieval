"""Opt-in acceptance checks using only collections created by this test run."""

import os
import unittest
from importlib.metadata import version
from typing import TypedDict
from uuid import uuid4

from qdrant_client import QdrantClient, models

from claw_retrieval.qdrant_repository import QdrantVectorRepository
from claw_retrieval.vector_repository import CollectionSchemaError, VectorRecord


class Endpoint(TypedDict):
    url: str
    api_key: str
    timeout: int


@unittest.skipUnless(
    os.environ.get("CLAW_RUN_QDRANT_INTEGRATION") == "1",
    "set CLAW_RUN_QDRANT_INTEGRATION=1 to test the M1 Qdrant service",
)
class QdrantLiveTests(unittest.TestCase):
    def setUp(self) -> None:
        self.endpoint: Endpoint = {
            "url": os.environ.get("QDRANT_URL", "http://127.0.0.1:6333"),
            "api_key": os.environ["QDRANT_API_KEY"],
            "timeout": int(os.environ.get("QDRANT_TIMEOUT", "5")),
        }
        self.collection = f"claw_m3_test_{uuid4().hex}"
        # Never read QDRANT_COLLECTION: live tests must not target application data.
        self.admin = QdrantClient(**self.endpoint, check_compatibility=False, trust_env=False)
        self.addCleanup(self.admin.close)
        self.check_sdk_compatibility()
        # Claim ownership before registering cleanup. In particular, do not
        # delete a collection if creation failed or its ownership is uncertain.
        self.assertTrue(self.admin.create_collection(
            collection_name=self.collection,
            vectors_config=models.VectorParams(size=2, distance=models.Distance.COSINE),
        ), "test collection was not created")
        self.addCleanup(self.remove_fixture)
        self.repository = self.open_repository(dimensions=2)

    def open_repository(self, *, dimensions: int) -> QdrantVectorRepository:
        repository = QdrantVectorRepository(
            **self.endpoint, collection=self.collection, dimensions=dimensions
        )
        self.addCleanup(repository.close)
        return repository

    def remove_fixture(self) -> None:
        self.assertTrue(
            self.admin.delete_collection(self.collection),
            f"could not remove test fixture {self.collection}",
        )
        self.assertFalse(self.admin.collection_exists(self.collection))

    def check_sdk_compatibility(self) -> None:
        server = self.admin.info().version
        sdk = version("qdrant-client")
        server_major, server_minor = map(int, server.split(".")[:2])
        sdk_major, sdk_minor = map(int, sdk.split(".")[:2])
        self.assertEqual(server_major, sdk_major)
        self.assertLessEqual(abs(server_minor - sdk_minor), 1)
        print(f"\nQdrant server {server}; qdrant-client {sdk}")

    def test_crud_and_schema_validation(self) -> None:
        self.assertFalse(self.repository.initialize_collection())
        self.assertFalse(self.repository.initialize_collection())
        original = VectorRecord(1, (1.0, 0.0), {"locator": {"heading": "Fixture"}})
        self.repository.upsert(original)
        self.assertEqual(self.repository.get(1), original)
        updated = VectorRecord(1, (0.0, 1.0), {"revision": 2})
        inserted = VectorRecord(str(uuid4()), (1.0, 0.0), {"synthetic": True})
        self.repository.upsert_batch([updated, inserted])
        self.repository.upsert_batch([updated, inserted])
        self.assertEqual(self.repository.get(1), updated)
        self.assertEqual(self.repository.get(inserted.id), inserted)
        self.assertEqual(self.admin.count(self.collection, exact=True).count, 2)

        incompatible = self.open_repository(dimensions=3)
        with self.assertRaises(CollectionSchemaError):
            incompatible.initialize_collection()
        self.repository.validate_collection()
        self.assertEqual(self.repository.get(1), updated)
        self.assertEqual(self.repository.get(inserted.id), inserted)
        self.assertEqual(self.admin.count(self.collection, exact=True).count, 2)

        self.repository.delete(1)
        self.assertIsNone(self.repository.get(1))
        self.assertEqual(self.repository.get(inserted.id), inserted)

    @unittest.skipUnless(
        os.environ.get("CLAW_QDRANT_MANUAL_RESTART") == "1",
        "set CLAW_QDRANT_MANUAL_RESTART=1 for the interactive persistence check",
    )
    def test_persists_across_operator_restart(self) -> None:
        original = VectorRecord(1, (0.0, 1.0), {"fixture": {"token": uuid4().hex}})
        self.repository.upsert(original)
        self.assertEqual(self.repository.get(1), original)
        input(
            f"\nFixture {self.collection} is ready. Restart Qdrant in another terminal "
            "without removing its volume, then press Enter after it is ready: "
        )
        reopened = self.open_repository(dimensions=2)
        self.assertEqual(reopened.get(1), original)
