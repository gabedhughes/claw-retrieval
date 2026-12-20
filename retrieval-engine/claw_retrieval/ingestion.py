"""Operator ingestion and atomic revision publication for a dedicated collection."""

import json
import math
import re
import sqlite3
from contextlib import closing, contextmanager
from dataclasses import asdict, dataclass
from hashlib import sha256
from pathlib import Path
from typing import Iterator, Literal
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5

from .documents import (
    CHUNKING_VERSION,
    ChunkPolicy,
    DocumentInputError,
    DocumentParser,
    TextMarkdownParser,
    chunk_document,
    read_source,
    source_path,
)
from .embeddings import EmbeddingModel, EmbeddingProvider, EmbeddingProviderError
from .vector_repository import (
    RevisionVectorRepository,
    RepositoryBackendError,
    VectorMatch,
    VectorRecord,
    VectorRepositoryError,
)

_EMBED_BATCH = 32
_DELETE_BATCH = 128
_MAX_DOCUMENTS = 4096


class IngestionError(Exception):
    """A sanitized operator-facing ingestion failure."""


class IngestionEmbeddingError(IngestionError):
    """Could not verify the model or encode the candidate revision."""


class IngestionStorageError(IngestionError):
    """Revision state or the vector store could not complete the operation."""


@dataclass(frozen=True)
class IngestionSummary:
    status: Literal["indexed", "unchanged", "empty", "deleted", "not_found"]
    document_id: str
    revision_id: str | None
    chunks: int
    removed_chunks: int = 0


_SCHEMA = (
    """CREATE TABLE configuration (
        singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
        binding TEXT NOT NULL,
        corpus_id TEXT NOT NULL,
        model TEXT NOT NULL
    )""",
    """CREATE TABLE revisions (
        generation TEXT PRIMARY KEY,
        document_id TEXT NOT NULL,
        pipeline_key TEXT NOT NULL,
        chunks INTEGER NOT NULL CHECK (chunks > 0),
        active INTEGER NOT NULL CHECK (active IN (-1, 0, 1))
    )""",
    "CREATE INDEX revisions_document ON revisions(document_id)",
    "CREATE UNIQUE INDEX revisions_active ON revisions(document_id) WHERE active = 1",
)


