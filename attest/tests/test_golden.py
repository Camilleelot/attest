"""Guards on the golden set itself.

A golden set rots quietly: someone edits a policy document, a labeled quote no
longer appears anywhere, and from then on that standard is an automatic miss
that looks like a retrieval problem. These tests turn that into a red build.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from attest.corpus import load_documents, load_standards
from attest.evaluate import load_golden

ROOT = Path(__file__).resolve().parent.parent
STANDARDS = ROOT / "data" / "standards" / "standards.jsonl"
POLICIES = ROOT / "data" / "policies"
GOLDEN = ROOT / "evaluation" / "golden.jsonl"


def _normalize(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().lower()


@pytest.fixture(scope="module")
def documents():
    return {d.id: d for d in load_documents(POLICIES)}


@pytest.fixture(scope="module")
def standards():
    return {s.id: s for s in load_standards(STANDARDS)}


@pytest.fixture(scope="module")
def golden():
    return load_golden(GOLDEN)


def test_every_golden_standard_exists(golden, standards):
    unknown = {g.standard_id for g in golden} - set(standards)
    assert not unknown, f"golden set references standards that do not exist: {unknown}"


def test_every_evidence_document_exists(golden, documents):
    for item in golden:
        for evidence in item.evidence:
            assert evidence.doc_id in documents, (
                f"{item.standard_id} points at document {evidence.doc_id!r}, "
                f"which is not in {POLICIES}"
            )


def test_every_quote_actually_appears(golden, documents):
    """The important one. A quote that drifted is an invisible permanent miss."""
    for item in golden:
        for evidence in item.evidence:
            if not evidence.quote:
                continue
            haystack = _normalize(documents[evidence.doc_id].text)
            assert _normalize(evidence.quote) in haystack, (
                f"{item.standard_id}: quote {evidence.quote!r} no longer appears in "
                f"{evidence.doc_id}.md — the document was edited, or the label was wrong"
            )


def test_unsupported_items_carry_no_evidence(golden):
    for item in golden:
        if item.unsupported:
            assert not item.evidence, (
                f"{item.standard_id} is marked unsupported but also lists evidence"
            )


def test_coverage_of_standards(golden, standards):
    """Not every standard needs a label, but silent gaps should be deliberate."""
    labeled = {g.standard_id for g in golden}
    missing = set(standards) - labeled
    assert not missing, (
        f"standards with no golden label: {sorted(missing)}. "
        "Label them or mark them unsupported — an unlabeled standard is never measured."
    )
