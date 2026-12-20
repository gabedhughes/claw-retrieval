"""Opt-in M4 fixture baseline against the running Ollama and Qdrant stack."""

import json
import math
import os
import unittest
from pathlib import Path
from statistics import median
from time import perf_counter
from uuid import uuid4

from qdrant_client import QdrantClient, models

from claw_retrieval.ollama import DEFAULT_BASE_URL, DEFAULT_MODEL, OllamaEmbeddingProvider
from claw_retrieval.qdrant_repository import QdrantVectorRepository
from claw_retrieval.retrieval import DenseRetriever
from claw_retrieval.vector_repository import VectorRecord
from evaluation.dense_baseline import ranking_metrics


@unittest.skipUnless(
    os.environ.get("CLAW_RUN_RETRIEVAL_INTEGRATION") == "1",
    "set CLAW_RUN_RETRIEVAL_INTEGRATION=1 to run the live M4 fixture baseline",
)
class LiveRetrievalTests(unittest.TestCase):
    def test_semantic_retrieval_and_report_baseline(self) -> None:
        fixture_path = Path(__file__).resolve().parents[1] / "evaluation" / "m4_fixtures.json"
        fixture = json.loads(fixture_path.read_text(encoding="utf-8"))
        provider = OllamaEmbeddingProvider(
            base_url=os.environ.get("OLLAMA_BASE_URL", DEFAULT_BASE_URL),
            model=os.environ.get("EMBEDDING_MODEL", DEFAULT_MODEL),
            connect_timeout=float(os.environ.get("OLLAMA_CONNECT_TIMEOUT", "5")),
            read_timeout=float(os.environ.get("OLLAMA_READ_TIMEOUT", "120")),
        )
        indexed_model = provider.describe_model()
        url = os.environ.get("QDRANT_URL", "http://127.0.0.1:6333")
        key = os.environ["QDRANT_API_KEY"]
        timeout = int(os.environ.get("QDRANT_TIMEOUT", "5"))
        collection = f"claw_m4_test_{uuid4().hex}"
        admin = QdrantClient(
            url=url, api_key=key, timeout=timeout, check_compatibility=False, trust_env=False
        )
        self.addCleanup(admin.close)
        self.assertTrue(admin.create_collection(
            collection_name=collection,
            vectors_config=models.VectorParams(
                size=indexed_model.dimensions, distance=models.Distance.COSINE
            ),
        ))

        def remove_fixture() -> None:
            self.assertTrue(admin.delete_collection(collection))
            self.assertFalse(admin.collection_exists(collection))

        self.addCleanup(remove_fixture)
        repository = QdrantVectorRepository(
            url=url, api_key=key, timeout=timeout, collection=collection,
            dimensions=indexed_model.dimensions,
        )
        self.addCleanup(repository.close)
        retriever = DenseRetriever(provider, repository, indexed_model=indexed_model)
        self.assertEqual(retriever.search("What is stored in this collection?"), ())

        passages = fixture["passages"]
        vectors = provider.encode_documents([passage["text"] for passage in passages])
        records = {
            passage["id"]: VectorRecord(passage["id"], vector, {
                "document_id": passage["document_id"],
                "revision_id": fixture["version"],
                "source_ref": f"fixture:{passage['document_id']}",
                "locator": passage["locator"],
            })
            for passage, vector in zip(passages, vectors, strict=True)
        }
        repository.upsert_batch(list(records.values()))

        top_k = 2
        cases: list[tuple[list[int | str], set[int | str]]] = []
        latencies: list[float] = []
        for query in fixture["queries"]:
            start = perf_counter()
            matches = retriever.search(query["text"], top_k=top_k)
            latencies.append((perf_counter() - start) * 1000)
            self.assertLessEqual(len(matches), top_k)
            scores = [match.score for match in matches]
            self.assertEqual(scores, sorted(scores, reverse=True))
            for match in matches:
                self.assertEqual(match.metadata, records[match.id].metadata)
            cases.append(([match.id for match in matches], set(query["relevant_ids"])))
        recall, mrr = ranking_metrics(cases, k=top_k)
        p95 = sorted(latencies)[math.ceil(0.95 * len(latencies)) - 1]
        print(
            f"\n{fixture['version']}; model={indexed_model.name}; digest={indexed_model.digest}; "
            f"Qdrant={admin.info().version}; Recall@{top_k}={recall:.3f}; MRR@{top_k}={mrr:.3f}; "
            f"warm local latency p50={median(latencies):.1f} ms p95={p95:.1f} ms "
            f"(n={len(latencies)})"
        )
        self.assertEqual(recall, 1.0, "each fixture query must find its labeled passage in the top two")
        self.assertEqual(retriever.search(fixture["unanswerable_query"], min_score=1.0), ())
