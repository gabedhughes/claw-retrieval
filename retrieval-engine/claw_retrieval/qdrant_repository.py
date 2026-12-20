"""Qdrant REST implementation of the vector repository."""

import json
import math
import re
from contextlib import contextmanager
from typing import Iterator, Sequence
from urllib.parse import urlsplit
from uuid import UUID

from httpx import TimeoutException
from qdrant_client import QdrantClient, models
from qdrant_client.common.client_exceptions import ResourceExhaustedResponse
from qdrant_client.http.exceptions import ResponseHandlingException, UnexpectedResponse

from .vector_repository import (
    MAX_SEARCH_RESULTS,
    CollectionSchemaError,
    PointId,
    RepositoryBackendError,
    RepositoryConfigurationError,
    RepositoryInputError,
    RepositoryTimeoutError,
    VectorMatch,
    VectorRecord,
)


_MAX_BATCH = 128
_MAX_METADATA_BYTES = 64 * 1024
_MAX_FLOAT32 = float.fromhex("0x1.fffffep+127")


class QdrantVectorRepository:
    def __init__(
        self,
        *,
        url: str,
        api_key: str,
        collection: str,
        dimensions: int,
        timeout: int = 5,
    ) -> None:
        try:
            endpoint = urlsplit(url)
            port = endpoint.port
        except ValueError:
            raise RepositoryConfigurationError("Invalid Qdrant URL.") from None
        if (
            endpoint.scheme not in ("http", "https")
            or not endpoint.hostname
            or endpoint.username is not None
            or endpoint.path not in ("", "/")
            or endpoint.query
            or endpoint.fragment
            or port == 0
            or any(char.isspace() or ord(char) < 32 for char in url)
        ):
            raise RepositoryConfigurationError("Qdrant URL must be an HTTP(S) origin.")
        if not api_key or not all(33 <= ord(char) <= 126 for char in api_key):
            raise RepositoryConfigurationError("Supply a nonempty Qdrant API key.")
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,255}", collection):
            raise RepositoryConfigurationError("Invalid Qdrant collection name.")
        if type(dimensions) is not int or not 1 <= dimensions <= 65535:
            raise RepositoryConfigurationError("Vector dimensions must be between 1 and 65535.")
        if type(timeout) is not int or timeout < 1:
            raise RepositoryConfigurationError("Qdrant timeout must be a positive integer.")
        self._collection = collection
        self._dimensions = dimensions
        self._timeout = timeout
        # Validate compatibility in the opt-in acceptance test, not via an
        # implicit SDK version request at construction time.
        self._client = QdrantClient(
            url=url, api_key=api_key, timeout=timeout, check_compatibility=False, trust_env=False
        )

    def close(self) -> None:
        self._client.close()

    def initialize_collection(self) -> bool:
        created = False
        with self._request("initialize collection"):
            if not self._client.collection_exists(self._collection):
                try:
                    created = self._client.create_collection(
                        collection_name=self._collection,
                        vectors_config=models.VectorParams(
                            size=self._dimensions, distance=models.Distance.COSINE
                        ),
                        timeout=self._timeout,
                    )
                except UnexpectedResponse as exc:
                    # Another caller can create the collection after our check.
                    # Never treat the conflict as success without validation.
                    if exc.status_code != 409:
                        raise
                else:
                    if not created:
                        raise RepositoryBackendError("Qdrant did not confirm collection creation.")
        self.validate_collection()
        return created

    def validate_collection(self) -> None:
        with self._request("inspect collection"):
            config = self._client.get_collection(self._collection).config.params
        vectors = config.vectors
        if (
            not isinstance(vectors, models.VectorParams)
            or vectors.size != self._dimensions
            or vectors.distance != models.Distance.COSINE
            or vectors.datatype not in (None, models.Datatype.FLOAT32)
            or vectors.multivector_config is not None
            or config.sparse_vectors
        ):
            raise CollectionSchemaError(
                f"Expected one unnamed {self._dimensions}-dimensional float32 cosine vector "
                "and no sparse vectors."
            )

    def upsert(self, record: VectorRecord) -> None:
        self.upsert_batch([record])

    def upsert_batch(self, records: Sequence[VectorRecord]) -> None:
        if not 1 <= len(records) <= _MAX_BATCH:
            raise RepositoryInputError(f"Supply 1 to {_MAX_BATCH} vector records.")
        points: list[models.PointStruct] = []
        ids: set[PointId] = set()
        for record in records:
            point_id = self._point_id(record.id)
            if point_id in ids:
                raise RepositoryInputError("Duplicate record ID in batch.")
            ids.add(point_id)
            vector = self._vector(record.vector)
            if not isinstance(record.metadata, dict) or not all(
                isinstance(key, str) for key in record.metadata
            ):
                raise RepositoryInputError("Vector metadata must be a JSON object.")
            try:
                metadata_size = len(json.dumps(record.metadata, allow_nan=False))
            except (TypeError, ValueError, RecursionError):
                raise RepositoryInputError("Vector metadata must contain valid JSON values.") from None
            if metadata_size > _MAX_METADATA_BYTES:
                raise RepositoryInputError("Vector metadata exceeds the 64 KiB limit.")
            points.append(models.PointStruct(id=point_id, vector=list(vector), payload=record.metadata))
        self.validate_collection()
        with self._request("upsert records"):
            result = self._client.upsert(
                collection_name=self._collection, points=points, wait=True, timeout=self._timeout
            )
        self._require_completed(result)

    def get(self, record_id: PointId) -> VectorRecord | None:
        point_id = self._point_id(record_id)
        self.validate_collection()
        with self._request("retrieve record"):
            records = self._client.retrieve(
                collection_name=self._collection, ids=[point_id], with_payload=True, with_vectors=True
            )
        if not records:
            return None
        if len(records) != 1 or records[0].id != point_id:
            raise RepositoryBackendError("Qdrant returned an unexpected record ID or count.")
        record = records[0]
        try:
            vector = self._vector(record.vector)
        except RepositoryInputError:
            raise RepositoryBackendError("Qdrant returned an invalid stored vector.") from None
        return VectorRecord(point_id, vector, record.payload or {})

    def delete(self, record_id: PointId) -> None:
        self.delete_batch([record_id])

    def delete_batch(self, record_ids: Sequence[PointId]) -> None:
        if not 1 <= len(record_ids) <= _MAX_BATCH:
            raise RepositoryInputError(f"Supply 1 to {_MAX_BATCH} record IDs.")
        ids = [self._point_id(record_id) for record_id in record_ids]
        self.validate_collection()
        with self._request("delete record"):
            result = self._client.delete(
                collection_name=self._collection,
                points_selector=models.PointIdsList(points=ids),
                wait=True,
                timeout=self._timeout,
            )
        self._require_completed(result)

    def search(self, vector: tuple[float, ...], *, limit: int) -> tuple[VectorMatch, ...]:
        return self._search(vector, limit=limit, generations=None)

    def search_active(
        self, vector: tuple[float, ...], *, limit: int, generations: Sequence[str]
    ) -> tuple[VectorMatch, ...]:
        return self._search(vector, limit=limit, generations=generations)

    def _search(
        self, vector: tuple[float, ...], *, limit: int, generations: Sequence[str] | None
    ) -> tuple[VectorMatch, ...]:
        if type(limit) is not int or not 1 <= limit <= MAX_SEARCH_RESULTS:
            raise RepositoryInputError(f"Search limit must be between 1 and {MAX_SEARCH_RESULTS}.")
        query = self._vector(vector)
        if not any(query):
            raise RepositoryInputError("Cosine similarity requires a nonzero query vector.")
        self.validate_collection()
        query_filter = None
        if generations is not None:
            if not generations:
                return ()
            query_filter = models.Filter(must=[
                models.FieldCondition(
                    key="ingestion_generation", match=models.MatchAny(any=list(generations))
                )
            ])
        with self._request("search records"):
            points = self._client.query_points(
                collection_name=self._collection,
                query=list(query),
                limit=limit,
                with_payload=True,
                with_vectors=False,
                timeout=self._timeout,
                query_filter=query_filter,
            ).points
        if len(points) > limit or any(not math.isfinite(point.score) for point in points):
            raise RepositoryBackendError("Qdrant returned invalid search results.")
        if generations is not None and any(
            (point.payload or {}).get("ingestion_generation") not in generations for point in points
        ):
            raise RepositoryBackendError("Qdrant returned a record outside the active revisions.")
        ranked = sorted(points, key=lambda point: point.score, reverse=True)
        return tuple(VectorMatch(point.id, point.score, point.payload or {}) for point in ranked)

    @staticmethod
    def _require_completed(result: models.UpdateResult) -> None:
        if result.status != models.UpdateStatus.COMPLETED:
            raise RepositoryTimeoutError(
                "Qdrant did not confirm write completion; the operation may still be applied."
            )

    @staticmethod
    def _point_id(value: PointId) -> PointId:
        if type(value) is int and 0 <= value < 2**64:
            return value
        if isinstance(value, str):
            try:
                return str(UUID(value))
            except ValueError:
                pass
        raise RepositoryInputError("Record ID must be an unsigned 64-bit integer or UUID string.")

    def _vector(self, value: object) -> tuple[float, ...]:
        if not isinstance(value, (list, tuple)) or len(value) != self._dimensions:
            raise RepositoryInputError(f"Expected a dense vector of dimension {self._dimensions}.")
        vector: list[float] = []
        for number in value:
            if (
                isinstance(number, bool)
                or not isinstance(number, (float, int))
                or not -_MAX_FLOAT32 <= number <= _MAX_FLOAT32
                or not math.isfinite(number)
            ):
                raise RepositoryInputError("Vector values must be finite float32-compatible numbers.")
            vector.append(float(number))
        return tuple(vector)

    @contextmanager
    def _request(self, operation: str) -> Iterator[None]:
        try:
            yield
        except UnexpectedResponse as exc:
            if exc.status_code in (408, 504):
                raise RepositoryTimeoutError(f"Qdrant {operation} timed out.") from None
            raise RepositoryBackendError(
                f"Qdrant could not {operation} (HTTP {exc.status_code})."
            ) from None
        except ResponseHandlingException as exc:
            if isinstance(exc.source, (TimeoutException, TimeoutError)):
                raise RepositoryTimeoutError(
                    f"Qdrant {operation} timed out (configured timeout: {self._timeout}s)."
                ) from None
            raise RepositoryBackendError(f"Qdrant could not {operation}.") from None
        except ResourceExhaustedResponse:
            raise RepositoryBackendError(f"Qdrant could not {operation} (HTTP 429).") from None
