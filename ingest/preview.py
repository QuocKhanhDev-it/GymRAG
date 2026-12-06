"""Preview parsing + chunking of the whole corpus. No API call, no cost.

Usage:
- python -m ingest.preview                      -> statistics per document
- python -m ingest.preview issn-protein-2017 3  -> first 3 chunks of one document
"""

import statistics
import sys

from app.config import get_config
from ingest.chunk import Chunk, chunk_document
from ingest.parse import parse_jats
from ingest.sources import RAW_DIR, load_sources, raw_file_for


def chunk_corpus() -> dict[str, list[Chunk]]:
    cfg = get_config().chunking
    result = {}
    for record in load_sources().to_ingest:
        sections = parse_jats(raw_file_for(record.doc_id, RAW_DIR))
        result[record.doc_id] = chunk_document(record.doc_id, sections, **cfg.model_dump())
    return result


def print_stats(corpus: dict[str, list[Chunk]]) -> None:
    cfg = get_config().chunking
    print(f"{'doc_id':<36}{'chunks':>7}{'avg':>7}{'min':>7}{'max':>7}")
    for doc_id, chunks in corpus.items():
        sizes = [len(c.text) for c in chunks]
        avg = statistics.mean(sizes)
        print(f"{doc_id:<36}{len(chunks):>7}{avg:>7.0f}{min(sizes):>7}{max(sizes):>7}")
    sizes = [len(c.text) for chunks in corpus.values() for c in chunks]
    small = sum(s < cfg.min_chars for s in sizes)
    print(f"\nTOTAL: {len(sizes)} chunks from {len(corpus)} documents")
    print(f"chars per chunk: avg {statistics.mean(sizes):.0f}, max {max(sizes)}")
    print(f"chunks under {cfg.min_chars} chars: {small}")
    print(f"rough estimate (~4 chars/token): {sum(sizes) // 4:,} tokens to embed")


def print_chunks(chunks: list[Chunk], n: int) -> None:
    for c in chunks[:n]:
        print(f"\n=== #{c.chunk_index} · {c.section} · {len(c.text)} chars ===\n{c.text}")


def main() -> None:
    corpus = chunk_corpus()
    if len(sys.argv) > 1:
        doc_id = sys.argv[1]
        if doc_id not in corpus:
            raise SystemExit(f"Unknown doc_id: {doc_id}")
        print_chunks(corpus[doc_id], int(sys.argv[2]) if len(sys.argv) > 2 else 3)
    else:
        print_stats(corpus)


if __name__ == "__main__":
    main()
