"""Split parsed sections into chunks for embedding (design: rag-pipeline.md, Q2).

Rules: never cross a section boundary, never cut mid-sentence, overlap only inside
a section, merge a too-short section into the previous chunk of the same top section.
"""

import re
from dataclasses import dataclass

from ingest.parse import SECTION_SEP, Section

# A sentence ends with . ! ? + space + upper-case letter, digit or bracket; a line break
# (list items) also ends one.
SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"“(\[])|\n+")


@dataclass
class Chunk:
    doc_id: str
    chunk_index: int
    section: str
    text: str


def split_sentences(text: str) -> list[str]:
    return [s for s in SENTENCE_END.split(text) if s.strip()]


Unit = tuple[str, bool]  # (text, starts a new paragraph)


def _sep(text: str, new_para: bool) -> str:
    if new_para:
        return "\n\n"
    return "\n" if text.startswith("- ") else " "  # list items stay on their own line


def _join(units: list[Unit]) -> str:
    out = ""
    for i, (text, new_para) in enumerate(units):
        out += text if i == 0 else _sep(text, new_para) + text
    return out


def _units(paragraphs: list[str], max_chars: int) -> list[Unit]:
    """Whole paragraphs when they fit; otherwise sentences; a giant sentence is cut at words."""
    units: list[Unit] = []
    for para in paragraphs:
        if len(para) <= max_chars:
            units.append((para, True))
            continue
        for i, sentence in enumerate(split_sentences(para)):
            first = i == 0
            while len(sentence) > max_chars:
                cut = sentence.rfind(" ", 0, max_chars)
                cut = cut if cut > 0 else max_chars
                units.append((sentence[:cut], first))
                sentence, first = sentence[cut:].lstrip(), False
            units.append((sentence, first))
    return units


def _overlap(text: str, overlap_chars: int) -> str:
    """Last whole sentences of `text`, at most `overlap_chars` long."""
    picked: list[Unit] = []
    for sentence in reversed(split_sentences(text)):
        if len(_join([(sentence, False), *picked])) > overlap_chars:
            break
        picked.insert(0, (sentence, False))
    return _join(picked)


def _pack(paragraphs: list[str], max_chars: int, overlap_chars: int) -> list[str]:
    """Greedily fill chunks up to max_chars; each new chunk starts with an overlap."""
    chunks: list[str] = []
    current: list[Unit] = []
    for unit in _units(paragraphs, max_chars):
        if current and len(_join([*current, unit])) > max_chars:
            chunks.append(_join(current))
            tail = _overlap(current[-1][0], overlap_chars)
            current = [(tail, True)] if tail else []
            if current and len(_join([*current, unit])) > max_chars:
                current = []  # overlap would not fit next to this unit
        current.append(unit)
    if current:
        chunks.append(_join(current))
    return chunks


def chunk_document(
    doc_id: str, sections: list[Section], max_chars: int, overlap_chars: int, min_chars: int
) -> list[Chunk]:
    pieces: list[tuple[str, str]] = []  # (section path, text)
    for sec in sections:
        texts = _pack(sec.paragraphs, max_chars, overlap_chars)
        prev = pieces[-1] if pieces else None
        if len(texts) == 1 and len(texts[0]) < min_chars and prev is not None:
            same_top = prev[0].split(SECTION_SEP)[0] == sec.path.split(SECTION_SEP)[0]
            heading = sec.path.split(SECTION_SEP)[-1]
            merged = f"{prev[1]}\n\n{heading}\n{texts[0]}"
            if same_top and len(merged) <= max_chars:
                pieces[-1] = (prev[0], merged)
                continue
        pieces.extend((sec.path, t) for t in texts)
    return [Chunk(doc_id, i, path, text) for i, (path, text) in enumerate(pieces)]
