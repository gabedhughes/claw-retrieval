"""Backend-independent text embedding contract."""

from dataclasses import dataclass
from typing import Protocol, Sequence


EmbeddingVector = tuple[float, ...]


@dataclass(frozen=True)
class EmbeddingModel:
    name: str
    digest: str
    dimensions: int
    query_prefix: str
    document_prefix: str


class EmbeddingProviderError(Exception):
    """Base for embedding provider failures."""


class EmbeddingConfigurationError(EmbeddingProviderError):
    """Invalid provider settings."""


class EmbeddingInputError(EmbeddingProviderError):
    """Input is invalid or exceeds a request or model limit."""


class EmbeddingTimeoutError(EmbeddingProviderError):
    """A connection or I/O operation timed out."""


class EmbeddingUnavailableError(EmbeddingProviderError):
    """The backend, embedding endpoint, or configured model is unavailable."""


class EmbeddingResponseError(EmbeddingProviderError):
    """The backend response violates the provider contract."""


class EmbeddingProvider(Protocol):
    def encode_query(self, query: str) -> EmbeddingVector:
        """Return one query vector without truncating its input."""
        ...

    def encode_documents(self, inputs: Sequence[str]) -> tuple[EmbeddingVector, ...]:
        """Return one vector per document, in input order, or fail the whole call."""
        ...

    def describe_model(self) -> EmbeddingModel:
        """Return the model identity, verified vector size, and encoding settings."""
        ...
