"""Minimal operator CLI for the M5 ingestion and search workflow."""

import argparse
import json
import os
import sys
from dataclasses import asdict
from pathlib import Path

from .documents import ChunkPolicy, DocumentInputError
from .embeddings import EmbeddingProviderError
from .ingestion import DocumentIngestor, IngestionError, RevisionIndex
from .ollama import DEFAULT_BASE_URL, DEFAULT_MODEL, OllamaEmbeddingProvider
from .qdrant_repository import QdrantVectorRepository
from .retrieval import DenseRetriever, RetrievalError
from .vector_repository import VectorRepositoryError


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", required=True, type=Path, help="Local SQLite manifest path.")
    parser.add_argument("--collection", required=True, help="Dedicated versioned Qdrant collection.")
    parser.add_argument("--corpus", required=True, help="Stable operator-selected corpus ID.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("init", help="Bind a manifest and create a new dedicated collection.")
    ingest = commands.add_parser("ingest", help="Ingest one explicitly approved source.")
    ingest.add_argument("--root", required=True, type=Path, help="Approved corpus directory.")
    ingest.add_argument("--chunk-size", type=int, default=1000)
    ingest.add_argument("--overlap", type=int, default=100)
    ingest.add_argument("source", help="Corpus-relative .txt, .md or .markdown path.")
    delete = commands.add_parser("delete", help="Unpublish one source by its relative path.")
    delete.add_argument("source")
    search = commands.add_parser("search", help="Search only fully published revisions.")
    search.add_argument("query")
    search.add_argument("--top-k", type=int, default=5)
    args = parser.parse_args(argv)

    try:
        dimensions = int(os.environ.get("EMBEDDING_DIMENSIONS", "768"))
        provider = OllamaEmbeddingProvider(
            base_url=os.environ.get("OLLAMA_BASE_URL", DEFAULT_BASE_URL),
            model=os.environ.get("EMBEDDING_MODEL", DEFAULT_MODEL),
            expected_dimensions=dimensions,
            connect_timeout=float(os.environ.get("OLLAMA_CONNECT_TIMEOUT", "5")),
            read_timeout=float(os.environ.get("OLLAMA_READ_TIMEOUT", "60")),
        )
        url = os.environ.get("QDRANT_URL", "http://127.0.0.1:6333")
        repository = QdrantVectorRepository(
            url=url, api_key=os.environ.get("QDRANT_API_KEY", ""),
            collection=args.collection, dimensions=dimensions,
            timeout=int(os.environ.get("QDRANT_TIMEOUT", "5")),
        )
        try:
            index = RevisionIndex(
                args.state, repository, binding=f"{url.rstrip('/')}/{args.collection}", corpus_id=args.corpus,
            )
            if args.command == "init":
                index.initialize(provider.describe_model())
                result = {"status": "ready"}
            elif args.command == "search":
                retriever = DenseRetriever(provider, index, indexed_model=index.indexed_model())
                result = {"matches": [asdict(match) for match in retriever.search(args.query, top_k=args.top_k)]}
            elif args.command == "delete":
                result = asdict(DocumentIngestor(provider, index, root=Path(".")).delete(args.source))
            else:
                policy = ChunkPolicy(size=args.chunk_size, overlap=args.overlap)
                ingestor = DocumentIngestor(provider, index, root=args.root, policy=policy)
                result = asdict(ingestor.ingest(args.source))
        finally:
            repository.close()
    except (DocumentInputError, IngestionError, VectorRepositoryError,
            EmbeddingProviderError, RetrievalError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except ValueError:
        print("error: Invalid numeric service configuration.", file=sys.stderr)
        return 1
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
