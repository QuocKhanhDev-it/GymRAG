"""Phase B against an in-memory Qdrant: no Docker, no network, no API key."""

import pytest
from fastapi.testclient import TestClient
from qdrant_client import QdrantClient

from app import api
from app.config import EmbeddingConfig
from app.embeddings import EmbeddingCache, text_hash
from app.vector_store import ChunkPayload, current_collection, point_id
from ingest.build_index import BuildError, IndexItem, build_index, collection_name

CFG = EmbeddingConfig(model="fake-embed", dimensions=4)


def make_items(title: str = "ISSN protein", n: int = 3) -> list[IndexItem]:
    items = []
    for i in range(n):
        payload = ChunkPayload(
            doc_id="issn-protein-2017",
            title=title,
            url="https://europepmc.org/article/MED/28642676",
            section="Abstract",
            language="en",
            published_year=2017,
            evidence_level=1,
            chunk_index=i,
            text=f"chunk {i}",
        )
        items.append(
            IndexItem(point_id("issn-protein-2017", i), f"{title} › Abstract\n\nchunk {i}", payload)
        )
    return items


def cache_with(tmp_path, items: list[IndexItem]) -> EmbeddingCache:
    cache = EmbeddingCache(tmp_path / "cache.sqlite")
    rows = [(text_hash(it.embed_text), [1.0, float(i), 0.5, 0.25]) for i, it in enumerate(items)]
    cache.put_many(rows, CFG.model, CFG.dimensions)
    return cache


@pytest.fixture
def client():
    return QdrantClient(":memory:")


def test_build_creates_collection_and_alias(client, tmp_path):
    items = make_items()
    report = build_index(client, items, cache_with(tmp_path, items), CFG, batch=2)
    assert report.collection.startswith("gym_")
    assert client.count(report.collection, exact=True).count == 3
    assert current_collection(client) == report.collection
    assert (report.reused, report.previous) == (False, None)


def test_rerun_reuses_the_same_collection(client, tmp_path):
    items = make_items()
    cache = cache_with(tmp_path, items)
    first = build_index(client, items, cache, CFG)
    second = build_index(client, items, cache, CFG)
    assert second.collection == first.collection
    assert second.reused and second.previous == first.collection


def test_changed_content_gets_new_collection_and_keeps_old(client, tmp_path):
    old_items, new_items = make_items("ISSN protein"), make_items("ISSN protein (2017)")
    cache = cache_with(tmp_path, old_items + new_items)
    old = build_index(client, old_items, cache, CFG)
    new = build_index(client, new_items, cache, CFG)
    assert new.collection != old.collection
    assert current_collection(client) == new.collection and new.previous == old.collection
    assert client.collection_exists(old.collection)  # kept for rollback


def test_missing_vectors_stop_before_touching_qdrant(client, tmp_path):
    items = make_items()
    with pytest.raises(BuildError, match="not cached"):
        build_index(client, items, cache_with(tmp_path, items[:2]), CFG)
    assert client.get_collections().collections == []
    assert current_collection(client) is None


def test_name_ignores_order_but_not_settings():
    items = make_items()
    assert collection_name(items, CFG) == collection_name(items[::-1], CFG)
    other = EmbeddingConfig(model="fake-embed", dimensions=8)
    assert collection_name(items, CFG) != collection_name(items, other)


def test_ready_200_after_build(client, tmp_path, monkeypatch):
    items = make_items()
    report = build_index(client, items, cache_with(tmp_path, items), CFG)
    monkeypatch.setattr(api, "get_qdrant", lambda: client)
    r = TestClient(api.app).get("/ready")
    assert r.status_code == 200
    assert r.json() == {"status": "ready", "index": report.collection}
