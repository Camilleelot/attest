# attest

**Retrieval over accreditation standards, with a measured evidence trail.**

Ask *"does our documentation satisfy Standard 4.2, and what evidence do we hold for it?"* — get back
ranked passages from your own policy corpus, each with a citation, plus an honest signal when the
answer is *we don't have anything for this*.

---

## One-liner

A compliance-evidence retrieval system for nonprofits going through accreditation: point it at your
policy folder, and it maps each standard to the documents that actually attest to it — with retrieval
quality measured against a hand-labeled golden set rather than asserted.

## Validated need (observed, pre-build)

Accreditation programs like Imagine Canada's Standards Program require an organization to
demonstrate compliance against ~100 discrete standards, each needing documentary evidence drawn
from policies written years apart by people who have since left. The work is real and it is
currently done by hand, in spreadsheets, by one coordinator reading everything.

Observed directly: one accreditation cycle, 103 standards, every department, evidence assembled
manually. The bottleneck was never judgment — it was *finding the paragraph*.

## Why this is a retrieval problem and not a search problem

Standards are written in normative register ("the organization shall maintain a documented
process for...") and policies are written in operational register ("staff submit the form to their
supervisor within 5 business days"). They rarely share vocabulary. Keyword search fails on exactly
the pairs that matter most, which is why the baseline below exists — to prove that, not assume it.

---

## Baseline (collect before the interesting work)

**BM25 keyword retrieval** over the same corpus, same chunking, same golden set. This is the
pre-period. Every later number is reported as a delta against it.

Rationale: a dense-retrieval project that never measures against keyword search cannot tell you
whether the embeddings did anything. Most don't. This one does.

## Success metrics

- **M1 (retrieval):** recall@5 ≥ 0.80 on the golden set — the correct evidence passage appears in
  the top 5 for at least 4 of every 5 standards.
- **M2 (over baseline):** dense retrieval beats BM25 recall@5 by ≥ 15 percentage points. If it
  doesn't, that is the finding and it gets written up as one.
- **M3 (abstention):** on standards with *no* supporting evidence in the corpus, the system says so
  rather than returning a confident wrong passage. Measured on deliberately-unsupported held-out
  standards.

M3 matters more than M1 for this domain. A compliance tool that invents evidence is worse than no
tool, because the failure is silent and it surfaces during an audit.

---

## Build chain

- **v0 — baseline.** Corpus loader, chunker, BM25 retrieval, golden set, eval harness reporting
  recall@k and MRR. No embeddings anywhere. Produces the number everything else is judged against.
- **v1 — dense.** Cohere `embed-v4.0` over the same chunks, vector store, same eval. Report delta.
- **v2 — rerank.** Cohere Rerank over the v1 candidate set. Report delta.
- **v3 — answers.** Grounded generation with mandatory inline citations, plus abstention when
  retrieval confidence is below threshold. M3 gets measured here.

Each stage is a separate commit with its eval output committed alongside. The point is the
progression, not the endpoint.

## Eval plan

`evaluation/golden.jsonl` holds hand-labeled `standard_id → evidence_chunk_id` pairs. Every run
writes a timestamped report to `evaluation/reports/`.

Logged per run: recall@1/3/5/10, MRR, per-standard hits and misses, and a **failure taxonomy** —
every miss classified as one of:

| Code | Failure |
|---|---|
| `VOCAB` | Standard and evidence share no vocabulary; embedding didn't bridge the register gap |
| `SPLIT` | Correct evidence spans a chunk boundary and neither half is sufficient |
| `DISTRACT` | A superficially similar wrong passage outranked the right one |
| `ABSENT` | No adequate evidence exists in the corpus (correct behaviour — should abstain) |
| `MULTI` | Standard requires evidence assembled from several documents; single-passage retrieval can't satisfy it |

The taxonomy is the deliverable. Anyone can report recall@5. The interesting artifact is knowing
*which kind* of compliance question retrieval is bad at — my prior is that `MULTI` and `VOCAB`
dominate, and that `MULTI` is not fixable by better embeddings.

## Skeptic log

Named objections recorded verbatim at v0, v1, and v3, with responses and whether they held up.
Adoption or honest churn — both are findings.

## Out of scope (v3)

Compliance *judgment* (whether evidence is sufficient is a human call — this tool finds, it does
not rule), multi-tenant hosting, write-back into evidence trackers, any standards program other
than the one loaded, and legal advice of any kind.

---

## Results

Full working, predictions, and failure analysis in [`evaluation/FINDINGS.md`](evaluation/FINDINGS.md).

| Standards | Policies | Retriever | recall@1 | recall@5 | MRR |
|---|---|---|---|---|---|
| synthetic | synthetic | bm25 | 0.357 | 0.714 | 0.546 |
| synthetic | synthetic | dense | 0.786 | 1.000 | 0.893 |
| synthetic | synthetic | rerank | 0.929 | 1.000 | 0.964 |
| real | synthetic | dense | 0.667 | 1.000 | 0.800 |
| **real** | **real** | bm25 | 0.467 | 0.800 | 0.622 |
| **real** | **real** | **dense** | **0.533** | **0.867** | **0.680** |

The last two rows are the only ones that mean anything. The synthetic corpus — which I wrote
myself, on both sides — **overstated recall@1 by 25 points**, and it inflated dense
retrieval's advantage over keyword search roughly fivefold. Both results are in FINDINGS
with the mechanism.

That gap is the point of this repository. The pipeline is ordinary; the honest measurement
of it is not.

## Data and provenance

Three corpora, three different licensing situations, handled differently:

| Path | What | Licence | In git? |
|---|---|---|---|
| `data/standards/`, `data/policies/` | Synthetic, written for this project | Same as code | yes |
| `data/wmf/` | Wikimedia Foundation governance policies | **CC BY-SA 4.0** | yes, with attribution |
| `data/real/` | Imagine Canada Standards Program export | All rights reserved | **no — gitignored** |

`data/real/` holds licensed material and is never committed. `scripts/import_gap_analysis.py`
regenerates it from your own copy of the export; the measurements derived from it are
published here, the text is not.

`data/wmf/` **is** redistributable, which is what makes this repo reproducible — clone it and
you get real policies from a real organization. Per-file source URLs and licence are in each
file's header comment; see [`data/wmf/ATTRIBUTION`](data/wmf/ATTRIBUTION). Under ShareAlike,
that directory stays CC BY-SA 4.0 regardless of how the rest of the repo is licensed.

If you point this at your own documents: use material you have the right to use. Do not load
a former employer's internal policies into a public repo.

## Setup

```bash
uv sync
cp .env.example .env   # COHERE_API_KEY for dense/rerank; bm25 needs no key
```

Synthetic corpus, no API key:

```bash
uv run attest eval --retriever bm25
```

Real policies (CC BY-SA, ships with the repo) against real standards — needs `data/real/`:

```bash
uv run attest eval --retriever dense --standards data/real/standards.jsonl --policies data/wmf --golden evaluation/golden-wmf.jsonl
```

Refetch the Wikimedia corpus:

```bash
uv run python scripts/fetch_wikimedia_policies.py
```

## Abstention (M3)

Whether the tool says *"you have nothing for this standard"* instead of guessing. On a
compliance corpus this matters more than recall: a fabricated citation is a silent failure
that surfaces during an audit.

```bash
uv run attest abstain --retriever dense --standards data/real/standards.jsonl \
    --policies data/wmf --golden evaluation/golden-wmf.jsonl
```

Measured over 15 supported and 28 unsupported standards, where absence was verified by
keyword probe rather than assumed:

| Operating point | Fabrications | Answered right | Useful rate |
|---|---|---|---|
| zero-fabrication (dense) | 0/28 | 7/15 | 0.467 |
| zero-fabrication (rerank) | 0/28 | 8/15 | 0.533 |
| 3.6% fabrication (dense) | 1/28 | 9/15 | 0.600 |

**Refusing to ever fabricate costs 53% of answerable standards** — likely too conservative
to deploy. Accepting one fabricated answer across twenty-eight genuine gaps recovers a third
of that. Whether that trade is acceptable is an interface question, not a retrieval one:
the output is *candidate evidence to verify*, never an answer.

An earlier version of this measurement used only 6 unsupported standards and reported the
zero-fabrication cost as 20%. It was wrong by 33 points, and it also produced a confident,
mechanistically-explained, entirely spurious conclusion about which scoring signal was
better. See FINDINGS v5a — that write-up is the most useful thing in this repository.

## Status

v0–v5 complete: BM25 baseline, dense retrieval, cross-encoder rerank, chunk sweep, real
standards, real policies, abstention.

Open items, in the order I would take them:

1. **Grow the unsupported set.** Every M3 conclusion rests on six items. Unsupported labels
   are cheap — they need no evidence hunting, only the judgement that nothing qualifies.
2. **Span precision.** recall@k cannot distinguish a returned sentence from a returned
   document, which makes the chunk-size sweep uninterpretable. See FINDINGS v2a.
3. **Grounded generation with citations.** Retrieval and abstention are done; the answer
   layer is not built.
4. **Re-run rerank ranking against `data/wmf`.** The v2 result is synthetic-only and should
   not be quoted until it is redone.
5. **Document-existence checking.** Many real evidence specs ask *"a copy of the policy"* —
   a coverage problem, not a retrieval one, and probably the more valuable tool.

## Licence

Code is MIT. **`data/wmf/` is CC BY-SA 4.0** (Wikimedia Foundation) and stays that way under
ShareAlike regardless of the MIT grant — see [`data/wmf/ATTRIBUTION`](data/wmf/ATTRIBUTION).
`data/real/` is licensed third-party material and is not in this repository at all. Full
terms in [LICENSE](LICENSE).
