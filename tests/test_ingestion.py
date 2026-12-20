"""Offline M5 workflow tests with fake embeddings and the in-process Qdrant SDK."""

import io
import json
import unittest
from contextlib import contextmanager, redirect_stderr, redirect_stdout
from dataclasses import replace
from pathlib import Path
from sqlite3 import Connection
from tempfile import TemporaryDirectory
from typing import Iterator, Sequence
from unittest.mock import patch

from qdrant_client import QdrantClient

from claw_retrieval.documents import ChunkPolicy, DocumentInputError
from claw_retrieval.embeddings import EmbeddingModel, EmbeddingUnavailableError
from claw_retrieval.ingest_cli import main
from claw_retrieval.ingestion import (
    DocumentIngestor,
    IngestionEmbeddingError,
    IngestionStorageError,
    RevisionIndex,
)
from claw_retrieval.qdrant_repository import QdrantVectorRepository
from claw_retrieval.retrieval import DenseRetriever
from claw_retrieval.vector_repository import RepositoryBackendError, VectorRecord


class FakeEmbeddingProvider:
    model = EmbeddingModel("fixture", "synthetic-digest", 2, "query: ", "document: ")
    calls = 0

    def describe_model(self) -> EmbeddingModel:
        return self.model

    def encode_documents(self, inputs: Sequence[str]) -> tuple[tuple[float, ...], ...]:
        self.calls += 1
        return tuple(self.encode_query(text) for text in inputs)

    def encode_query(self, query: str) -> tuple[float, ...]:
        return (0.0, 1.0) if "otter" in query.lower() else (1.0, 0.0)


class IngestionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.state = self.root / "state.sqlite3"
        self.provider = FakeEmbeddingProvider()
        self.client = QdrantClient(":memory:")
        self.addCleanup(self.client.close)
        self.enterContext(patch("claw_retrieval.qdrant_repository.QdrantClient", return_value=self.client))
        self.repo = QdrantVectorRepository(
            url="http://127.0.0.1:6333", api_key="fixture", collection="test", dimensions=2,
        )
        self.index = RevisionIndex(self.state, self.repo, binding="test", corpus_id="fixtures")
        self.index.initialize(self.provider.model)
        self.ingestor = DocumentIngestor(self.provider, self.index, root=self.root)
        self.retriever = DenseRetriever(self.provider, self.index, indexed_model=self.index.indexed_model())

    def write(self, name: str, text: str) -> None:
        (self.root / name).write_text(text, encoding="utf-8")

    def count(self) -> int:
        return self.client.count("test", exact=True).count

    def test_markdown_and_text_are_searchable_with_resolvable_provenance(self) -> None:
        self.write("guide.md", "# Field guide\n\n## Rivers\nOtters inhabit riverbanks.\n")
        self.write("guide.txt", "A loon nests near the lake.\n")
        md = self.ingestor.ingest("guide.md")
        txt = self.ingestor.ingest("guide.txt")
        self.assertEqual((md.status, md.chunks, txt.status, txt.chunks), ("indexed", 2, "indexed", 1))
        self.assertNotEqual(md.document_id, txt.document_id)
        match, = self.retriever.search("otter", top_k=1)
        metadata = match.metadata
        self.assertEqual(metadata["section_path"], ["Field guide", "Rivers"])
        self.assertEqual(metadata["title"], "Field guide")
        self.assertEqual(metadata["document_id"], md.document_id)
        self.assertEqual(metadata["revision_id"], md.revision_id)
        self.assertEqual(metadata["embedding_model"], self.provider.model.name)
        self.assertEqual(metadata["embedding_digest"], self.provider.model.digest)
        self.assertEqual(metadata["source_ref"], "guide.md")
        self.assertEqual(metadata["chunk_index"], 1)
        self.assertEqual(metadata["locator"], {
            "kind": "text_range", "start_char": 15, "end_char": 52, "start_line": 3, "end_line": 4,
        })
        self.assertEqual(metadata["text"], "## Rivers\nOtters inhabit riverbanks.\n")
        self.assertEqual({item.metadata["source_ref"] for item in self.retriever.search("lake")},
                         {"guide.md", "guide.txt"})

    def test_unchanged_replay_stable_logical_ids_and_chunk_policy_replacement(self) -> None:
        self.write("guide.txt", "An otter fishes along the riverbank.")
        original = self.ingestor.ingest("guide.txt")
        match, = self.retriever.search("otter")
        reloaded = RevisionIndex(self.state, self.repo, binding="test", corpus_id="fixtures")
        again = DocumentIngestor(self.provider, reloaded, root=self.root).ingest("guide.txt")
        self.assertEqual((again.status, again.document_id, again.revision_id),
                         ("unchanged", original.document_id, original.revision_id))
        self.assertEqual(self.count(), 1)
        self.assertEqual(self.provider.calls, 1)

        rebuilder = DocumentIngestor(self.provider, reloaded, root=self.root, policy=ChunkPolicy(12, 3))
        rebuilt = rebuilder.ingest("guide.txt")
        self.assertEqual(rebuilt.revision_id, original.revision_id)
        self.assertEqual(rebuilt.removed_chunks, 1)
        self.assertIsNone(self.repo.get(match.id))
        self.assertEqual(self.count(), rebuilt.chunks)
        self.assertTrue(all(len(item.metadata["text"]) <= 12 for item in self.retriever.search("otter")))
        self.ingestor.ingest("guide.txt")
        new_match, = self.retriever.search("otter")
        self.assertNotEqual(match.id, new_match.id)
        self.assertEqual(match.metadata["chunk_id"], new_match.metadata["chunk_id"])

    def test_updated_then_deleted_source_removes_stale_points(self) -> None:
        self.write("guide.txt", "An otter lives here.")
        before = self.ingestor.ingest("guide.txt")
        old, = self.retriever.search("otter")
        self.write("guide.txt", "A beaver now lives here.")
        after = self.ingestor.ingest("guide.txt")
        self.assertEqual(before.document_id, after.document_id)
        self.assertNotEqual(before.revision_id, after.revision_id)
        self.assertEqual(self.count(), 1)
        self.assertIsNone(self.repo.get(old.id))
        self.assertEqual(self.retriever.search("beaver")[0].metadata["text"], "A beaver now lives here.")
        (self.root / "guide.txt").unlink()
        summary = self.ingestor.delete("guide.txt")
        self.assertEqual((summary.status, summary.removed_chunks), ("deleted", 1))
        self.assertEqual(self.count(), 0)
        self.assertEqual(self.retriever.search("beaver"), ())
        self.assertEqual(self.ingestor.delete("guide.txt").status, "not_found")

    def test_empty_unsupported_and_model_change_do_not_modify_active_revision(self) -> None:
        self.write("guide.txt", "An otter lives here.")
        self.ingestor.ingest("guide.txt")
        before = self.retriever.search("otter")
        self.write("guide.txt", " \n\t")
        self.assertEqual(self.ingestor.ingest("guide.txt").status, "empty")
        with self.assertRaisesRegex(DocumentInputError, "supported"):
            self.ingestor.ingest("guide.pdf")
        self.write("guide.txt", "A loon now lives here.")
        self.provider.model = replace(self.provider.model, digest="different")
        with self.assertRaisesRegex(IngestionEmbeddingError, "new collection"):
            self.ingestor.ingest("guide.txt")
        self.assertEqual(self.count(), 1)
        self.assertEqual(self.retriever.search("otter"), before)

    def test_partial_write_and_late_embedding_failure_never_publish_candidate(self) -> None:
        self.write("guide.txt", "A loon nests here.")
        self.ingestor.ingest("guide.txt")
        before = self.retriever.search("otter")
        self.write("guide.txt", "otter " * 80)
        candidate = DocumentIngestor(self.provider, self.index, root=self.root, policy=ChunkPolicy(8, 0))
        upsert = self.repo.upsert_batch

        def partially_write(records: Sequence[VectorRecord]) -> None:
            upsert(records[:1])
            self.assertEqual(self.retriever.search("otter"), before)
            raise RepositoryBackendError("synthetic write fault")

        with patch.object(self.repo, "upsert_batch", side_effect=partially_write):
            with self.assertRaisesRegex(IngestionStorageError, "retry"):
                candidate.ingest("guide.txt")
        self.assertEqual(self.count(), 2)
        self.assertEqual(self.retriever.search("otter"), before)

        vectors = ((0.0, 1.0),) * 32
        with patch.object(self.provider, "encode_documents", side_effect=[vectors, EmbeddingUnavailableError()]):
            with self.assertRaises(IngestionEmbeddingError):
                candidate.ingest("guide.txt")
        self.assertEqual(self.count(), 33)
        self.assertEqual(self.retriever.search("otter"), before)

        after = candidate.ingest("guide.txt")
        self.assertEqual(after.status, "indexed")
        self.assertEqual(self.count(), after.chunks)
        self.assertEqual({match.metadata["revision_id"] for match in self.retriever.search("otter")},
                         {after.revision_id})

    def test_post_publish_cleanup_failure_is_retryable_and_old_chunks_are_hidden(self) -> None:
        self.write("guide.txt", "Otters inhabit riverbanks.")
        self.ingestor.ingest("guide.txt")
        self.write("guide.txt", "Loons inhabit lakes.")
        with patch.object(self.repo, "delete_batch", side_effect=RepositoryBackendError()):
            with self.assertRaisesRegex(IngestionStorageError, "published"):
                self.ingestor.ingest("guide.txt")
        self.assertEqual(self.count(), 2)
        self.assertEqual([match.metadata["text"] for match in self.retriever.search("otter")],
                         ["Loons inhabit lakes."])
        self.assertEqual(self.ingestor.ingest("guide.txt").status, "unchanged")
        self.assertEqual(self.count(), 1)

        with patch.object(self.repo, "delete_batch", side_effect=RepositoryBackendError()):
            with self.assertRaisesRegex(IngestionStorageError, "published"):
                self.ingestor.delete("guide.txt")
        self.assertEqual(self.retriever.search("loon"), ())
        self.assertEqual(self.ingestor.delete("guide.txt").status, "deleted")
        self.assertEqual(self.count(), 0)

    def test_missing_or_mismatched_manifest_fails_closed(self) -> None:
        for state, binding in [(self.root / "other.sqlite3", "test"), (self.state, "wrong")]:
            with self.subTest(binding=binding), self.assertRaises(RepositoryBackendError):
                RevisionIndex(state, self.repo, binding=binding, corpus_id="fixtures").indexed_model()
        other = RevisionIndex(self.root / "other.sqlite3", self.repo, binding="test", corpus_id="fixtures")
        with self.assertRaisesRegex(RepositoryBackendError, "new, dedicated collection"):
            other.initialize(self.provider.model)
        self.assertEqual(self.index.indexed_model(), self.provider.model)

    def test_delete_between_staging_and_publish_cannot_be_undone_by_candidate(self) -> None:
        self.write("guide.txt", "An otter lives here.")
        self.ingestor.ingest("guide.txt")
        self.write("guide.txt", "A loon lives here.")
        transaction = self.index._transaction
        delete_interleaved = False

        @contextmanager
        def interleave_delete(*, write: bool = False, initialize: bool = False) -> Iterator[Connection]:
            nonlocal delete_interleaved
            with transaction(write=write, initialize=initialize) as db:
                yield db
            if write and not delete_interleaved:
                delete_interleaved = True
                with patch.object(self.repo, "delete_batch", side_effect=RepositoryBackendError()):
                    with self.assertRaisesRegex(IngestionStorageError, "cleanup"):
                        self.ingestor.delete("guide.txt")

        with patch.object(self.index, "_transaction", side_effect=interleave_delete):
            with self.assertRaisesRegex(IngestionStorageError, "superseded"):
                self.ingestor.ingest("guide.txt")
        self.assertEqual(self.retriever.search("otter"), ())
        self.assertEqual(self.ingestor.delete("guide.txt").status, "deleted")
        self.assertEqual(self.count(), 0)

    def test_cli_dispatch_and_sanitized_error(self) -> None:
        self.write("guide.txt", "An otter lives here.")
        args = ["--state", str(self.root / "cli.sqlite3"), "--collection", "cli", "--corpus", "fixtures"]
        with (
            patch("claw_retrieval.ingest_cli.OllamaEmbeddingProvider", return_value=self.provider),
            patch.object(self.client, "close"),
            patch.dict("os.environ", {"QDRANT_API_KEY": "fixture", "EMBEDDING_DIMENSIONS": "2",
                                     "QDRANT_URL": "http://127.0.0.1:6333"}, clear=True),
        ):
            for command, expected in [
                (["init"], "ready"),
                (["ingest", "--root", str(self.root), "guide.txt"], "indexed"),
                (["ingest", "--root", str(self.root), "guide.txt"], "unchanged"),
                (["search", "otter"], None),
                (["delete", "guide.txt"], "deleted"),
            ]:
                with self.subTest(command=command), redirect_stdout(io.StringIO()) as out:
                    self.assertEqual(main(args + command), 0)
                    result = json.loads(out.getvalue())
                    if expected:
                        self.assertEqual(result["status"], expected)
                    else:
                        self.assertEqual(result["matches"][0]["metadata"]["source_ref"], "guide.txt")
            with redirect_stderr(io.StringIO()) as error:
                self.assertEqual(main(args + ["ingest", "--root", str(self.root), "credentials.md"]), 1)
                self.assertNotIn("credentials.md", error.getvalue())
