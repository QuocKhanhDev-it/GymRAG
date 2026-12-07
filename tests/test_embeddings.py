"""Embedder + cache with a fake API: no network, no key, no quota."""

from types import SimpleNamespace

import pytest
from openai import OpenAIError

from app.config import EmbeddingConfig
from app.embeddings import Embedder, EmbeddingCache, EmbeddingError
from ingest.chunk import Chunk
from ingest.embed import embed_text

CFG = EmbeddingConfig(model="fake-embed", dimensions=3, batch_size=2, tokens_per_minute=1000)


class FakeAPI:
    """Stands in for OpenAI(): client.embeddings.create(...) returns one vector per text."""

    def __init__(self, fail_on_call=None, drop_one=False, bad_vector=None):
        self.embeddings = self
        self.calls: list[list[str]] = []
        self.fail_on_call = fail_on_call
        self.drop_one = drop_one
        self.bad_vector = bad_vector

    def create(self, model, input, dimensions):
        self.calls.append(list(input))
        if self.fail_on_call == len(self.calls):
            raise OpenAIError("quota exhausted")
        vectors = [self.bad_vector or [float(len(t)), 1.0, 2.0] for t in input]
        if self.drop_one:
            vectors = vectors[:-1]
        data = [SimpleNamespace(embedding=v, index=None) for v in vectors]  # index None, as seen
        return SimpleNamespace(data=data, usage=SimpleNamespace(prompt_tokens=10 * len(input)))


def make(tmp_path, api, cfg=CFG, sleeps=None):
    cache = EmbeddingCache(tmp_path / "cache.sqlite")
    return Embedder(
        cfg, cache, client=api, sleep=(sleeps.append if sleeps is not None else lambda s: None)
    )


def test_vectors_come_back_in_input_order(tmp_path):
    vectors = make(tmp_path, FakeAPI()).embed(["a", "bbb", "cc"])
    assert [v[0] for v in vectors] == [1.0, 3.0, 2.0]


def test_batches_respect_batch_size(tmp_path):
    api = FakeAPI()
    make(tmp_path, api).embed(["a", "b", "c", "d", "e"])
    assert [len(c) for c in api.calls] == [2, 2, 1]


def test_duplicate_texts_are_sent_once(tmp_path):
    api = FakeAPI()
    make(tmp_path, api).embed(["a", "a", "b"])
    assert api.calls == [["a", "b"]]


def test_second_run_costs_zero_requests(tmp_path):
    make(tmp_path, FakeAPI()).embed(["a", "b", "c"])
    api = FakeAPI()
    embedder = make(tmp_path, api)
    embedder.embed(["a", "b", "c"])
    assert api.calls == []
    assert embedder.stats.cache_hits == 3


def test_cache_key_includes_model_and_dims(tmp_path):
    make(tmp_path, FakeAPI()).embed(["a"])
    api = FakeAPI()
    make(tmp_path, api, cfg=CFG.model_copy(update={"model": "other-model"})).embed(["a"])
    assert api.calls == [["a"]]  # same text, other model -> not a cache hit


def test_count_mismatch_fails_and_caches_nothing(tmp_path):
    embedder = make(tmp_path, FakeAPI(drop_one=True))
    with pytest.raises(EmbeddingError, match="vectors for"):
        embedder.embed(["a", "b"])
    assert embedder.cache.count() == 0


@pytest.mark.parametrize("bad", [[1.0, 2.0], [float("nan"), 1.0, 1.0], [0.0, 0.0, 0.0]])
def test_broken_vector_is_never_cached(tmp_path, bad):
    embedder = make(tmp_path, FakeAPI(bad_vector=bad))
    with pytest.raises(EmbeddingError):
        embedder.embed(["a"])
    assert embedder.cache.count() == 0


def test_stop_halfway_then_resume_only_missing(tmp_path):
    texts = ["a", "b", "c", "d", "e"]
    first = make(tmp_path, FakeAPI(fail_on_call=2))
    with pytest.raises(EmbeddingError, match="request failed"):
        first.embed(texts)
    assert first.cache.count() == 2  # batch 1 was saved before batch 2 failed

    api = FakeAPI()
    make(tmp_path, api).embed(texts)
    assert api.calls == [["c", "d"], ["e"]]


def test_pacing_waits_between_batches_not_after_last(tmp_path):
    sleeps: list[float] = []
    make(tmp_path, FakeAPI(), sleeps=sleeps).embed(["a", "b", "c", "d", "e"])
    assert len(sleeps) == 2  # 3 batches -> 2 waits


def test_embed_text_adds_title_and_section():
    chunk = Chunk("issn-protein-2017", 0, "Protein timing", "Body text.")
    text = embed_text("ISSN protein", chunk)
    assert text == "ISSN protein › Protein timing\n\nBody text."
