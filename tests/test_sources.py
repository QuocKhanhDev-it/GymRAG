"""sources.csv validation: bad data must fail loudly, before any API call."""

import csv

import pytest

from ingest.sources import REQUIRED_COLUMNS, SourcesError, load_sources

GOOD = {
    "doc_id": "issn-protein-2017",
    "title": "ISSN position stand: protein and exercise",
    "url": "https://example.org/issn-protein-2017",
    "license": "CC BY 4.0",
    "language": "en",
    "published_date": "2017-06-20",
    "evidence_level": "1",
    "topics": "protein;muscle_gain",
    "superseded_by": "",
    "last_reviewed": "2026-12-06",
    "notes": "",
}


def write_corpus(tmp_path, rows, files=None):
    """Write a sources.csv plus one fake raw file per doc_id (or only those in `files`)."""
    csv_path = tmp_path / "sources.csv"
    with csv_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=REQUIRED_COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    raw = tmp_path / "raw"
    raw.mkdir()
    for doc_id in files if files is not None else [r["doc_id"] for r in rows]:
        (raw / f"{doc_id}.xml").write_text("<article/>", encoding="utf-8")
    return csv_path, raw


def test_valid_corpus_loads(tmp_path):
    result = load_sources(*write_corpus(tmp_path, [GOOD]))
    doc = result.to_ingest[0]
    assert doc.doc_id == "issn-protein-2017"
    assert doc.published_year == 2017
    assert doc.topics == ["protein", "muscle_gain"]


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("published_date", ""),
        ("published_date", "20-06-2017"),
        ("published_date", "2099"),
        ("evidence_level", "5"),
        ("evidence_level", "high"),
        ("license", "CC BY-NC 4.0"),
        ("language", "fr"),
        ("url", "http://example.org"),
        ("doc_id", "ISSN Protein"),
        ("last_reviewed", ""),
    ],
)
def test_bad_field_fails(tmp_path, field, value):
    with pytest.raises(SourcesError) as exc:
        load_sources(*write_corpus(tmp_path, [{**GOOD, field: value}]))
    assert field in str(exc.value)


def test_all_errors_reported_at_once(tmp_path):
    rows = [
        {**GOOD, "evidence_level": "7"},
        {**GOOD, "doc_id": "other-2020", "published_date": ""},
    ]
    with pytest.raises(SourcesError) as exc:
        load_sources(*write_corpus(tmp_path, rows))
    assert len(exc.value.errors) == 2


def test_missing_raw_file_fails(tmp_path):
    with pytest.raises(SourcesError, match="no file"):
        load_sources(*write_corpus(tmp_path, [GOOD], files=[]))


def test_duplicate_doc_id_fails(tmp_path):
    with pytest.raises(SourcesError, match="duplicate"):
        load_sources(*write_corpus(tmp_path, [GOOD, GOOD]))


def test_superseded_doc_is_skipped_not_failed(tmp_path):
    old = {
        **GOOD,
        "doc_id": "issn-protein-2007",
        "published_date": "2007",
        "superseded_by": "issn-protein-2017",
    }
    result = load_sources(*write_corpus(tmp_path, [GOOD, old], files=["issn-protein-2017"]))
    assert [r.doc_id for r in result.to_ingest] == ["issn-protein-2017"]
    assert result.skipped == [("issn-protein-2007", "superseded by issn-protein-2017")]


def test_superseded_by_unknown_doc_fails(tmp_path):
    with pytest.raises(SourcesError, match="superseded_by"):
        load_sources(*write_corpus(tmp_path, [{**GOOD, "superseded_by": "nope-2030"}]))


def test_wrong_header_fails(tmp_path):
    csv_path = tmp_path / "sources.csv"
    csv_path.write_text("doc_id,title\nx,y\n", encoding="utf-8")
    with pytest.raises(SourcesError, match="header"):
        load_sources(csv_path, tmp_path)


def test_repo_sources_csv_is_valid():
    """The real corpus must always pass: this is the CI gate for every data: PR."""
    load_sources()
