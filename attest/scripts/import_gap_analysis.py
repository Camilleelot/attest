"""Convert an Imagine Canada Gap Analysis Tool export into a standards corpus.

The CSV is licensed material. This script is committed; its **output is not** —
it writes into `data/real/`, which is gitignored. The public repo ships only the
synthetic corpus. See README, "Data and provenance".

    python scripts/import_gap_analysis.py ~/Downloads/'Gap Analysis Tool ... .csv'

The export repeats each standard once per level and carries a status preamble
above the real header row, so both are handled here rather than being cleaned by
hand — a hand-cleaned corpus is one nobody can regenerate.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUT = ROOT / "data" / "real" / "standards.jsonl"

HEADER_MARKER = "Standard Wording - EN"
TITLE_PATTERN = re.compile(r"^([A-E])(\d+):\s*(.+)$")


def find_header(rows: list[list[str]]) -> int:
    for index, row in enumerate(rows):
        if HEADER_MARKER in row:
            return index
    raise SystemExit(
        f"no header row containing {HEADER_MARKER!r} — is this the right export?"
    )


def convert(csv_path: Path) -> list[dict]:
    rows = list(csv.reader(io.StringIO(csv_path.read_text(encoding="utf-8-sig"))))
    header_index = find_header(rows)
    header = rows[header_index]
    records = [
        dict(zip(header, row)) for row in rows[header_index + 1 :] if len(row) >= len(header)
    ]

    standards: dict[str, dict] = {}
    skipped = 0

    for record in records:
        title = (record.get("Standard Title txt") or "").strip()
        wording = (record.get("Standard Wording - EN") or "").strip()
        if not title or not wording:
            continue

        match = TITLE_PATTERN.match(title)
        if not match:
            skipped += 1  # '#REF!' and other spreadsheet debris
            continue

        section_letter, number, short_title = match.groups()
        standard_id = f"{section_letter}{number}"

        levels = standards.setdefault(
            standard_id,
            {
                "id": standard_id,
                "section": section_letter,
                "title": short_title.strip(),
                "text": _collapse(wording),
                "evidence": _collapse(record.get("Evidence - EN") or ""),
                "levels": [],
            },
        )
        level = (record.get("Lvl") or "").strip()
        if level and level.startswith("Level") and level not in levels["levels"]:
            levels["levels"].append(level)

    if skipped:
        print(f"skipped {skipped} unparseable title rows", file=sys.stderr)

    return sorted(
        standards.values(), key=lambda s: (s["section"], int(s["id"][1:]))
    )


def _collapse(text: str) -> str:
    """Flatten the bulleted evidence cells into one line, keeping the bullets."""
    text = text.replace("•", "\n•")
    lines = [line.strip() for line in text.splitlines()]
    return " ".join(line for line in lines if line).strip()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv_path", type=Path)
    parser.add_argument("-o", "--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()

    standards = convert(args.csv_path)
    args.out.parent.mkdir(parents=True, exist_ok=True)

    with args.out.open("w", encoding="utf-8") as fh:
        fh.write(
            "# Derived from a licensed Imagine Canada export. Not for redistribution.\n"
        )
        for standard in standards:
            fh.write(json.dumps(standard, ensure_ascii=False) + "\n")

    with_evidence = sum(1 for s in standards if s["evidence"])
    print(f"wrote {len(standards)} standards to {args.out}")
    print(f"  {with_evidence} carry an evidence specification")
    print(f"  sections: {sorted({s['section'] for s in standards})}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
