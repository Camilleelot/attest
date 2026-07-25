"""Loading standards and policy documents off disk.

Two corpora, deliberately kept apart:

  standards/  normative text  ("the organization shall maintain...")
  policies/   operational text ("staff submit the form within 5 days")

They are the two sides of every retrieval query in this system, and the whole
difficulty of the problem lives in the gap between how they are written.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Standard:
    """One accreditation standard — the query side.

    `evidence` is the standards body's own description of what artifact satisfies
    the standard. It is optional because the synthetic corpus has none, and it is
    interesting because it is written in *artifact* language ("a description of
    the process the board uses...") rather than normative language — which is
    much closer to how policies actually read. Whether folding it into the query
    helps is an empirical question, hence `query_text(expand=...)`.
    """

    id: str
    section: str
    title: str
    text: str
    evidence: str = ""

    @property
    def query(self) -> str:
        """Text used to retrieve against. Title carries real signal, so keep it."""
        return self.query_text(expand=False)

    def query_text(self, *, expand: bool) -> str:
        base = f"{self.title}. {self.text}"
        if expand and self.evidence:
            return f"{base}\n\nEvidence: {self.evidence}"
        return base


@dataclass(frozen=True)
class Document:
    """One policy document — the corpus side, before chunking."""

    id: str
    title: str
    path: Path
    text: str


@dataclass(frozen=True)
class Chunk:
    """A retrievable span, traceable back to its source.

    char_start/char_end are offsets into the parent document, which is what makes
    a citation verifiable rather than decorative — you can always go read the
    original span.
    """

    id: str
    doc_id: str
    doc_title: str
    ordinal: int
    text: str
    char_start: int
    char_end: int

    def citation(self) -> str:
        return f"{self.doc_title} [{self.doc_id}:{self.char_start}-{self.char_end}]"


def load_standards(path: Path) -> list[Standard]:
    """Read standards from JSONL. One object per line, no trailing-comma grief."""
    standards: list[Standard] = []
    with path.open(encoding="utf-8") as fh:
        for lineno, line in enumerate(fh, start=1):
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            try:
                raw = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"{path}:{lineno} is not valid JSON: {exc}") from exc
            standards.append(
                Standard(
                    id=raw["id"],
                    section=raw.get("section", ""),
                    title=raw["title"],
                    text=raw["text"],
                    evidence=raw.get("evidence", ""),
                )
            )

    ids = [s.id for s in standards]
    duplicates = {i for i in ids if ids.count(i) > 1}
    if duplicates:
        raise ValueError(f"duplicate standard ids in {path}: {sorted(duplicates)}")

    return standards


def load_documents(directory: Path) -> list[Document]:
    """Read every .md and .txt under `directory` as one document each.

    Document id is the filename stem, which means it is stable across runs and
    readable in an eval report — worth more than a hash here.
    """
    documents: list[Document] = []
    for path in sorted(directory.rglob("*")):
        if path.suffix.lower() not in {".md", ".txt"}:
            continue
        text = _strip_comments(path.read_text(encoding="utf-8"))
        documents.append(
            Document(
                id=path.stem,
                title=_title_of(text, fallback=path.stem),
                path=path,
                text=text,
            )
        )

    if not documents:
        raise ValueError(f"no .md or .txt documents found under {directory}")

    return documents


_HTML_COMMENT = re.compile(r"<!--.*?-->", re.S)


def _strip_comments(text: str) -> str:
    """Remove HTML comments before the text becomes retrievable content.

    The CC BY-SA corpus carries a provenance block (source URL, author, licence,
    retrieval date) in every file. Licence compliance requires it to stay in the
    file; retrieval requires it to stay out of the index. Both are satisfied by
    stripping at load time rather than at fetch time.

    This is not cosmetic. That block is byte-identical across all 25 documents,
    so indexing it plants the same text in every document — a hub that short
    documents cannot outweigh. Before this fix, chunk #000 of the
    non-discrimination policy was *entirely* boilerplate, and it was winning
    queries about harassment and equity in both retrievers.
    """
    return _HTML_COMMENT.sub("", text)


def _title_of(text: str, *, fallback: str) -> str:
    """First markdown heading, else first non-empty line, else the filename."""
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        return stripped.lstrip("#").strip() or fallback
    return fallback
