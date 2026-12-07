"""Qdrant access shared by ingestion and the API: payload schema, point ids, alias.

Design: rag-pipeline.md Q1 (alias gym_current) and Q3 (payload + deterministic ids).
"""

import uuid
from functools import lru_cache
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from qdrant_client import QdrantClient

from app.config import get_settings

ALIAS = "gym_current"  # the API always reads through this name, never a gym_<hash> directly
POINT_NAMESPACE = uuid.uuid5(uuid.NAMESPACE_DNS, "gymrag")


class ChunkPayload(BaseModel):
    """Stored next to each vector (Q3). strict=True: the string '2017' is not a year."""

    model_config = ConfigDict(strict=True, extra="forbid")

    doc_id: str
    title: str
    url: str
    section: str
    language: Literal["en", "vi"]
    published_year: int = Field(ge=1990)
    evidence_level: int = Field(ge=1, le=4)
    chunk_index: int = Field(ge=0)
    text: str = Field(min_length=1)


def point_id(doc_id: str, chunk_index: int) -> str:
    """Same chunk -> same id on every run, so uploading again overwrites, never duplicates."""
    return str(uuid.uuid5(POINT_NAMESPACE, f"{doc_id}:{chunk_index}"))


@lru_cache
def get_qdrant() -> QdrantClient:
    return QdrantClient(url=get_settings().qdrant_url, timeout=30)


def current_collection(client: QdrantClient) -> str | None:
    """The collection the alias points to, or None if the alias does not exist yet."""
    for a in client.get_aliases().aliases:
        if a.alias_name == ALIAS:
            return a.collection_name
    return None
