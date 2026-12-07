"""Text -> vector with batching, pacing and a SQLite cache.

Design: rag-pipeline.md Q4 (batches, cache) and Q7 (errors); ADR-015 (cache key).
Shared by ingestion (chunks) and, later, the /ask path (questions).
"""

import hashlib
import math
import sqlite3
import time
from array import array
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from openai import OpenAI, OpenAIError

from app.config import ROOT, EmbeddingConfig, get_config, get_settings

CACHE_PATH = ROOT / ".cache" / "embeddings.sqlite"


class EmbeddingError(Exception):
    """A batch could not be embedded; finished batches are already in the cache."""


def text_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class EmbeddingCache:
    """One row per (text hash, model, dims). Vectors stored as float32 bytes."""

    def __init__(self, path: Path = CACHE_PATH) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path)
        self.db.execute(
            """CREATE TABLE IF NOT EXISTS embeddings (
                text_sha256 TEXT NOT NULL,
                model TEXT NOT NULL,
                dims INTEGER NOT NULL,
                vector BLOB NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (text_sha256, model, dims)
            )"""
        )

    def get(self, h: str, model: str, dims: int) -> list[float] | None:
        row = self.db.execute(
            "SELECT vector FROM embeddings WHERE text_sha256 = ? AND model = ? AND dims = ?",
            (h, model, dims),
        ).fetchone()
        return array("f", row[0]).tolist() if row else None

    def put_many(self, items: list[tuple[str, list[float]]], model: str, dims: int) -> None:
        with self.db:  # one transaction: the whole batch is written, or nothing
            self.db.executemany(
                "INSERT OR REPLACE INTO embeddings (text_sha256, model, dims, vector) "
                "VALUES (?, ?, ?, ?)",
                [(h, model, dims, array("f", v).tobytes()) for h, v in items],
            )

    def count(self) -> int:
        return self.db.execute("SELECT COUNT(*) FROM embeddings").fetchone()[0]


@dataclass
class EmbedStats:
    texts: int = 0  # texts asked for
    cache_hits: int = 0  # answered from the cache
    requests: int = 0  # real API requests that succeeded
    api_tokens: int = 0  # tokens reported by the API (0 if it reports none)
    chars_sent: int = 0  # characters of the texts behind api_tokens


def _check_vector(v: list[float], dims: int) -> None:
    """Never cache a broken vector (Q7): wrong size, NaN/inf, or all zeros."""
    if len(v) != dims:
        raise EmbeddingError(f"Vector has {len(v)} dims, expected {dims}")
    if not all(math.isfinite(x) for x in v):
        raise EmbeddingError("Vector contains NaN or inf")
    if not any(v):
        raise EmbeddingError("Vector is all zeros")


class Embedder:
    def __init__(
        self,
        cfg: EmbeddingConfig | None = None,
        cache: EmbeddingCache | None = None,
        client: OpenAI | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.cfg = cfg or get_config().embedding
        self.cache = cache or EmbeddingCache()
        self._client = client  # created on first request, so planning needs no API key
        self.sleep = sleep
        self.stats = EmbedStats()

    @property
    def client(self) -> OpenAI:
        if self._client is None:
            s = get_settings()
            self._client = OpenAI(
                base_url=s.llm_base_url,
                api_key=s.llm_api_key.get_secret_value(),
                timeout=self.cfg.timeout_s,
                max_retries=self.cfg.max_retries,  # SDK retries 429/5xx/timeouts with backoff
            )
        return self._client

    def missing(self, texts: list[str]) -> list[str]:
        """Unique texts that are not cached yet, in first-seen order."""
        m, d = self.cfg.model, self.cfg.dimensions
        unique = dict.fromkeys(texts)
        return [t for t in unique if self.cache.get(text_hash(t), m, d) is None]

    def embed(
        self, texts: list[str], on_batch: Callable[[int, int], None] | None = None
    ) -> list[list[float]]:
        """Vectors in the same order as `texts`. Each batch is cached as soon as it succeeds,
        so a run that stops halfway resumes for free."""
        m, d, size = self.cfg.model, self.cfg.dimensions, self.cfg.batch_size
        todo = self.missing(texts)
        todo_set = set(todo)
        self.stats.texts += len(texts)
        self.stats.cache_hits += sum(t not in todo_set for t in texts)

        batches = [todo[i : i + size] for i in range(0, len(todo), size)]
        for n, batch in enumerate(batches, start=1):
            vectors = self._request(batch)
            self.cache.put_many(
                [(text_hash(t), v) for t, v in zip(batch, vectors, strict=True)], m, d
            )
            if on_batch:
                on_batch(n, len(batches))
            if n < len(batches):
                self._pace(batch)

        result = []
        for t in texts:
            v = self.cache.get(text_hash(t), m, d)
            if v is None:  # should never happen: every missing text was just cached
                raise EmbeddingError("Vector missing from cache after embedding")
            result.append(v)
        return result

    def _request(self, batch: list[str]) -> list[list[float]]:
        try:
            resp = self.client.embeddings.create(
                model=self.cfg.model, input=batch, dimensions=self.cfg.dimensions
            )
        except OpenAIError as e:  # raised only after the SDK's own retries
            raise EmbeddingError(f"Embedding request failed: {type(e).__name__}") from e
        # Map by position: data[].index may be None on this endpoint (seen in practice).
        vectors = [item.embedding for item in resp.data]
        if len(vectors) != len(batch):
            raise EmbeddingError(f"Got {len(vectors)} vectors for {len(batch)} texts")
        for v in vectors:
            _check_vector(v, self.cfg.dimensions)
        self.stats.requests += 1
        tokens = getattr(getattr(resp, "usage", None), "prompt_tokens", None)
        if tokens:
            self.stats.api_tokens += tokens
            self.stats.chars_sent += sum(len(t) for t in batch)
        return vectors

    def _pace(self, batch: list[str]) -> None:
        """Wait so that tokens per minute stay under the configured limit."""
        est_tokens = sum(len(t) for t in batch) / 4  # ~4 chars per token for English
        self.sleep(est_tokens / self.cfg.tokens_per_minute * 60)
