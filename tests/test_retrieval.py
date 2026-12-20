"""Dense retrieval tests without Ollama or a running Qdrant server."""

import unittest
from unittest.mock import create_autospec, patch

from qdrant_client import QdrantClient

from claw_retrieval.embeddings import EmbeddingModel, EmbeddingProvider, EmbeddingTimeoutError
from claw_retrieval.qdrant_repository import QdrantVectorRepository
from claw_retrieval.retrieval import (
    DenseRetriever,
    RetrievalEmbeddingError,
    RetrievalInputError,
    RetrievalModelMismatchError,
    RetrievalStorageError,
)
from claw_retrieval.vector_repository import (
    RepositoryTimeoutError,
    VectorMatch,
    VectorRecord,
    VectorRepository,
)
from evaluation.dense_baseline import ranking_metrics


class DenseRetrievalTests(unittest.TestCase):
    def setUp(self) -> None:
        self.model = EmbeddingModel("fixture", "a" * 64, 2, "query:", "document:")
        self.provider = create_autospec(EmbeddingProvider, instance=True)
        self.provider.describe_model.return_value = self.model
        self.provider.encode_query.return_value = (1.0, 0.0)
        self.repository = create_autospec(VectorRepository, instance=True)
        self.results = (
            VectorMatch(2, 0.9, {"source_ref": "fixture:second"}),
            VectorMatch(1, 0.7, {"source_ref": "fixture:first"}),
        )
        self.repository.search.return_value = self.results
        self.retriever = DenseRetriever(self.provider, self.repository, indexed_model=self.model)

    def test_embeds_query_and_delegates_to_repository_with_default_limit(self) -> None:
        query = "Which router connects the two sites?"
        self.assertEqual(self.retriever.search(query), self.results)
        self.provider.encode_query.assert_called_once_with(query)
        self.repository.search.assert_called_once_with((1.0, 0.0), limit=5)
        self.repository.upsert.assert_not_called()
        self.repository.delete.assert_not_called()

    def test_optional_threshold_is_inclusive_and_can_return_no_evidence(self) -> None:
        self.assertEqual(self.retriever.search("query", top_k=2, min_score=0.9), self.results[:1])
        self.repository.search.assert_called_once_with((1.0, 0.0), limit=2)
        self.assertEqual(self.retriever.search("query", min_score=1.0), ())
        self.repository.search.return_value = ()
        self.assertEqual(self.retriever.search("query"), ())

    def test_rejects_invalid_inputs_before_embedding(self) -> None:
        for query in ("", " \n", "é" * 17000, "\ud800"):
            with self.assertRaises(RetrievalInputError):
                self.retriever.search(query)
        for limit in (0, 21, True):
            with self.assertRaises(RetrievalInputError):
                self.retriever.search("query", top_k=limit)
        for threshold in (-1.01, 1.01, True, float("nan"), float("inf")):
            with self.assertRaises(RetrievalInputError):
                self.retriever.search("query", min_score=threshold)
        self.provider.encode_query.assert_not_called()
        self.repository.search.assert_not_called()

    def test_rejects_different_model_even_when_dimensions_match(self) -> None:
        different = EmbeddingModel("fixture", "b" * 64, 2, "query:", "document:")
        with self.assertRaises(RetrievalModelMismatchError):
            DenseRetriever(self.provider, self.repository, indexed_model=different)
        self.repository.search.assert_not_called()

    def test_rejects_invalid_embedding_without_queries(self) -> None:
        for vector in ((1.0,), (0.0, 0.0), (float("nan"), 1.0)):
            self.provider.encode_query.return_value = vector
            with self.assertRaises(RetrievalEmbeddingError):
                self.retriever.search("query")
        self.repository.search.assert_not_called()

    def test_wraps_dependency_errors_instead_of_returning_no_evidence(self) -> None:
        unavailable = EmbeddingTimeoutError("embedding timeout")
        self.provider.encode_query.side_effect = unavailable
        with self.assertRaises(RetrievalEmbeddingError) as caught:
            self.retriever.search("query")
        self.assertIs(caught.exception.__cause__, unavailable)
        self.repository.search.assert_not_called()

        self.provider.encode_query.side_effect = None
        timeout = RepositoryTimeoutError("storage timeout")
        self.repository.search.side_effect = timeout
        with self.assertRaises(RetrievalStorageError) as caught:
            self.retriever.search("query")
        self.assertIs(caught.exception.__cause__, timeout)


class DeterministicCosineTests(unittest.TestCase):
    def test_qdrant_cosine_ranking_top_k_payload_and_empty_collection(self) -> None:
        client = QdrantClient(":memory:")
        with patch("claw_retrieval.qdrant_repository.QdrantClient", return_value=client):
            repository = QdrantVectorRepository(
                url="https://qdrant.example.test", api_key="mock-value",
                collection="claw_m4_unit", dimensions=2,
            )
        self.addCleanup(repository.close)
        self.assertTrue(repository.initialize_collection())
        self.assertEqual(repository.search((1.0, 0.0), limit=5), ())
        repository.upsert_batch([
            VectorRecord(1, (-1.0, 0.0)),
            VectorRecord(2, (0.6, 0.8)),
            VectorRecord(3, (2.0, 0.0), {"source_ref": "fixture:aligned"}),
        ])
        matches = repository.search((1.0, 0.0), limit=2)
        self.assertEqual([match.id for match in matches], [3, 2])
        self.assertAlmostEqual(matches[0].score, 1.0)
        self.assertAlmostEqual(matches[1].score, 0.6)
        self.assertEqual(matches[0].metadata, {"source_ref": "fixture:aligned"})


class BaselineMetricTests(unittest.TestCase):
    def test_recall_and_reciprocal_rank_at_k(self) -> None:
        recall, mrr = ranking_metrics([([3, 2, 1], {1, 2}), ([7, 8], {9})], k=2)
        self.assertEqual(recall, 0.25)
        self.assertEqual(mrr, 0.25)
