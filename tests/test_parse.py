"""JATS parsing: keep readable text with its section path, drop everything else."""

from ingest.parse import clean_text, parse_jats

ARTICLE = """<?xml version="1.0" encoding="UTF-8"?>
<article xmlns:mml="http://www.w3.org/1998/Math/MathML">
<front><article-meta>
  <abstract><p>Protein intake of 1.4-2.0 g/kg/day is sufficient.</p></abstract>
  <abstract abstract-type="graphical"><p>Graphical abstract text.</p></abstract>
</article-meta></front>
<body>
  <sec><title>1. Background</title>
    <p>Synthesis rises after a meal [<xref ref-type="bibr">1</xref>, <xref ref-type="bibr">2</xref>].</p>
    <table-wrap><caption><p>Table caption.</p></caption><table><tr><td>cell</td></tr></table></table-wrap>
    <sec><title>Protein timing:</title>
      <p>Timing matters less than total intake (<xref ref-type="fig">Figure 1</xref>).</p>
      <p>A formula <inline-formula><mml:math><mml:mi>x</mml:mi></mml:math></inline-formula> here.</p>
      <p>Protein intake of 1.4-2.0 g/kg/day is sufficient.</p>
    </sec>
  </sec>
  <sec><title>Acknowledgments</title><p>We thank our funders.</p></sec>
  <sec><title>References</title><p>Smith J. 2010.</p></sec>
</body>
<back><ref-list><ref><mixed-citation>Back reference.</mixed-citation></ref></ref-list></back>
</article>"""


def parse(tmp_path):
    path = tmp_path / "doc.xml"
    path.write_text(ARTICLE, encoding="utf-8")
    sections = parse_jats(path)
    return sections, "\n".join(p for s in sections for p in s.paragraphs)


def test_section_paths_in_reading_order(tmp_path):
    sections, _ = parse(tmp_path)
    # numbering "1." and trailing ":" are removed from headings
    assert [s.path for s in sections] == ["Abstract", "Background", "Background › Protein timing"]


def test_citations_tables_and_formulas_removed(tmp_path):
    _, text = parse(tmp_path)
    assert "Synthesis rises after a meal." in text  # "[1, 2]" left no trace
    assert "cell" not in text and "Table caption" not in text
    assert "A formula here." in text
    assert "(Figure 1)" in text  # figure references are plain words, kept


def test_admin_sections_back_matter_and_extra_abstracts_skipped(tmp_path):
    _, text = parse(tmp_path)
    for dropped in ("thank", "Smith", "Back reference", "Graphical"):
        assert dropped not in text


def test_repeated_paragraph_kept_once(tmp_path):
    _, text = parse(tmp_path)
    assert text.count("Protein intake of 1.4-2.0 g/kg/day") == 1


def test_clean_text_normalizes_unicode_and_spaces():
    decomposed = "Vie\u0302\u0323t"  # "Việt" written as base letters + combining marks
    assert clean_text(decomposed) == "Việt"
    assert len(clean_text(decomposed)) == 4
    assert clean_text("a\u00a0  b ,c") == "a b,c"
