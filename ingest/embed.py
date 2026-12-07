"""Ingestion phase A: embed every chunk of the corpus into the cache. No Qdrant yet.

Usage:
- python -m ingest.embed --dry-run  -> plan only: how many requests, how long (0 requests)
- python -m ingest.embed            -> embed what is missing; run again to resume after an error
"""

import sys
import time

from app.embeddings import Embedder, EmbeddingError, EmbedStats
from ingest.chunk import Chunk
from ingest.parse import SECTION_SEP
from ingest.preview import chunk_corpus
from ingest.sources import load_sources


def embed_text(title: str, chunk: Chunk) -> str:
    """The exact string sent to the API: 'title › section' gives the chunk its context (Q2)."""
    return f"{title}{SECTION_SEP}{chunk.section}\n\n{chunk.text}"


def corpus_texts() -> list[str]:
    titles = {r.doc_id: r.title for r in load_sources().to_ingest}
    return [embed_text(titles[doc_id], c) for doc_id, cs in chunk_corpus().items() for c in cs]


def print_report(stats: EmbedStats, cached_rows: int, seconds: float) -> None:
    print(
        f"texts: {stats.texts} · from cache: {stats.cache_hits} · real requests: {stats.requests}"
    )
    print(f"cache rows: {cached_rows} · time: {seconds:.0f} s")
    if stats.api_tokens:
        ratio = stats.chars_sent / stats.api_tokens
        print(f"API tokens: {stats.api_tokens:,} · chars/token: {ratio:.2f}")
    elif stats.requests:
        print("API tokens: not reported by the endpoint")


def main() -> None:
    texts = corpus_texts()
    embedder = Embedder()
    cfg = embedder.cfg
    todo = embedder.missing(texts)
    batches = -(-len(todo) // cfg.batch_size)  # ceiling division
    est_tokens = sum(len(t) for t in todo) // 4
    print(f"model {cfg.model} · {cfg.dimensions} dims · batch {cfg.batch_size}")
    print(
        f"chunks: {len(texts)} · already cached: {len(texts) - len(todo)} · to embed: {len(todo)}"
    )
    print(
        f"plan: {batches} request(s), ~{est_tokens:,} tokens, ~{est_tokens / cfg.tokens_per_minute:.0f} min"
    )
    if not todo:
        print("nothing to embed: every chunk is already cached (0 requests)")
        return
    if "--dry-run" in sys.argv:
        return

    start = time.monotonic()
    try:
        embedder.embed(
            texts, on_batch=lambda n, total: print(f"  batch {n}/{total} OK", flush=True)
        )
    except EmbeddingError as e:
        print_report(embedder.stats, embedder.cache.count(), time.monotonic() - start)
        raise SystemExit(
            f"STOPPED: {e}\nFinished batches are cached; run again to resume."
        ) from None
    print_report(embedder.stats, embedder.cache.count(), time.monotonic() - start)


if __name__ == "__main__":
    main()
