"""Load and validate docs/sources.csv, the single source of truth for the corpus.

Every problem is collected and reported at once, before any API call is made.
"""

import csv
import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from pydantic import BaseModel, Field, ValidationError, field_validator

ROOT = Path(__file__).resolve().parent.parent
SOURCES_CSV = ROOT / "docs" / "sources.csv"
RAW_DIR = ROOT / "docs" / "raw"

REQUIRED_COLUMNS = [
    "doc_id",
    "title",
    "url",
    "license",
    "language",
    "published_date",
    "evidence_level",
    "topics",
    "superseded_by",
    "last_reviewed",
    "notes",
]
# Licence policy (DESIGN.md 2.1). Widening it requires an ADR, not a quiet edit.
ALLOWED_LICENSES = {
    "CC BY 2.0",
    "CC BY 3.0",
    "CC BY 4.0",
    "CC BY-SA 3.0",
    "CC BY-SA 4.0",
    "Public domain",
}
LANGUAGES = {"en", "vi"}
DOC_ID_PATTERN = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
DATE_PATTERN = re.compile(r"^\d{4}(-\d{2}(-\d{2})?)?$")


class SourceRecord(BaseModel):
    doc_id: str
    title: str = Field(min_length=3)
    url: str
    license: str
    language: str
    published_date: str
    evidence_level: int = Field(ge=1, le=4)
    topics: list[str]
    superseded_by: str | None = None
    last_reviewed: date
    notes: str = ""

    @field_validator("doc_id")
    @classmethod
    def doc_id_is_slug(cls, v: str) -> str:
        if not DOC_ID_PATTERN.match(v):
            raise ValueError("use lowercase letters, digits and dashes, e.g. issn-protein-2017")
        return v

    @field_validator("url")
    @classmethod
    def url_is_https(cls, v: str) -> str:
        if not v.startswith("https://"):
            raise ValueError("must start with https://")
        return v

    @field_validator("license")
    @classmethod
    def license_is_allowed(cls, v: str) -> str:
        if v not in ALLOWED_LICENSES:
            raise ValueError(f"'{v}' is not allowed; allowed: {sorted(ALLOWED_LICENSES)}")
        return v

    @field_validator("language")
    @classmethod
    def language_is_known(cls, v: str) -> str:
        if v not in LANGUAGES:
            raise ValueError(f"must be one of {sorted(LANGUAGES)}")
        return v

    @field_validator("published_date")
    @classmethod
    def date_is_plausible(cls, v: str) -> str:
        if not DATE_PATTERN.match(v):
            raise ValueError("use YYYY, YYYY-MM or YYYY-MM-DD")
        if not 1990 <= int(v[:4]) <= date.today().year:
            raise ValueError(f"year must be between 1990 and {date.today().year}")
        return v

    @field_validator("topics", mode="before")
    @classmethod
    def split_topics(cls, v: object) -> object:
        if isinstance(v, str):
            return [t.strip() for t in v.split(";") if t.strip()]
        return v

    @field_validator("superseded_by", mode="before")
    @classmethod
    def empty_means_none(cls, v: object) -> object:
        return v or None

    @property
    def published_year(self) -> int:
        return int(self.published_date[:4])


class SourcesError(Exception):
    """sources.csv has problems; ingestion must stop before spending any request."""

    def __init__(self, errors: list[str]) -> None:
        self.errors = errors
        lines = "\n".join(f"- {e}" for e in errors)
        super().__init__(f"{len(errors)} problem(s) in sources.csv:\n{lines}")


@dataclass
class LoadResult:
    to_ingest: list[SourceRecord]
    skipped: list[tuple[str, str]]  # (doc_id, reason)


def raw_file_for(doc_id: str, raw_dir: Path) -> Path | None:
    matches = sorted(raw_dir.glob(f"{doc_id}.*"))
    return matches[0] if matches else None


def load_sources(csv_path: Path = SOURCES_CSV, raw_dir: Path = RAW_DIR) -> LoadResult:
    errors: list[str] = []
    records: list[SourceRecord] = []

    with csv_path.open(encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        header = reader.fieldnames or []
        if header != REQUIRED_COLUMNS:
            raise SourcesError([f"header must be exactly: {','.join(REQUIRED_COLUMNS)}"])
        for line_no, row in enumerate(reader, start=2):
            if None in row:  # more values than columns, usually an unquoted comma
                errors.append(f"line {line_no}: too many values (unquoted comma in a title?)")
                continue
            try:
                records.append(SourceRecord(**row))
            except ValidationError as e:
                for err in e.errors():
                    field = ".".join(str(p) for p in err["loc"])
                    doc = row.get("doc_id") or "?"
                    errors.append(f"line {line_no} ({doc}): {field}: {err['msg']}")

    ids = [r.doc_id for r in records]
    for dup in sorted({i for i in ids if ids.count(i) > 1}):
        errors.append(f"duplicate doc_id: {dup}")

    known = set(ids)
    to_ingest: list[SourceRecord] = []
    skipped: list[tuple[str, str]] = []
    for r in records:
        if r.superseded_by:
            if r.superseded_by == r.doc_id or r.superseded_by not in known:
                errors.append(
                    f"{r.doc_id}: superseded_by '{r.superseded_by}' "
                    "is not another doc_id in sources.csv"
                )
            else:
                skipped.append((r.doc_id, f"superseded by {r.superseded_by}"))
            continue
        if raw_file_for(r.doc_id, raw_dir) is None:
            errors.append(f"{r.doc_id}: no file docs/raw/{r.doc_id}.* found")
            continue
        to_ingest.append(r)

    if errors:
        raise SourcesError(errors)
    return LoadResult(to_ingest, skipped)


def main() -> None:
    result = load_sources()
    print(f"OK: {len(result.to_ingest)} document(s) to ingest, {len(result.skipped)} skipped")
    for r in result.to_ingest:
        print(f"  + {r.doc_id:<32} {r.published_year}  level {r.evidence_level}  {r.license}")
    for doc_id, reason in result.skipped:
        print(f"  - {doc_id:<32} {reason}")


if __name__ == "__main__":
    try:
        main()
    except SourcesError as e:
        raise SystemExit(str(e)) from None  # non-zero exit code, so CI and scripts notice
