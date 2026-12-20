"""Opt-in M5 lifecycle and persistence tests against M1 services."""

import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from qdrant_client import QdrantClient

from claw_retrieval.ingestion import DocumentIngestor, RevisionIndex
from claw_retrieval.ollama import DEFAULT_BASE_URL, DEFAULT_MODEL, OllamaEmbeddingProvider
from claw_retrieval.qdrant_repository import QdrantVectorRepository
from claw_retrieval.retrieval import DenseRetriever


@unittest.skipUnless(
    os.environ.get("CLAW_RUN_INGESTION_INTEGRATION") == "1",
    "set CLAW_RUN_INGESTION_INTEGRATION=1 to run the live M5 lifecycle tests",
)
class LiveIngestionTests(unittest.TestCase):
    def setUp(self) -> None:
        base = Path(self.enterContext(TemporaryDirectory()))
        self.root = base / "corpus"
        self.root.mkdir()
        self.state = base / "manifest.sqlite3"
        self.collection = f"claw_m5_test_{uuid4().hex}"
        self.provider = OllamaEmbeddingProvider(
            base_url=os.environ.get("OLLAMA_BASE_URL", DEFAULT_BASE_URL),
            model=os.environ.get("EMBEDDING_MODEL", DEFAULT_MODEL),
            expected_dimensions=int(os.environ.get("EMBEDDING_DIMENSIONS", "768")),
            connect_timeout=float(os.environ.get("OLLAMA_CONNECT_TIMEOUT", "5")),
            read_timeout=float(os.environ.get("OLLAMA_READ_TIMEOUT", "120")),
        )
        self.model = self.provider.describe_model()
        self.url = os.environ.get("QDRANT_URL", "http://127.0.0.1:6333")
        self.key = os.environ["QDRANT_API_KEY"]
        self.timeout = int(os.environ.get("QDRANT_TIMEOUT", "5"))
        self.admin = QdrantClient(
            url=self.url, api_key=self.key, timeout=self.timeout, check_compatibility=False, trust_env=False
        )
        self.addCleanup(self.admin.close)
        self.assertFalse(self.admin.collection_exists(self.collection))
        self.addCleanup(self.remove_fixture_collection)
        self.index, self.repo = self.open_index()
        self.index.initialize(self.model)
        self.ingestor = DocumentIngestor(self.provider, self.index, root=self.root)

    def open_index(self) -> tuple[RevisionIndex, QdrantVectorRepository]:
        repo = QdrantVectorRepository(
            url=self.url, api_key=self.key, collection=self.collection,
            dimensions=self.model.dimensions, timeout=self.timeout,
        )
        self.addCleanup(repo.close)
        index = RevisionIndex(
            self.state, repo, binding=f"{self.url}/{self.collection}", corpus_id="m5-fixtures",
        )
        return index, repo

    def remove_fixture_collection(self) -> None:
        if self.admin.collection_exists(self.collection):
            self.assertTrue(self.admin.delete_collection(self.collection))
        self.assertFalse(self.admin.collection_exists(self.collection))

    def exact_count(self) -> int:
        return self.admin.count(self.collection, exact=True).count

    def test_ingest_retrieve_replay_replace_delete(self) -> None:
        markdown = "# Wetland wildlife\n\nRiver otters hunt fish and crayfish in freshwater streams.\n"
        (self.root / "wildlife.md").write_text(markdown, encoding="utf-8")
        (self.root / "network.txt").write_text(
            "OSPF exchanges routes between the routers that link the buildings.\n", encoding="utf-8",
        )
        initial = self.ingestor.ingest("wildlife.md")
        self.assertEqual(initial.status, "indexed")
        self.assertEqual(self.ingestor.ingest("network.txt").status, "indexed")
        self.assertEqual(self.ingestor.ingest("wildlife.md").status, "unchanged")
        self.assertEqual(self.exact_count(), 2)

        retriever = DenseRetriever(self.provider, self.index, indexed_model=self.index.indexed_model())
        wildlife, = retriever.search("What do freshwater otters eat?", top_k=1)
        self.assertEqual(wildlife.metadata["source_ref"], "wildlife.md")
        self.assertEqual(wildlife.metadata["document_id"], initial.document_id)
        self.assertEqual(wildlife.metadata["revision_id"], initial.revision_id)
        self.assertEqual(wildlife.metadata["title"], "Wetland wildlife")
        self.assertEqual(wildlife.metadata["text"], markdown)
        network, = retriever.search("Which protocol advertises routes between the buildings?", top_k=1)
        self.assertEqual(network.metadata["source_ref"], "network.txt")

        (self.root / "wildlife.md").write_text(
            "# Wetland wildlife\n\nBeavers fell trees with long incisors.\n", encoding="utf-8",
        )
        revised = self.ingestor.ingest("wildlife.md")
        self.assertEqual(revised.document_id, initial.document_id)
        self.assertNotEqual(revised.revision_id, initial.revision_id)
        self.assertEqual(self.exact_count(), 2)
        self.assertIsNone(self.repo.get(wildlife.id))
        self.assertEqual(
            {match.metadata["revision_id"] for match in retriever.search("beaver")
             if match.metadata["source_ref"] == "wildlife.md"},
            {revised.revision_id},
        )
        (self.root / "network.txt").unlink()
        self.assertEqual(self.ingestor.delete("network.txt").status, "deleted")
        self.assertEqual(self.exact_count(), 1)
        self.assertIsNone(self.repo.get(network.id))

    @unittest.skipUnless(
        os.environ.get("CLAW_INGESTION_MANUAL_RESTART") == "1",
        "set CLAW_INGESTION_MANUAL_RESTART=1 for the interactive service restart check",
    )
    def test_search_after_operator_restarts_services(self) -> None:
        (self.root / "pond.txt").write_text("The kingfisher dives for minnows.\n", encoding="utf-8")
        self.ingestor.ingest("pond.txt")
        query = "What does the kingfisher catch?"
        before, = DenseRetriever(
            self.provider, self.index, indexed_model=self.index.indexed_model(),
        ).search(query)
        input(
            f"\nFixture collection: {self.collection}. Restart Ollama and Qdrant without "
            "removing volumes. Press Enter when both services are ready: "
        )
        index, _ = self.open_index()
        after, = DenseRetriever(self.provider, index, indexed_model=index.indexed_model()).search(query)
        self.assertEqual(after.id, before.id)
        self.assertEqual(after.metadata, before.metadata)
        self.assertEqual(self.exact_count(), 1)
