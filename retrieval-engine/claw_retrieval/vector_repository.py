"""Backend-neutral storage for precomputed dense vectors."""

from dataclasses import dataclass, field
from typing import Protocol, Sequence, Union

PointId = int | str
JsonValue = Union[None, bool, int, float, str, list["JsonValue"], dict[str, "JsonValue"]]
MAX_SEARCH_RESULTS = 20


@dataclass(frozen=True)
class VectorRecord:
    id: PointId
    vector: tuple[float, ...]
    metadata: dict[str, JsonValue] = field(default_factory=dict)


@dataclass(frozen=True)
class VectorMatch:
    id: PointId
    score: float
    metadata: dict[str, JsonValue]


class VectorRepositoryError(Exception):
    """Base for vector repository failures."""


class RepositoryConfigurationError(VectorRepositoryError):
    """Invalid repository settings."""


class RepositoryInputError(VectorRepositoryError):
    """Invalid ID, vector, metadata, or batch."""


class CollectionSchemaError(VectorRepositoryError):
    """An existing collection cannot store the expected vectors."""


class RepositoryTimeoutError(VectorRepositoryError):
    """An operation timed out or did not complete within the wait budget."""


class RepositoryBackendError(VectorRepositoryError):
    """The backend rejected an operation or returned an invalid response."""


class VectorSearch(Protocol):
    def search(self, vector: tuple[float, ...], *, limit: int) -> tuple[VectorMatch, ...]:
        """Read nearest records in descending cosine similarity order."""
        ...


class VectorRepository(VectorSearch, Protocol):
    def initialize_collection(self) -> bool:
        """Validate the schema and return True only if this call created the collection."""
        ...

    def validate_collection(self) -> None:
        """Require an existing collection with the configured schema."""
        ...

    def upsert(self, record: VectorRecord) -> None:
        """Insert or replace a record and wait for the write to complete."""
        ...

    def upsert_batch(self, records: Sequence[VectorRecord]) -> None:
        """Insert or replace a batch and wait for completion."""
        ...

    def get(self, record_id: PointId) -> VectorRecord | None:
        """Return the stored record, or None if the ID does not exist."""
        ...

    def delete(self, record_id: PointId) -> None:
        """Delete a record by ID and wait for completion."""
        ...


class RevisionVectorRepository(VectorRepository, Protocol):
    """Additional storage operations used by the M5 revision view."""

    def delete_batch(self, record_ids: Sequence[PointId]) -> None:
        """Delete up to 128 IDs and wait for completion."""
        ...

    def search_active(
        self, vector: tuple[float, ...], *, limit: int, generations: Sequence[str]
    ) -> tuple[VectorMatch, ...]:
        """Apply the generation allowlist before ranking; an empty list matches nothing."""
        ...
