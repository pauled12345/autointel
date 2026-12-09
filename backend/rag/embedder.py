"""Gemini embeddings for the knowledge base (see RAG.md section 4.4).

Ingestion embeds with RETRIEVAL_DOCUMENT and queries embed with RETRIEVAL_QUERY.
Mixing the two costs a few points of recall, so the task type is a required
argument rather than a default.
"""

from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor

import httpx

from ai.resilience import CircuitBreaker, TransientError, call_with_retry
from utils.config import settings

logger = logging.getLogger(__name__)

_BASE = "https://generativelanguage.googleapis.com/v1beta"

RETRIEVAL_DOCUMENT = "RETRIEVAL_DOCUMENT"
RETRIEVAL_QUERY = "RETRIEVAL_QUERY"

_breaker = CircuitBreaker(
    threshold=settings.llm_breaker_threshold,
    cooldown_s=settings.llm_breaker_cooldown_s,
)


def embed_one(text: str, *, task_type: str) -> list[float]:
    """Embeds a single string, retrying transient failures like the LLM client."""
    if not text.strip():
        raise ValueError("cannot embed empty text")

    def call() -> list[float]:
        payload = {
            "model": f"models/{settings.embedding_model}",
            "content": {"parts": [{"text": text}]},
            "taskType": task_type,
            "outputDimensionality": settings.embedding_dim,
        }
        try:
            with httpx.Client(timeout=settings.llm_timeout_s) as client:
                response = client.post(
                    f"{_BASE}/models/{settings.embedding_model}:embedContent",
                    params={"key": settings.gemini_api_key},
                    json=payload,
                )
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            raise TransientError(str(exc)) from exc

        if response.status_code in (429, 500, 502, 503, 504):
            raise TransientError(f"embedding endpoint returned HTTP {response.status_code}")
        response.raise_for_status()

        values = response.json()["embedding"]["values"]
        if len(values) != settings.embedding_dim:
            raise ValueError(
                f"embedding model returned {len(values)} dimensions, "
                f"expected {settings.embedding_dim} (EMBEDDING_DIM)"
            )
        return values

    return call_with_retry(call, breaker=_breaker, label="gemini.embed")


BATCH_SIZE = 100  # batchEmbedContents accepts up to 100 requests per call


def _embed_batch(texts: list[str], *, task_type: str) -> list[list[float]]:
    """One batchEmbedContents call: 100 texts for one request's rate-limit cost."""

    def call() -> list[list[float]]:
        model = f"models/{settings.embedding_model}"
        payload = {
            "requests": [
                {
                    "model": model,
                    "content": {"parts": [{"text": text}]},
                    "taskType": task_type,
                    "outputDimensionality": settings.embedding_dim,
                }
                for text in texts
            ]
        }
        try:
            with httpx.Client(timeout=max(settings.llm_timeout_s, 120.0)) as client:
                response = client.post(
                    f"{_BASE}/{model}:batchEmbedContents",
                    params={"key": settings.gemini_api_key},
                    json=payload,
                )
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            raise TransientError(str(exc)) from exc

        if response.status_code in (429, 500, 502, 503, 504):
            raise TransientError(f"batch embedding endpoint returned HTTP {response.status_code}")
        response.raise_for_status()

        vectors = [item["values"] for item in response.json()["embeddings"]]
        if len(vectors) != len(texts):
            raise ValueError(f"asked for {len(texts)} embeddings, got {len(vectors)}")
        for values in vectors:
            if len(values) != settings.embedding_dim:
                raise ValueError(
                    f"embedding model returned {len(values)} dimensions, "
                    f"expected {settings.embedding_dim} (EMBEDDING_DIM)"
                )
        return vectors

    return call_with_retry(call, breaker=_breaker, label="gemini.batch_embed")


def embed_many(
    texts: list[str],
    *,
    task_type: str,
    workers: int = 2,
    on_progress=None,
) -> list[list[float]]:
    """Embeds texts in batches of 100, a few batches at a time.

    Order is preserved; the first failure raises. 9.5k DTC rows take ~96
    requests instead of 9.5k, which is what keeps a full ingest inside the
    free-tier request quota."""
    if not texts:
        return []
    batches = [texts[start : start + BATCH_SIZE] for start in range(0, len(texts), BATCH_SIZE)]
    results: list[list[list[float]]] = [None] * len(batches)  # type: ignore[list-item]

    def run(index: int) -> None:
        results[index] = _embed_batch(batches[index], task_type=task_type)
        if on_progress:
            on_progress(sum(len(batch) for batch, done in zip(batches, results) if done is not None), len(texts))

    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        list(pool.map(run, range(len(batches))))
    return [vector for batch in results for vector in batch]


def to_pgvector(values: list[float]) -> str:
    """pgvector accepts a literal string like '[0.1,0.2,...]'."""
    return "[" + ",".join(f"{value:.6f}" for value in values) + "]"
