"""Parse a JATS XML article (PMC / Europe PMC) into clean sections of plain text.

Keeps: abstract + body sections (with their heading path) + paragraphs and lists.
Drops: back matter, admin sections, tables, figures, formulas, citation markers.
"""

import re
import unicodedata
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

MATHML = "{http://www.w3.org/1998/Math/MathML}"
SECTION_SEP = " › "

# Sections with nothing a gym user asks about (matched on the start of the heading).
SKIP_SECTIONS = (
    "abbreviations",
    "acknowledg",
    "author contribution",
    "authors contribution",
    "availability of data",
    "competing interest",
    "conflict",
    "consent",
    "contributor",
    "data availability",
    "declaration",
    "electronic supplementary",
    "ethics",
    "footnote",
    "funding",
    "publisher",
    "reference",
    "supplementa",
)
# Elements removed together with their content (the text after them is kept).
DROP_TAGS = {
    "table-wrap",
    "table",
    "fig",
    "fig-group",
    "graphic",
    "media",
    "supplementary-material",
    "disp-formula",
    "inline-formula",
    "tex-math",
    "ref-list",
    "fn-group",
    "alternatives",
    MATHML + "math",
}
EMPTY_BRACKETS = re.compile(r"\[[\s,;–-]*\]|\([\s,;–-]*\)")  # left after removing citations
DATE_LINE = re.compile(r"^(Published|Received|Accepted|Revised)( online)?:", re.IGNORECASE)


@dataclass
class Section:
    path: str  # e.g. "Protein timing › Pre-sleep protein intake"
    paragraphs: list[str]


def clean_text(text: str) -> str:
    """Unicode NFC, one space between words, no leftovers from removed citations."""
    text = unicodedata.normalize("NFC", text)
    text = text.replace("\u00a0", " ").replace("\u2009", " ").replace("\u200b", "")
    text = EMPTY_BRACKETS.sub("", text)
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    text = re.sub(r" *\n *", "\n", text)
    text = re.sub(r" ([.,;:])", r"\1", text)
    return text.strip()


def _text_of(el: ET.Element) -> str:
    """Text of an element, skipping dropped tags and bibliography citations."""
    parts: list[str] = []

    def walk(node: ET.Element) -> None:
        if node.text:
            parts.append(node.text)
        for child in node:
            is_citation = child.tag == "xref" and child.get("ref-type") == "bibr"
            if child.tag not in DROP_TAGS and not is_citation:
                if child.tag == "list-item":
                    parts.append("\n- ")
                walk(child)
            if child.tag == "p":
                parts.append(" ")
            if child.tail:
                parts.append(child.tail)

    walk(el)
    return clean_text("".join(parts))


def _title(sec: ET.Element) -> str:
    title = sec.find("title")
    text = _text_of(title) if title is not None else ""
    text = re.sub(r"^\d+(\.\d+)*\.?\s*", "", text)  # "3.2. Results" -> "Results"
    return text.rstrip(":").strip()


def _skipped(title: str) -> bool:
    t = title.lower().replace("’", "").replace("'", "")
    return t.startswith(SKIP_SECTIONS)


def _collect(container: ET.Element, path: str, out: list[Section]) -> None:
    """Walk a section in reading order: paragraphs are grouped, child <sec> recurse."""
    paragraphs: list[str] = []

    def flush() -> None:
        if paragraphs:
            out.append(Section(path or "Main text", paragraphs.copy()))
            paragraphs.clear()

    for child in container:
        if child.tag in ("p", "list", "disp-quote"):
            text = _text_of(child)
            if text and not DATE_LINE.match(text):
                paragraphs.append(text)
        elif child.tag == "sec":
            title = _title(child)
            if _skipped(title):
                continue
            flush()  # keep reading order: text before a subsection stays before it
            sub_path = f"{path}{SECTION_SEP}{title}" if path and title else (title or path)
            _collect(child, sub_path, out)
    flush()


def parse_jats(path: Path) -> list[Section]:
    """Return the article as sections in reading order, repeated paragraphs removed."""
    root = ET.parse(path).getroot()
    sections: list[Section] = []

    for abstract in root.iter("abstract"):
        if abstract.get("abstract-type") is None:  # skip highlights, graphical, teaser
            _collect(abstract, "Abstract", sections)

    body = root.find("body")
    if body is not None:
        _collect(body, "", sections)

    seen: set[str] = set()
    result = []
    for s in sections:
        unique = []
        for p in s.paragraphs:
            if p not in seen:
                seen.add(p)
                unique.append(p)
        if unique:
            result.append(Section(s.path, unique))
    return result
