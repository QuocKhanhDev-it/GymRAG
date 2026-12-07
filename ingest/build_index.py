"""Ingestion phase B: cached vectors + payload -> new Qdrant collection -> switch the alias.

Design: rag-pipeline.md Q1 (gym_<hash> + alias), Q3 (payload, ids), Q7 (when to stop).
Makes 0 embedding requests: every vector must already be cached (python -m ingest.embed).

Usage:
- python -m ingest.build_index --dry-run  -> show the plan, change nothing
- python -m ingest.build_index            -> build (or reuse) the collection, switch the alias
"""

import fcntl
import hashlib
import json
import sys
from dataclasses import dataclass

from pydantic import ValidationError
from qdrant_client import QdrantClient, models
from qdrant_client.http.exceptions import ResponseHandlingException

from app.config import ROOT, EmbeddingConfig, get_config, get_settings
from app.embeddings import EmbeddingCache, text_hash
from app.vector_store import ALIAS, ChunkPayload, current_collection, get_qdrant, point_id
from ingest.chunk import Chunk
from ingest.embed import embed_text
from ingest.preview import chunk_corpus
from ingest.sources import SourceRecord, load_sources

LOCK_PATH = ROOT / ".cache" / "ingest.lock"
UPSERT_BATCH = 64  # 64 points x 3072 floats is about 2 MB per request
PAYLOAD_INDEXES = {  # Q3: fields we will filter on later
    "doc_id": models.PayloadSchemaType.KEYWORD,
    "published_year": models.PayloadSchemaType.INTEGER,
    "evidence_level": models.PayloadSchemaType.INTEGER,
}


class BuildError(Exception):
    """Missing data or a failed check. The alias was NOT switched."""


@dataclass
class IndexItem:
    point_id: str
    embed_text: str  # the exact string that was embedded, so also the cache key
    payload: ChunkPayload


@dataclass
class BuildReport:
    collection: str
    points: int
    reused: bool  # True: an identical, complete collection existed, 0 points uploaded
    previous: str | None  # where the alias pointed before (kept for rollback)


def prepare_items(records: list[SourceRecord], corpus: dict[str, list[Chunk]]) -> list[IndexItem]:
    by_id = {r.doc_id: r for r in records}
    items = []
    for doc_id, chunks in corpus.items():
        r = by_id[doc_id]
        for c in chunks:
            payload = ChunkPayload(
                doc_id=doc_id,
                title=r.title,
                url=r.url,
                section=c.section,
                language=r.language,
                published_year=r.published_year,
                evidence_level=r.evidence_level,
                chunk_index=c.chunk_index,
                text=c.text,
            )
            items.append(
                IndexItem(point_id(doc_id, c.chunk_index), embed_text(r.title, c), payload)
            )
    return items


def collection_name(items: list[IndexItem], cfg: EmbeddingConfig) -> str:
    """gym_ + 8 hex of everything that goes INTO the collection, nothing else.

    Same content -> same name (rerun = reuse). Any change to a chunk, its payload,
    the model or the dims -> new name. LLM/prompt settings do not count.
    """
    h = hashlib.sha256(f"{cfg.model}|{cfg.dimensions}|cosine".encode())
    for it in sorted(items, key=lambda i: i.point_id):
        row = [it.point_id, text_hash(it.embed_text), it.payload.model_dump()]
        h.update(json.dumps(row, sort_keys=True, ensure_ascii=False).encode())
    return "gym_" + h.hexdigest()[:8]


def cached_vectors(
    items: list[IndexItem], cache: EmbeddingCache, cfg: EmbeddingConfig
) -> list[list[float] | None]:
    return [cache.get(text_hash(it.embed_text), cfg.model, cfg.dimensions) for it in items]


def create_collection(client: QdrantClient, name: str, dims: int) -> None:
    client.create_collection(
        name, vectors_config=models.VectorParams(size=dims, distance=models.Distance.COSINE)
    )
    for field, schema in PAYLOAD_INDEXES.items():
        client.create_payload_index(name, field_name=field, field_schema=schema)


def upload(
    client: QdrantClient, name: str, items: list[IndexItem], vectors: list, batch: int
) -> None:
    for start in range(0, len(items), batch):
        points = [
            models.PointStruct(id=it.point_id, vector=v, payload=it.payload.model_dump())
            for it, v in zip(
                items[start : start + batch], vectors[start : start + batch], strict=True
            )
        ]
        client.upsert(name, points=points, wait=True)  # wait: stored before we continue


