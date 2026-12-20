"""Ollama adapter for the M1 text embedding model."""

import http.client
import json
import math
import re
from typing import Sequence
from urllib.parse import urlsplit

from .embeddings import (
    EmbeddingConfigurationError,
    EmbeddingInputError,
    EmbeddingModel,
    EmbeddingResponseError,
    EmbeddingTimeoutError,
    EmbeddingUnavailableError,
    EmbeddingVector,
)


DEFAULT_BASE_URL = "http://127.0.0.1:11434"
DEFAULT_MODEL = "embeddinggemma-2:270m"
_QUERY_PREFIX = "task: search result | query: "
_DOCUMENT_PREFIX = "title: none | text: "
_MAX_BATCH_SIZE = 32
_MAX_TEXT_BYTES = 32 * 1024
_MAX_RESPONSE_BYTES = 8 * 1024 * 1024
_DIGEST = re.compile(r"(?:sha256:)?([0-9a-f]{64})")


class OllamaEmbeddingProvider:
    def __init__(
        self,
        *,
        base_url: str = DEFAULT_BASE_URL,
        model: str = DEFAULT_MODEL,
        expected_dimensions: int = 768,
        connect_timeout: float = 5.0,
        read_timeout: float = 60.0,
    ) -> None:
        try:
            url = urlsplit(base_url)
            host = url.hostname
            port = url.port
        except ValueError:
            raise EmbeddingConfigurationError("Invalid Ollama URL.") from None
        if (
            url.scheme not in ("http", "https")
            or not host
            or url.username is not None
            or url.path not in ("", "/")
            or url.query
            or url.fragment
            or any(char.isspace() or ord(char) < 32 for char in base_url)
            or port == 0
        ):
            raise EmbeddingConfigurationError("Ollama URL must be an HTTP(S) origin.")
        if not model or any(char.isspace() for char in model):
            raise EmbeddingConfigurationError("Set a nonempty Ollama model name.")
        if type(expected_dimensions) is not int or expected_dimensions < 1:
            raise EmbeddingConfigurationError("Expected dimensions must be a positive integer.")
        for name, timeout in (("connect_timeout", connect_timeout), ("read_timeout", read_timeout)):
            if not math.isfinite(timeout) or timeout <= 0:
                raise EmbeddingConfigurationError(f"{name} must be finite and positive.")

        self._connection_type = (
            http.client.HTTPSConnection if url.scheme == "https" else http.client.HTTPConnection
        )
        self._host = host
        self._port = port
        self._model = model if ":" in model.rsplit("/", 1)[-1] else f"{model}:latest"
        self._dimensions = expected_dimensions
        self._connect_timeout = connect_timeout
        self._read_timeout = read_timeout

    def encode_query(self, query: str) -> EmbeddingVector:
        return self._embed(self._format_text(query, _QUERY_PREFIX), count=1)[0]

    def encode_documents(self, inputs: Sequence[str]) -> tuple[EmbeddingVector, ...]:
        if not isinstance(inputs, Sequence) or isinstance(inputs, (str, bytes)):
            raise EmbeddingInputError("Supply a sequence of documents, not a single string.")
        if not 1 <= len(inputs) <= _MAX_BATCH_SIZE:
            raise EmbeddingInputError(f"Supply a sequence of 1 to {_MAX_BATCH_SIZE} documents.")
        texts = [self._format_text(text, _DOCUMENT_PREFIX) for text in inputs]
        return self._embed(texts, count=len(texts))

    def describe_model(self) -> EmbeddingModel:
        models = self._request("/api/tags").get("models")
        if not isinstance(models, list):
            raise EmbeddingResponseError("Ollama returned an invalid model list.")
        for entry in models:
            if not isinstance(entry, dict) or not isinstance(entry.get("name"), str):
                raise EmbeddingResponseError("Ollama returned an invalid model entry.")
            if entry["name"] == self._model:
                digest = entry.get("digest")
                match = _DIGEST.fullmatch(digest) if isinstance(digest, str) else None
                if match is None:
                    raise EmbeddingResponseError("Ollama returned an invalid model digest.")
                sample = self.encode_query("Embedding dimension check.")
                return EmbeddingModel(
                    self._model, match[1], len(sample), _QUERY_PREFIX, _DOCUMENT_PREFIX
                )
        raise EmbeddingUnavailableError("The configured Ollama model is not installed.")

    @staticmethod
    def _format_text(text: str, prefix: str) -> str:
        if not isinstance(text, str):
            raise EmbeddingInputError("Embedding inputs must be strings.")
        if len(text) > _MAX_TEXT_BYTES - len(prefix):
            raise EmbeddingInputError("Embedding input exceeds the 32 KiB text limit.")
        if not text or text.isspace():
            raise EmbeddingInputError("Embedding inputs must be nonblank.")
        formatted = prefix + text
        try:
            size = len(formatted.encode("utf-8"))
        except UnicodeEncodeError:
            raise EmbeddingInputError("Embedding input must be valid UTF-8 text.") from None
        if size > _MAX_TEXT_BYTES:
            raise EmbeddingInputError("Embedding input exceeds the 32 KiB text limit.")
        return formatted

    def _embed(self, inputs: str | list[str], *, count: int) -> tuple[EmbeddingVector, ...]:
        result = self._request(
            "/api/embed", {"model": self._model, "input": inputs, "truncate": False}
        )
        if result.get("model") != self._model:
            raise EmbeddingResponseError("Ollama returned a different or missing model name.")
        vectors = result.get("embeddings")
        if not isinstance(vectors, list) or len(vectors) != count:
            raise EmbeddingResponseError("Ollama returned an unexpected number of vectors.")
        return tuple(self._validate_vector(vector) for vector in vectors)

    def _validate_vector(self, vector: object) -> EmbeddingVector:
        if not isinstance(vector, list) or len(vector) != self._dimensions:
            raise EmbeddingResponseError("Ollama returned an unexpected vector dimension.")
        numbers: list[float] = []
        for value in vector:
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise EmbeddingResponseError("Ollama returned a nonnumeric vector value.")
            try:
                number = float(value)
            except OverflowError:
                raise EmbeddingResponseError("Ollama returned an out-of-range vector value.") from None
            if not math.isfinite(number):
                raise EmbeddingResponseError("Ollama returned a nonfinite vector value.")
            numbers.append(number)
        return tuple(numbers)

    def _request(self, path: str, payload: dict[str, object] | None = None) -> dict[str, object]:
        method = "POST" if payload is not None else "GET"
        body = json.dumps(payload).encode("utf-8") if payload is not None else None
        headers = {"Accept": "application/json"}
        if body is not None:
            headers["Content-Type"] = "application/json"
        connection = self._connection_type(self._host, self._port, timeout=self._connect_timeout)
        phase = "connect"
        try:
            connection.connect()
            if connection.sock is None:
                raise EmbeddingUnavailableError("Ollama connection did not open a socket.")
            connection.sock.settimeout(self._read_timeout)
            phase = "write"
            connection.request(method, path, body=body, headers=headers)
            phase = "read"
            with connection.getresponse() as response:
                if payload is not None and response.status in (400, 413):
                    raise EmbeddingInputError("Ollama rejected the input; check model context limits.")
                if response.status != 200:
                    raise EmbeddingUnavailableError(f"Ollama request failed (HTTP {response.status}).")
                raw = response.read(_MAX_RESPONSE_BYTES + 1)
        except TimeoutError as exc:
            timeout = self._connect_timeout if phase == "connect" else self._read_timeout
            raise EmbeddingTimeoutError(
                f"Ollama {phase} timed out after {timeout:g}s ({method} {path})."
            ) from exc
        except (OSError, http.client.HTTPException):
            raise EmbeddingUnavailableError("Ollama connection failed.") from None
        finally:
            connection.close()

        if len(raw) > _MAX_RESPONSE_BYTES:
            raise EmbeddingResponseError("Ollama response exceeds the 8 MiB limit.")
        try:
            result = json.loads(raw)
        except (ValueError, RecursionError):
            raise EmbeddingResponseError("Ollama returned invalid JSON.") from None
        if not isinstance(result, dict):
            raise EmbeddingResponseError("Ollama response must be a JSON object.")
        return result
