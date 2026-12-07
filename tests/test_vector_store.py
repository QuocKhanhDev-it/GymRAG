"""Payload schema, point ids and /ready. Qdrant runs in memory: no Docker, no network."""

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from qdrant_client import QdrantClient

from app import api
from app.vector_store import ChunkPayload, point_id

GOOD = {
    "doc_id": "issn-protein-2017",
    "title": "ISSN position stand: protein and exercise",
    "url": "https://europepmc.org/article/MED/28642676",
    "section": "Abstract",
    "language": "en",
    "published_year": 2017,
    "evidence_level": 1,
    "chunk_index": 0,
    "text": "1.4-2.0 g protein/kg/day is sufficient for most exercising individuals.",
}


def test_point_id_is_stable_and_unique():
    assert point_id("issn-protein-2017", 0) == point_id("issn-protein-2017", 0)
    assert point_id("issn-protein-2017", 0) != point_id("issn-protein-2017", 1)
    assert len(point_id("issn-protein-2017", 0)) == 36  # a UUID, as Qdrant requires


@pytest.mark.parametrize(
    "change",
    [
        {"published_year": "2017"},  # a string is not a year (strict)
        {"evidence_level": 5},  # levels are 1..4
        {"language": "fr"},
        {"journal": "JISSN"},  # unknown field
    ],
)
def test_payload_rejects_bad_values(change):
    with pytest.raises(ValidationError):
        ChunkPayload(**{**GOOD, **change})


class BrokenQdrant:
    def get_aliases(self):
        raise ConnectionError("connection refused")


def ready(monkeypatch, client):
    monkeypatch.setattr(api, "get_qdrant", lambda: client)
    return TestClient(api.app).get("/ready")


def test_ready_503_when_qdrant_unreachable(monkeypatch):
    assert ready(monkeypatch, BrokenQdrant()).status_code == 503


def test_ready_503_when_alias_missing(monkeypatch):
    r = ready(monkeypatch, QdrantClient(":memory:"))
    assert r.status_code == 503
    assert "build_index" in r.json()["detail"]


def test_health_stays_200_without_qdrant(monkeypatch):
    monkeypatch.setattr(api, "get_qdrant", lambda: BrokenQdrant())
    assert TestClient(api.app).get("/health").status_code == 200
