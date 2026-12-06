"""Chunking rules from rag-pipeline.md Q2, plus a sanity check on the real corpus."""

from ingest.chunk import chunk_document, split_sentences

from app.config import get_config
from ingest.parse import Section
from ingest.preview import chunk_corpus


def sentences(n: int, prefix: str = "S") -> str:
    return " ".join(f"{prefix}{i} is a sentence about protein intake." for i in range(n))


def chunk(sections, max_chars=300, overlap_chars=60, min_chars=80):
    return chunk_document("doc", sections, max_chars, overlap_chars, min_chars)


def test_split_sentences_handles_list_items():
    text = "Key points:\n- Eat 1.6 g/kg. Spread it out.\n- Sleep well."
    expected = ["Key points:", "- Eat 1.6 g/kg.", "Spread it out.", "- Sleep well."]
    assert split_sentences(text) == expected


def test_short_paragraphs_packed_into_one_chunk():
    chunks = chunk([Section("A", ["First paragraph.", "Second paragraph."])], min_chars=0)
    assert [c.text for c in chunks] == ["First paragraph.\n\nSecond paragraph."]


def test_chunks_respect_max_and_never_cut_mid_sentence():
    chunks = chunk([Section("A", [sentences(40)])])
    assert len(chunks) > 1
    assert all(len(c.text) <= 300 for c in chunks)
    assert all(c.text.endswith(".") for c in chunks)


def test_next_chunk_starts_with_overlap_from_previous():
    chunks = chunk([Section("A", [sentences(40)])])
    for prev, nxt in zip(chunks, chunks[1:], strict=False):
        assert nxt.text.startswith(split_sentences(prev.text)[-1])


def test_no_overlap_across_sections():
    chunks = chunk([Section("A", [sentences(3, "A")]), Section("B", [sentences(3, "B")])])
    assert [c.section for c in chunks] == ["A", "B"]
    assert "A0" not in chunks[1].text


def test_short_section_merged_into_previous_chunk_of_same_top_section():
    chunks = chunk([Section("Results", [sentences(4)]), Section("Results › Note", ["Tiny note."])])
    assert len(chunks) == 1
    assert chunks[0].section == "Results"
    assert chunks[0].text.endswith("\n\nNote\nTiny note.")


def test_short_section_not_merged_across_top_sections():
    chunks = chunk([Section("Results", [sentences(4)]), Section("Conclusion", ["Tiny note."])])
    assert [c.section for c in chunks] == ["Results", "Conclusion"]


def test_chunk_index_sequential_and_output_deterministic():
    sections = [Section("A", [sentences(40)])]
    first, second = chunk(sections), chunk(sections)
    assert [c.chunk_index for c in first] == list(range(len(first)))
    assert first == second  # same input -> same chunks -> same ids and cache keys


def test_repo_corpus_chunks_are_sane():
    """Real corpus: every document gives chunks, none empty, none over the limit."""
    max_chars = get_config().chunking.max_chars
    corpus = chunk_corpus()
    assert corpus and all(corpus.values())
    for chunks in corpus.values():
        assert all(0 < len(c.text) <= max_chars for c in chunks)