class RevisionIndex:
    """Persistent M5 manifest and read-only search view of the vector repository.

    Use a dedicated collection and a shared local manifest for all M5 writers
    and readers of that collection. This is not a corpus authorization layer.
    """

    def __init__(
        self, path: Path, repository: RevisionVectorRepository, *, binding: str, corpus_id: str
    ) -> None:
        if not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", corpus_id):
            raise DocumentInputError("Corpus ID must be 1–64 letters, digits, underscores or hyphens.")
        self._path = path.absolute()
        self._repository = repository
        self._binding = binding
        self._corpus = corpus_id

    @contextmanager
    def _transaction(
        self, *, write: bool = False, initialize: bool = False
    ) -> Iterator[sqlite3.Connection]:
        mode = "rwc" if initialize else "rw" if write else "ro"
        try:
            with closing(sqlite3.connect(
                f"{self._path.as_uri()}?mode={mode}", uri=True, timeout=5, isolation_level=None
            )) as connection:
                # Rollback-journal mode makes publication wait for readers of
                # the prior active set before any subsequent cleanup can begin.
                if connection.execute("PRAGMA journal_mode").fetchone() != ("delete",):
                    raise RepositoryBackendError("The M5 manifest requires SQLite DELETE journal mode.")
                connection.execute("BEGIN IMMEDIATE" if write else "BEGIN")
                yield connection
                connection.commit()
                # Closing on an exception rolls back any uncommitted changes.
        except sqlite3.Error:
            raise RepositoryBackendError("Could not access or commit the M5 revision manifest.") from None

    def initialize(self, model: EmbeddingModel) -> None:
        """Bind a new manifest to a fresh, dedicated collection."""
        with self._transaction(write=True, initialize=True) as db:
            if db.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'configuration'"
            ).fetchone():
                if self._read_model(db) != model:
                    raise RepositoryBackendError("The manifest uses a different embedding model.")
                self._repository.validate_collection()
                return
            for statement in _SCHEMA:
                db.execute(statement)
            if not self._repository.initialize_collection():
                raise RepositoryBackendError("M5 initialization requires a new, dedicated collection.")
            db.execute("INSERT INTO configuration VALUES (1, ?, ?, ?)", (
                self._binding, self._corpus, json.dumps(asdict(model)),
            ))

    def _read_model(self, db: sqlite3.Connection) -> EmbeddingModel:
        settings = db.execute(
            "SELECT binding, corpus_id, model FROM configuration WHERE singleton = 1"
        ).fetchone()
        if settings is None or settings[:2] != (self._binding, self._corpus):
            raise RepositoryBackendError("The manifest is not bound to this collection and corpus.")
        try:
            return EmbeddingModel(**json.loads(settings[2]))
        except (TypeError, ValueError):
            raise RepositoryBackendError("The manifest has an invalid embedding model.") from None

    def indexed_model(self) -> EmbeddingModel:
        with self._transaction() as db:
            return self._read_model(db)

    def search(self, vector: tuple[float, ...], *, limit: int) -> tuple[VectorMatch, ...]:
        with self._transaction() as db:
            self._read_model(db)
            active = tuple(row[0] for row in db.execute(
                "SELECT generation FROM revisions WHERE active = 1 ORDER BY generation"
            ))
            return self._repository.search_active(vector, limit=limit, generations=active)

    def _clean(self, db: sqlite3.Connection, document_id: str, *, include_staged: bool) -> int:
        removed = 0
        # -1 is retired, 0 is staged, 1 is published.
        rows = db.execute(
            "SELECT generation, chunks FROM revisions WHERE document_id = ? AND active <= ?",
            (document_id, 0 if include_staged else -1),
        ).fetchall()
        for generation, count in rows:
            for start in range(0, count, _DELETE_BATCH):
                end = min(start + _DELETE_BATCH, count)
                ids = [_point_id(generation, position) for position in range(start, end)]
                self._repository.delete_batch(ids)
            db.execute("DELETE FROM revisions WHERE generation = ?", (generation,))
            removed += count
        return removed


def _point_id(generation: str, index: int) -> str:
    return str(uuid5(UUID(generation), str(index)))


