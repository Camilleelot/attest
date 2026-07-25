"""Fetch Wikimedia Foundation governance policies as a redistributable policy corpus.

Why this source: WMF governance documents are published under CC BY-SA 4.0, so
unlike the standards corpus this content **can** ship in a public repo. That is
what makes the whole project reproducible by someone who clones it — they get
real policies written by a real organization, not my synthetic approximations.

CC BY-SA obligations are handled by writing attribution, a source link, the
licence, and a note of modifications into the header of every file. The only
modification made is converting MediaWiki `== headings ==` to markdown `##`, so
the corpus matches the shape of the synthetic set and the chunker sees the same
structure in both.

Politeness: batched requests (the extracts API caps at 20 pages per call), a
descriptive User-Agent, and a pause between batches. This is someone's
production wiki.

    python scripts/fetch_wikimedia_policies.py
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
import urllib.parse
import urllib.request
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUT = ROOT / "data" / "wmf"
API = "https://foundation.wikimedia.org/w/api.php"
LICENSE = "CC BY-SA 4.0"
USER_AGENT = (
    "attest-research/0.1 (accreditation-retrieval research project; "
    "https://foundation.wikimedia.org/wiki/Policy:Contents)"
)
BATCH = 1

# Curated to span the Imagine Canada Standards Program section structure.
# Sections D (HR) and E (volunteer involvement) are thin by nature — WMF's
# volunteer model is a global editing community, not a supervised program — and
# that gap is a documented limitation, not an oversight.
TITLES = [
    # A — board governance, ethics, privacy
    "Legal:Bylaws",
    "Policy:Conflict of interest policy",
    "Policy:Board of Trustees Code of Conduct",
    "Policy:Code of conduct policy",
    "Policy:Non-discrimination policy",
    "Policy:Pluralism, internationalism, and diversity policy",
    "Policy:Human Rights Policy",
    "Policy:Confidentiality agreement for nonpublic information",
    "Policy:Delegation of authority policy",
    "Whistleblower policy",
    "Policy:Privacy policy",
    "Policy:Data retention guidelines",
    "Policy:Access to nonpublic personal data policy",
    # B — financial accountability
    "Policy:Investment Guidance",
    "Policy:Credit card usage policy",
    "Policy:Expense reimbursement",
    "Policy:Purchasing and disbursements procedures",
    "Policy:Foreign Corrupt Practices Act Policy",
    # C — fundraising and donors
    "Policy:Fundraising principles",
    "Policy:Donor privacy policy",
    "Policy:Gift policy",
    "Policy:Endowment Gift Policy",
    # D/E — conduct at events, travel, participation
    "Policy:Friendly space policy",
    "Policy:Event ban policy",
    "Policy:Scholarship travel policy",
    "Policy:Open access policy",
]


def fetch_batch(titles: list[str]) -> list[dict]:
    """One title per call.

    TextExtracts advertises `exlimit=max`, but on this wiki a multi-title request
    returns the extract for only one or two pages and silently omits the rest —
    no error, just missing `extract` fields. That failure mode looks exactly like
    "those pages don't exist", which is how the first run produced a 2-document
    corpus and an eval that would have been quietly meaningless.

    Single-page requests are slower and correct. Correct wins.
    """
    params = {
        "action": "query",
        "prop": "extracts|info",
        "explaintext": "1",
        "exlimit": "1",
        "inprop": "url",
        "redirects": "1",
        "format": "json",
        "formatversion": "2",
        "titles": "|".join(titles),
    }
    request = urllib.request.Request(
        f"{API}?{urllib.parse.urlencode(params)}",
        headers={"User-Agent": USER_AGENT},
    )
    with urllib.request.urlopen(request, timeout=45) as response:
        payload = json.load(response)

    if "error" in payload:
        raise SystemExit(f"API error: {payload['error']}")
    return payload.get("query", {}).get("pages", [])


def slugify(title: str) -> str:
    title = re.sub(r"^(Policy|Legal|Resolution):", "", title)
    title = re.sub(r"[^A-Za-z0-9]+", "-", title).strip("-").lower()
    return re.sub(r"-+", "-", title)[:80]


def to_markdown(title: str, extract: str) -> str:
    """MediaWiki headings to markdown. The only content modification made."""
    lines = []
    for line in extract.splitlines():
        match = re.match(r"^(=+)\s*(.*?)\s*=+\s*$", line)
        if match:
            depth = min(len(match.group(1)), 5)
            lines.append(f"{'#' * (depth + 1)} {match.group(2)}")
        else:
            lines.append(line)
    body = "\n".join(lines)
    body = re.sub(r"\n{3,}", "\n\n", body).strip()
    return f"# {title}\n\n{body}\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("-o", "--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--min-chars", type=int, default=600)
    args = parser.parse_args()

    args.out.mkdir(parents=True, exist_ok=True)
    retrieved = date.today().isoformat()
    written, skipped = 0, []

    for start in range(0, len(TITLES), BATCH):
        batch = TITLES[start : start + BATCH]
        for page in fetch_batch(batch):
            title = page.get("title", "")
            extract = (page.get("extract") or "").strip()

            if page.get("missing") or not extract:
                skipped.append((title, "missing or empty"))
                continue
            if len(extract) < args.min_chars:
                skipped.append((title, f"too short ({len(extract)} chars)"))
                continue

            provenance = (
                f"<!--\n"
                f"Source:    {page.get('fullurl', '')}\n"
                f"Author:    Wikimedia Foundation\n"
                f"Licence:   {LICENSE}\n"
                f"Retrieved: {retrieved}\n"
                f"Modified:  MediaWiki heading syntax converted to markdown; no text changed.\n"
                f"-->\n\n"
            )
            # Heading first, provenance second: the corpus loader takes a
            # document's title from its first non-empty line.
            document = to_markdown(title, extract)
            first_line, _, rest = document.partition("\n")
            path = args.out / f"{slugify(title)}.md"
            path.write_text(f"{first_line}\n\n{provenance}{rest.lstrip()}", encoding="utf-8")
            written += 1

        if start + BATCH < len(TITLES):
            time.sleep(0.5)

    (args.out / "ATTRIBUTION").write_text(
        f"# Attribution\n\n"
        f"Every `.md` file in this directory is content from the Wikimedia Foundation "
        f"Governance Wiki, retrieved {retrieved} and used under **{LICENSE}**.\n\n"
        f"Author: Wikimedia Foundation. Per-file source URLs are in each file's header "
        f"comment.\n\n"
        f"Modification: MediaWiki heading syntax (`== x ==`) was converted to markdown "
        f"(`## x`). No wording was altered, added, or removed.\n\n"
        f"ShareAlike: this directory's contents remain under {LICENSE}. The rest of this "
        f"repository is separately licensed — see the top-level README.\n",
        encoding="utf-8",
    )

    print(f"wrote {written} policy documents to {args.out}")
    for title, reason in skipped:
        print(f"  skipped: {title} — {reason}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
