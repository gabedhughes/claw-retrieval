"""Read-only dense retrieval over a trusted, single-corpus collection."""

import math

from .embeddings import EmbeddingInputError, EmbeddingModel, EmbeddingProvider, EmbeddingProviderError
from .vector_repository import MAX_SEARCH_RESULTS, VectorMatch, VectorRepository, VectorRepositoryError

_MAX_QUERY_BYTES = 32 * 1024


class RetrievalError(Exception):
    """Base for dense retrieval failures."""


class RetrievalInputError(RetrievalError):
    """Invalid query or search parameters."""


class RetrievalModelMismatchError(RetrievalError):
    """The query provider does not match the model that built the index."""


class RetrievalEmbeddingError(RetrievalError):
    """The query could not be embedded or the provider returned an invalid vector."""


class RetrievalStorageError(RetrievalError):
    """The vector repository could not perform the search."""


class DenseRetriever:
    def __init__(
        self, provider: EmbeddingProvider, repository: VectorRepository, *, indexed_model: EmbeddingModel
    ) -> None:
        try:
            model = provider.describe_model()
        except EmbeddingProviderError as exc:
            raise RetrievalEmbeddingError("Could not verify the query embedding model.") from exc
        if model != indexed_model or indexed_model.dimensions < 1:
            raise RetrievalModelMismatchError("Query embedding model does not match the index.")

        self._provider = provider
        self._repository = repository
        self._dimensions = indexed_model.dimensions

    def search(
        self, query: str, *, top_k: int = 5, min_score: float | None = None
    ) -> tuple[VectorMatch, ...]:
        if not isinstance(query, str) or not query or query.isspace():
            raise RetrievalInputError("Query must be nonblank text.")
        if len(query) > _MAX_QUERY_BYTES:
            raise RetrievalInputError("Query exceeds the 32 KiB UTF-8 text limit.")
        try:
            query_bytes = query.encode("utf-8")
        except UnicodeEncodeError:
            raise RetrievalInputError("Query must be valid UTF-8 text.") from None
        if len(query_bytes) > _MAX_QUERY_BYTES:
            raise RetrievalInputError("Query exceeds the 32 KiB UTF-8 text limit.")
        if type(top_k) is not int or not 1 <= top_k <= MAX_SEARCH_RESULTS:
            raise RetrievalInputError(f"top_k must be between 1 and {MAX_SEARCH_RESULTS}.")
        if min_score is not None and (
            isinstance(min_score, bool)
            or not isinstance(min_score, (int, float))
            or not -1.0 <= min_score <= 1.0
        ):
            raise RetrievalInputError("min_score must be a finite cosine score between -1 and 1.")
        try:
            vector = self._provider.encode_query(query)
        except EmbeddingInputError as exc:
            raise RetrievalInputError("The embedding provider rejected the query input.") from exc
        except EmbeddingProviderError as exc:
            raise RetrievalEmbeddingError("Could not embed the query.") from exc
        if (
            len(vector) != self._dimensions
            or any(
                isinstance(value, bool) or not isinstance(value, (int, float))
                or not -math.inf < value < math.inf
                for value in vector
            )
            or not any(vector)
        ):
            raise RetrievalEmbeddingError("Query embedding has the wrong dimensions or invalid values.")

        try:
            matches = self._repository.search(vector, limit=top_k)
        except VectorRepositoryError as exc:
            raise RetrievalStorageError("Could not search the vector repository.") from exc
        if min_score is None:
            return matches
        return tuple(match for match in matches if match.score >= min_score)