class DocumentIngestor:
    def __init__(
        self, provider: EmbeddingProvider, index: RevisionIndex, *, root: Path,
        policy: ChunkPolicy = ChunkPolicy(), parser: DocumentParser | None = None,
    ) -> None:
        self._provider = provider
        self._index = index
        self._root = root
        self._policy = policy
        self._parser = parser if parser is not None else TextMarkdownParser()

    def _document_id(self, source: str) -> str:
        return str(uuid5(NAMESPACE_URL, f"claw-retrieval:{self._index._corpus}/{source}"))

    def ingest(self, source: str) -> IngestionSummary:
        path = source_path(source)
        document_id = self._document_id(path.as_posix())
        data = read_source(self._root, path)
        revision_id = sha256(data).hexdigest()
        document = self._parser.parse(path, data)
        passages = chunk_document(document, self._policy)
        if not passages:
            return IngestionSummary("empty", document_id, revision_id, 0)

        try:
            model = self._provider.describe_model()
        except EmbeddingProviderError as exc:
            raise IngestionEmbeddingError("Could not verify the embedding model.") from exc
        pipeline_key = json.dumps([
            revision_id, self._parser.version, CHUNKING_VERSION, self._policy.size,
            self._policy.overlap, asdict(model),
        ], sort_keys=True)
        logical_revision = uuid5(UUID(document_id), pipeline_key)
        generation = str(uuid4())
        index = self._index
        try:
            with index._transaction(write=True) as db:
                if index._read_model(db) != model:
                    raise IngestionEmbeddingError("Embedding model changed; rebuild into a new collection.")
                index._repository.validate_collection()
                removed = index._clean(db, document_id, include_staged=True)
                active = db.execute(
                    "SELECT pipeline_key FROM revisions WHERE document_id = ? AND active = 1",
                    (document_id,),
                ).fetchone()
                if active == (pipeline_key,):
                    return IngestionSummary("unchanged", document_id, revision_id, len(passages), removed)
                if active is None and db.execute(
                    "SELECT count(DISTINCT document_id) FROM revisions"
                ).fetchone()[0] >= _MAX_DOCUMENTS:
                    raise IngestionStorageError("This manifest already contains 4096 documents.")
                # Commit the candidate and all recoverable point IDs before the first upsert.
                db.execute("INSERT INTO revisions VALUES (?, ?, ?, ?, 0)", (
                    generation, document_id, pipeline_key, len(passages),
                ))

            with index._transaction(write=True) as db:
                if not db.execute(
                    "SELECT 1 FROM revisions WHERE generation = ? AND active = 0", (generation,),
                ).fetchone():
                    raise IngestionStorageError("This ingestion was superseded; retry if needed.")
                for start in range(0, len(passages), _EMBED_BATCH):
                    batch = passages[start:start + _EMBED_BATCH]
                    vectors = self._encode([passage.text for passage in batch], model.dimensions)
                    records: list[VectorRecord] = []
                    for position, (passage, vector) in enumerate(zip(batch, vectors, strict=True), start):
                        chunk_id = str(uuid5(logical_revision, str(position)))
                        records.append(VectorRecord(_point_id(generation, position), vector, {
                            "corpus_id": index._corpus,
                            "document_id": document_id,
                            "revision_id": revision_id,
                            "chunk_id": chunk_id,
                            "passage_id": chunk_id,
                            "chunking_version": CHUNKING_VERSION,
                            "title": document.title,
                            "source_ref": path.as_posix(),
                            "section_path": list(passage.headings),
                            "locator": {
                                "kind": "text_range", "start_char": passage.start,
                                "end_char": passage.end, "start_line": passage.start_line,
                                "end_line": passage.end_line,
                            },
                            "chunk_index": position,
                            "text": passage.text,
                            "embedding_model": model.name,
                            "embedding_digest": model.digest,
                            "ingestion_generation": generation,
                        }))
                    index._repository.upsert_batch(records)
                db.execute("UPDATE revisions SET active = -1 WHERE document_id = ? AND active = 1", (
                    document_id,
                ))
                db.execute("UPDATE revisions SET active = 1 WHERE generation = ?", (generation,))
        except VectorRepositoryError as exc:
            raise IngestionStorageError(
                "Ingestion storage failed; retry with the same manifest and source."
            ) from exc

        stale = self._cleanup(document_id)
        return IngestionSummary("indexed", document_id, revision_id, len(passages), removed + stale)

    def _encode(self, texts: list[str], dimensions: int) -> tuple[tuple[float, ...], ...]:
        try:
            vectors = self._provider.encode_documents(texts)
        except EmbeddingProviderError as exc:
            raise IngestionEmbeddingError("Could not embed the candidate revision.") from exc
        if len(vectors) != len(texts) or any(
            len(vector) != dimensions or not any(vector) or any(
                isinstance(value, bool) or not isinstance(value, (int, float))
                or not -math.inf < value < math.inf for value in vector
            )
            for vector in vectors
        ):
            raise IngestionEmbeddingError("The provider returned invalid document vectors.")
        return vectors

    def _cleanup(self, document_id: str) -> int:
        try:
            with self._index._transaction(write=True) as db:
                return self._index._clean(db, document_id, include_staged=False)
        except VectorRepositoryError as exc:
            raise IngestionStorageError(
                "Revision state was published but cleanup failed; retry the same operation."
            ) from exc

    def delete(self, source: str) -> IngestionSummary:
        """Unpublish an explicitly removed source, even when its file no longer exists."""
        document_id = self._document_id(source_path(source).as_posix())
        try:
            with self._index._transaction(write=True) as db:
                self._index._read_model(db)
                unpublished = db.execute(
                    "UPDATE revisions SET active = -1 WHERE document_id = ? AND active >= 0",
                    (document_id,),
                ).rowcount
        except VectorRepositoryError as exc:
            raise IngestionStorageError("Could not unpublish the document; retry deletion.") from exc
        removed = self._cleanup(document_id)
        return IngestionSummary(
            "deleted" if unpublished or removed else "not_found", document_id, None, 0, removed
        )