def check_collection(client: QdrantClient, name: str, items: list[IndexItem], dims: int) -> None:
    """Numeric checks before the alias moves (Q1). Answer quality is checked in Buổi 6."""
    count = client.count(name, exact=True).count
    if count != len(items):
        raise BuildError(f"{name} has {count} points, expected {len(items)}")
    size = client.get_collection(name).config.params.vectors.size
    if size != dims:
        raise BuildError(f"{name} stores {size}-dim vectors, expected {dims}")
    sample = [items[0], items[len(items) // 2], items[-1]]
    found = client.retrieve(name, ids=[it.point_id for it in sample], with_payload=True)
    if len(found) != len(sample):
        raise BuildError(f"{name}: sample points are missing")
    for p in found:
        try:
            ChunkPayload.model_validate(p.payload)
        except ValidationError as e:
            raise BuildError(f"{name}: bad payload on point {p.id}: {e}") from e


def switch_alias(client: QdrantClient, name: str) -> str | None:
    """Point gym_current at `name` in ONE request: readers never see a missing alias."""
    previous = current_collection(client)
    if previous == name:
        return previous
    ops: list = []
    if previous is not None:
        ops.append(models.DeleteAliasOperation(delete_alias=models.DeleteAlias(alias_name=ALIAS)))
    ops.append(
        models.CreateAliasOperation(
            create_alias=models.CreateAlias(collection_name=name, alias_name=ALIAS)
        )
    )
    client.update_collection_aliases(change_aliases_operations=ops)
    return previous


def build_index(
    client: QdrantClient,
    items: list[IndexItem],
    cache: EmbeddingCache,
    cfg: EmbeddingConfig,
    batch: int = UPSERT_BATCH,
) -> BuildReport:
    if not items:
        raise BuildError("no chunks to index")
    vectors = cached_vectors(items, cache, cfg)
    missing = sum(v is None for v in vectors)
    if missing:  # Q7: never build on partial data; checked before touching Qdrant
        raise BuildError(
            f"{missing}/{len(items)} vectors are not cached: run python -m ingest.embed first"
        )

    name = collection_name(items, cfg)
    exists = client.collection_exists(name)
    reused = exists and client.count(name, exact=True).count == len(items)
    if not reused:
        if not exists:
            create_collection(client, name, cfg.dimensions)
        upload(client, name, items, vectors, batch)  # same ids: a rerun after a crash resumes

    check_collection(client, name, items, cfg.dimensions)
    previous = switch_alias(client, name)  # only after every check passed
    return BuildReport(name, len(items), reused, previous)


def print_report(client: QdrantClient, r: BuildReport) -> None:
    if r.reused:
        print(f"{r.collection} already complete: 0 points uploaded")
    else:
        print(f"uploaded {r.points} points to {r.collection}")
    print("checks OK: point count, vector size, sample payloads")
    if r.previous == r.collection:
        print(f"alias {ALIAS} already points to {r.collection}")
    else:
        print(f"alias {ALIAS}: {r.previous} -> {r.collection}")
    names = (c.name for c in client.get_collections().collections)
    old = sorted(n for n in names if n.startswith("gym_") and n != r.collection)
    if old:
        print(f"kept for rollback: {', '.join(old)}")


def main() -> None:
    cfg = get_config().embedding
    items = prepare_items(load_sources().to_ingest, chunk_corpus())
    cache = EmbeddingCache()
    cached = sum(v is not None for v in cached_vectors(items, cache, cfg))
    print(f"model {cfg.model} · {cfg.dimensions} dims · chunks: {len(items)}")
    print(f"vectors in cache: {cached}/{len(items)}")
    print(f"collection: {collection_name(items, cfg)}")

    url = get_settings().qdrant_url
    if "--dry-run" in sys.argv:
        try:
            print(f"alias {ALIAS} now -> {current_collection(get_qdrant())}")
        except ResponseHandlingException:
            print(f"Qdrant at {url}: not reachable")
        return

    LOCK_PATH.parent.mkdir(parents=True, exist_ok=True)
    with LOCK_PATH.open("w") as lock:
        try:  # Q7: one ingest at a time
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise SystemExit("STOPPED: another ingest is running") from None
        client = get_qdrant()
        try:
            report = build_index(client, items, cache, cfg)
        except BuildError as e:
            raise SystemExit(f"STOPPED: {e}\nAlias {ALIAS} was not changed.") from None
        except ResponseHandlingException:
            raise SystemExit(
                f"STOPPED: cannot reach Qdrant at {url}. Run: docker compose up -d qdrant"
            ) from None
        print_report(client, report)


if __name__ == "__main__":
    main()
