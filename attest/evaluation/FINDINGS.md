# Findings

Predictions are recorded in `golden.jsonl` **before** each stage runs and are never edited
afterwards. Where a prediction was wrong, it stays wrong on the record and the actual
outcome is written here. That is the point of writing them down.

---

## v0 — BM25 baseline (2026-07-24)

Corpus: 8 policy documents → 25 chunks (900 char target, 150 overlap).
Golden set: 16 standards — 14 with labeled evidence, 2 deliberately unsupported.

| Metric | Value |
|---|---|
| recall@1 | 0.357 |
| recall@3 | 0.714 |
| recall@5 | **0.714** |
| recall@10 | 0.857 |
| MRR | 0.546 |

**M1 target is recall@5 ≥ 0.80. The baseline is 0.714, so M1 is not met by keyword search** —
which is the result the project needs in order for the v1 comparison to mean anything. Two
standards are not retrieved at all within the top 10.

### Predictions vs. what happened

I predicted five failures. Two of them did fail, three did not, and the two standards that
actually broke were ones I had not flagged at all. Scored honestly:

| Standard | Predicted | Actual | Verdict |
|---|---|---|---|
| S1.1 conflict of interest | `VOCAB` | found @1 | **wrong** — "declare"/"disposition" carried enough signal |
| S2.1 segregation of duties | `VOCAB` | found @1 | **wrong** — "approve"/"recording"/"reconciliation" overlapped |
| S5.2 fundraising complaints | `DISTRACT` (employee handbook competing) | not found @10; right document, wrong chunk | **wrong mechanism** |
| S4.2 volunteer screening | `MULTI` | found | partially — retrieval succeeded, but only one of two required documents |
| S1.2 board orientation | *no prediction* | **not found @10** | missed entirely |

So: 2 of 5 predictions survived, and my hit rate on *which* standards would break was worse
than chance. Worth stating plainly, because the failure taxonomy is the deliverable and a
taxonomy I can't predict against is a taxonomy I don't understand yet.

### What actually broke

**S1.2 — board orientation.** The word "orientation" appears verbatim in the Volunteer
Program Guide. The Board Governance Policy never uses it — it says *"each incoming director
sits down with the Chair and the Executive Director for a half-day session."* BM25 scored
the literal match at 13.1 and the correct passage nowhere in the top 10.

This is `VOCAB` **causing** `DISTRACT`, which my taxonomy currently treats as two separate
codes. They aren't independent: a vocabulary gap in the right document is what lets a
literal match in the wrong document win. The taxonomy needs a compound code or an ordering.

**S5.2 — fundraising complaints.** The standard says *complaints*. The policy says
*"Anyone may object to the way we fundraise"* and calls them *objections* throughout — the
word "complaint" never appears in the section. BM25 fell back to matching "fundraising" in
the document's title chunk, returning the right document and the wrong passage.

Note this failure is invisible to any eval scored at document level. It only shows up
because the golden set labels a quote, not a doc. That design decision paid for itself on
the first run.

### Standing hypothesis for v1

Dense retrieval should fix both, since both are pure synonym gaps —
*orientation* ≈ *half-day session covering duties*, *complaint* ≈ *objection*. If
embeddings do **not** close these two, the problem is not lexical and the whole framing of
this project is wrong. That is a real falsification condition and it is the first thing to
check when v1 runs.

Expected: recall@5 from 0.714 → ≥ 0.85. M2 requires a ≥ 15pt gain, so anything under 0.86
is a miss against the stated target.

### Caveat on the baseline

BM25 here uses no stemming (see `retrieve.py`). *Document*/*documented*/*documentation* are
distinct terms, which costs the baseline some recall and flatters v1's delta. If the v1 gain
looks large, re-run the baseline with a stemmer before believing it.

---

## v1 — dense retrieval, Cohere `embed-v4.0` (2026-07-24)

Same chunks, same golden set, same eval. 1536-dim embeddings, asymmetric
(`search_document` for chunks, `search_query` for standards), exhaustive cosine search.

| Metric | BM25 | Dense | Δ |
|---|---|---|---|
| recall@1 | 0.357 | 0.786 | **+42.9pt** |
| recall@3 | 0.714 | 1.000 | +28.6pt |
| recall@5 | 0.714 | **1.000** | **+28.6pt** |
| recall@10 | 0.857 | 1.000 | +14.3pt |
| MRR | 0.546 | 0.893 | +0.347 |

**M1 met** (recall@5 ≥ 0.80). **M2 met** (required ≥ 15pt gain; got 28.6).

### The falsification condition held

v0 stated: if embeddings do not close S1.2 and S5.2, the lexical framing of this project is
wrong. Both are now retrieved — S1.2 at rank 1, S5.2 at rank 1. *Orientation* ≈ *half-day
session covering duties* and *complaint* ≈ *objection* are exactly the gaps dense retrieval
is for. The framing survives.

### Do not celebrate a perfect recall@5

recall@3 hit 1.000, which means **the benchmark is saturated and can no longer measure
anything above k=3.** v2 (rerank) cannot demonstrate an improvement against a ceiling.

The honest reading of a perfect score on a 16-standard, 8-document corpus that I wrote
myself is *the eval is too easy*, not *the system is solved*. Semantic correspondence
between standards and policies is cleaner here than in a real document set assembled over a
decade by different authors. Before v2 means anything, the corpus needs more documents
(more chances to be wrong) and the golden set needs to be several times larger.

Live metrics from here are **recall@1 (0.786) and MRR (0.893)**. Those still have headroom.

### What still fails, and why it is a different failure

Three standards retrieve correctly but not at rank 1 — and all three are outranked by
*another chunk of the correct document*:

| Standard | Rank | Outranked by |
|---|---|---|
| S3.2 documented complaint procedure | 2 | `employee-handbook#001` |
| S3.3 performance feedback | 2 | `employee-handbook#001` |
| S6.1 retention and secure disposal | 2 | `privacy-and-records-policy#000` |

Zero cross-document confusions remain. Every v0 failure was *wrong document*; every v1
failure is *right document, wrong span*. The problem changed character entirely between
stages, from a semantic problem to a segmentation one — this is `SPLIT`, and no amount of
better embedding fixes it.

Two things follow. First, `SPLIT` is a chunking parameter problem, so it should respond to a
`target_chars` sweep, which the eval can now run because the golden set labels quotes rather
than chunk ids. Second, it is precisely what a cross-encoder reranker is good at, since
rerank scores the query against each candidate span directly instead of comparing
pre-computed vectors.

### Prediction for v2 (recorded before running)

Rerank lifts recall@1 from 0.786 to ≥ 0.93 (at most one rank-1 failure remaining) and MRR
above 0.95, with no change to recall@3+ because there is nowhere left to go. If rerank does
**not** move recall@1, the three failures are chunking artifacts that reranking cannot see
past, and the correct fix is a chunk-size sweep rather than another model in the pipeline.

---

## v2 — cross-encoder rerank, Cohere `rerank-v3.5` (2026-07-24)

Two stages: a first-stage retriever returns `candidate_depth` chunks, the reranker scores
each (query, chunk) pair jointly and reorders.

| Metric | BM25 | Dense | **Rerank(dense, d=20)** |
|---|---|---|---|
| recall@1 | 0.357 | 0.786 | **0.929** |
| recall@3 | 0.714 | 1.000 | 1.000 |
| recall@5 | 0.714 | 1.000 | 1.000 |
| MRR | 0.546 | 0.893 | **0.964** |

### Scoring the prediction

- "at most one rank-1 failure remaining" — **correct**, exactly one (S3.1).
- "MRR above 0.95" — **correct**, 0.964.
- "recall@1 ≥ 0.93" — **badly specified, and my fault.** The result is 13/14 = 0.9286.

That third one is worth dwelling on. With n = 14, recall@1 can only take the 15 values
k/14. There is **nothing between 0.9286 and 1.0**, so a threshold of 0.93 was unreachable
the moment I wrote it — it silently demanded a perfect score. The lesson is not about
retrieval at all: on a small golden set, state targets as *counts* ("at most one failure"),
never as decimals, because decimals imply a precision the denominator cannot deliver. The
parenthetical I wrote as an aside was the only part of that prediction that was properly
specified.

### The remaining failure is still SPLIT

S3.1 sits at rank 2, outranked by `personnel-screening-procedure#001` — the *same document*,
adjacent chunk. Rerank fixed two of the three v1 segmentation failures and could not fix the
third. As predicted in v1: what remains is a chunking artifact, and the next move is a
`target_chars` sweep, not another model.

### The ablation, which is the real finding

Reranking is expensive. Does the first stage still matter? Two runs:

| Pipeline | recall@1 | recall@5 | MRR |
|---|---|---|---|
| Rerank over **dense**, depth 20 | 0.929 | 1.000 | 0.964 |
| Rerank over **BM25**, depth 20 | 0.929 | 1.000 | 0.964 |
| Rerank over **BM25**, depth 5 | — | **0.714** | 0.679 |

Two things fall out, and they point in opposite directions:

**At depth 20 the results are byte-identical.** Same score, same single failure. Given
cheap keyword candidates, the reranker reconstructs everything the embeddings bought.

**But do not conclude that embeddings are unnecessary** — that reading is an artifact of a
toy corpus. Depth 20 out of 25 chunks means the first stage is passing 80% of the corpus
through and is barely filtering at all. On a realistic corpus of 25,000 chunks, depth 20 is
a filter of 0.08%, and which 20 chunks arrive is almost the entire problem. The d=20
equivalence measures the corpus being small, not the embeddings being useless.

**Depth 5 shows what the first stage actually controls.** recall@5 lands at 0.714 —
*exactly* BM25's own recall@5. Not a coincidence: a reranker can only reorder what it is
handed, so first-stage recall is a hard ceiling on the pipeline. Meanwhile MRR rose from
0.546 to 0.679 on that same candidate set, because reordering is precisely what it *can* do.

Stated cleanly, and this is the sentence worth keeping:

> **The first stage sets the ceiling. The reranker sets the ordering.**

Which is why `candidate_depth` is a parameter and not a constant, and why the honest version
of "we added a reranker and it got better" is "we added a reranker, and here is the depth at
which that stops being true."

### Operational note

Trial keys allow 10 requests/minute and one eval run needs 16, so the first attempt died at
a 429 mid-run — producing a partial result that, uncaught, would have looked exactly like a
retrieval regression. `rerank.py` now paces to the documented limit and retries with
exponential backoff and jitter. Backoff fired three times during the v2 run and recovered
each time.

This is the failure mode the embedding cache was written to prevent in v1, arriving from a
different direction. Anything measured across a rate-limited API needs the retry path built
before the first real run, or the numbers are not measurements.

---

## v2a — chunk size sweep, and the metric eating itself (2026-07-24)

v1 and v2 both concluded that the residual failures were segmentation, so: sweep
`target_chars` against dense retrieval, everything else fixed.

| target_chars | chunks | recall@1 | recall@5 | MRR | rank-1 failures |
|---|---|---|---|---|---|
| 400 | 61 | 0.500 | 1.000 | 0.726 | 7 |
| 600 | 46 | 0.714 | 1.000 | 0.857 | 4 |
| 900 | 25 | 0.786 | 1.000 | 0.893 | 3 |
| 1200 | 17 | 0.857 | 1.000 | 0.929 | 2 |
| 1600 | 15 | **0.929** | 1.000 | **0.964** | 1 |

Monotonic. And the headline is genuinely striking:

> **Dense retrieval at 1600 chars (0.929 / 0.964) exactly equals rerank at 900 chars
> (0.929 / 0.964).** Tuning a free parameter matched adding a second paid model.

Which is where you are supposed to stop, write "chunk size is an underrated lever," and ship
it. That conclusion is wrong.

### Why bigger chunks "win"

The corpus has 8 documents. At 1600 chars it has 15 chunks — **1.9 chunks per document.** A
chunk is now approximately a whole document, and retrieval has quietly degenerated into an
8-way multiple choice. Of course recall@1 climbs: the answer space collapsed.

The sweep did not find a better system. It found the chunk size at which the *task stops
being the task*.

### This makes the metric adversarial to the product

The point of this tool is a citation someone can act on — the paragraph, so a compliance
coordinator does not have to re-read the policy. That is the entire value proposition
against the status quo, which is *reading the whole binder*.

recall@1 does not measure that at all. It asks only "was the right chunk first," and a chunk
containing the whole document is trivially "right." So:

**As chunk size grows, the metric improves and the product gets worse.** At 1600 chars the
system scores 0.929 while handing the user back a document and saying "it's in here
somewhere" — which is precisely the problem they came with.

Goodhart, in about forty lines of shell. Worth recording because I walked straight into it:
the sweep was run to fix a segmentation failure, and it "succeeded" by deleting the
segmentation.

### What the eval is actually missing

There is no term for **span precision** — how much of the returned chunk is the evidence
versus padding. Two systems can both score recall@1 = 1.0 while one returns a 90-character
sentence and the other returns a 1600-character document. Only one of those is useful, and
this harness cannot currently tell them apart.

Fix, for the next stage: report a length-aware measure alongside recall — e.g. the ratio of
labeled-quote length to returned-chunk length for each hit — and treat any recall gain that
comes with a falling ratio as suspect rather than as progress.

Until that exists, **900 chars stays the operating point.** Not because it scores best (it
does not) but because it is the largest size at which chunks are still meaningfully smaller
than documents, and the scoreboard above cannot be trusted to choose.

### Standing correction to v2

The v2 ablation said rerank and dense are interchangeable at depth 20. This sweep adds the
qualifier: they are interchangeable *at a chunk size where the metric has already stopped
discriminating*. Neither result should be quoted without the other.

---

## v3 — real standards, and query expansion (2026-07-24)

73 real Imagine Canada Standards Program (Level 3) standards imported from a licensed
export. **The corpus is gitignored and is not redistributed**; only these measurements are.
18 of the 73 were hand-labeled against the unchanged synthetic policy corpus — 15 with
evidence, 3 deliberately unsupported. A15/D5/D13 are "Not applicable" at Level 3 and are
excluded.

Holding the policy corpus, retriever, and chunk size constant and swapping only the
*queries* isolates one question: does real regulatory language break what we built?

### It does. Modestly, but it does.

| | Synthetic standards | Real standards |
|---|---|---|
| recall@1 | 0.786 | **0.667** |
| recall@5 | 1.000 | 1.000 |
| MRR | 0.893 | **0.800** |

Not a controlled comparison — different golden sets, 16 items vs 18 — so treat it as
directional. But the direction is the one I suspected in v1 and could not measure: **the
standards I wrote myself were easier than the real ones.** Writing both sides of a benchmark
in one sitting produces cleaner semantic correspondence than real regulatory drafting does,
and it inflated the earlier numbers by roughly 12 points of recall@1.

That is the single most useful thing the real corpus bought, and it cost one afternoon of
labeling.

### Query expansion: a real tradeoff, not an improvement

Each real standard carries the standards body's own *evidence specification*. Folding it
into the query:

| | wording only | + evidence spec | Δ |
|---|---|---|---|
| recall@1 | 0.667 | 0.800 | **+13.3pt** |
| recall@3 | 0.867 | 0.867 | 0 |
| recall@5 | **1.000** | 0.933 | **−6.7pt** |
| MRR | 0.800 | 0.847 | +0.047 |

Expansion **sharpens the top of the ranking and blows one standard out of the top 5
entirely.** E1 (volunteer policies) fell from rank 2 to rank 8.

The mechanism is visible in what outranked it: `privacy-and-records-policy`. E1's evidence
spec asks for *copies of the policies* and *the date the policies were reviewed* — and the
privacy policy is the document in the corpus most saturated with dates, retention periods,
and review language. The expansion did not add volunteer signal; it added **document-
administration boilerplate**, and that boilerplate is shared across all 73 evidence specs.

Generalizing: evidence specs help where they add domain specificity and hurt where they add
generic artifact vocabulary ("a copy of the policy", "a link to the page on the website",
"the date it was approved"). Since most specs contain both, expansion is a wash on average
and high-variance per standard — which is exactly the shape that looks like a win if you
only report the mean.

**Recommendation: do not ship expansion as an unconditional default.** Either strip the
boilerplate stems from evidence specs before embedding, or use expansion only as a
tiebreaker on the top-k rather than as the primary query.

### The framing error the real data exposed

A material share of the real evidence specs do not ask for a passage at all. They ask for
*"a copy of the policy"*, *"a link to the page on the organization's website"*, *"the table
of contents from the HR manual"*, *"an example of board minutes"*.

For those standards the correct answer is **which document exists**, not which paragraph
says so. Passage-level retrieval is the wrong granularity for them, and `recall@1` over
chunks is scoring a task the standard is not asking for.

This bisects the problem into two tools that were being built as one:

1. **Document-existence checking** — "do you have a privacy policy at all?" Nearer to a
   classification/coverage problem than retrieval, and probably the more valuable half,
   since the expensive failure in accreditation is discovering a missing policy late.
2. **Passage retrieval** — "which paragraph demonstrates the process?" What this system
   currently does, correct for the subset of standards asking for a described *process*.

I built (2) and assumed it covered (1). It does not, and no amount of retrieval tuning fixes
that — it is a scoping error, and only the real standards surfaced it.

### Prediction scoring

A14 was predicted `DISTRACT` — correct in kind, wrong in specifics. I expected the internal
complaints passage in `employee-handbook` to compete with the external-stakeholder standard.
The actual competitor was `board-governance-policy#000` in both conditions. Right that
something would outrank it, wrong about what.

---

## v4 — real policies: Wikimedia Foundation corpus (2026-07-24)

Both sides are now real. 25 Wikimedia Foundation governance documents (336 chunks, 13× the
synthetic corpus) fetched under **CC BY-SA 4.0** and redistributed in `data/wmf/` with
per-file attribution. 21 real standards hand-labeled against them — 15 supported, 6
deliberately unsupported where WMF genuinely has no counterpart.

WMF was chosen because its governance documents are *openly licensed*, not merely public.
That distinction is what makes this repo reproducible: a stranger can clone it and get the
same numbers, which was impossible while the policy corpus was my own invention.

### The whole progression, in one table

| Standards | Policies | Retriever | recall@1 | recall@5 | MRR |
|---|---|---|---|---|---|
| synthetic | synthetic | dense | 0.786 | 1.000 | 0.893 |
| **real** | synthetic | dense | 0.667 | 1.000 | 0.800 |
| **real** | **real** | dense | **0.533** | **0.867** | **0.680** |
| **real** | **real** | bm25 | 0.467 | 0.800 | 0.622 |

**The toy benchmark overstated recall@1 by 25 points and MRR by 0.21.** Every number this
project reported before v4 was measuring a corpus I had authored to be findable.

### The v1 headline does not survive contact with real data

v1's conclusion was that dense retrieval decisively beats keyword search: +28.6pt recall@5,
+0.35 MRR, and both total misses fixed. On real standards against real policies:

| | BM25 | Dense | Δ |
|---|---|---|---|
| recall@1 | 0.467 | 0.533 | +6.6pt |
| recall@3 | 0.800 | 0.800 | **0** |
| recall@5 | 0.800 | 0.867 | +6.7pt |
| MRR | 0.622 | 0.680 | +0.058 |

The advantage shrinks to roughly a fifth of what the synthetic corpus reported, and vanishes
entirely at k=3. Dense retrieval still wins — but "decisively" was a property of my test
data, not of the method.

The mechanism is legible in hindsight. I built the synthetic corpus around *engineered
synonym gaps* (complaint/objection, orientation/half-day session), which is precisely the
condition dense retrieval exists to fix, so it swept. Real institutional documents are long,
heterogeneous, and saturated with shared governance vocabulary that keyword matching handles
perfectly well. The gaps are there, but they are a smaller share of the problem than a
corpus designed to contain them.

**Generalized: a benchmark built to demonstrate a technique will demonstrate it.** The
synthetic corpus was not neutral test data — it encoded my hypothesis, then confirmed it.

### A self-inflicted bug the real corpus exposed

The CC BY-SA provenance block written into every fetched file — source, author, licence,
retrieval date — was being **indexed as retrievable content**. Byte-identical across all 25
documents, so it planted the same text in every one: a hub that short documents could not
outweigh. Chunk `#000` of the non-discrimination policy was *entirely* boilerplate.

Stripping HTML comments at load time (attribution stays in the file, out of the index) moved
dense recall@3 0.733 → 0.800, recall@5 0.800 → 0.867, MRR 0.650 → 0.680.

Worth noting what kind of bug this is: not a modelling error, a **pipeline hygiene** error,
introduced by solving a licensing requirement without asking what it did to the index. It
was invisible on the synthetic corpus, which had no attribution headers. Real data brought
both the licence obligation and the bug it caused.

### Two failures survive everything

`A25` (anti-harassment) and `A27` (equity and inclusion) are missed by **both** retrievers at
k=10, before and after the fix.

`A25` was predicted `VOCAB` and the prediction holds: WMF's anti-harassment provisions live
in a document called the *Friendly Space Policy*, which never uses the word "harassment" in
its title. Neither keyword nor embedding retrieval bridges an institution's private naming
convention — and every organization has these. This is the failure mode that matters most
for a real deployment, and neither method touches it.

Both queries instead return `wikimedia-foundation-gift-policy#012`, which turns out **not**
to be a retrieval pathology: that chunk contains a genuine anti-retaliation clause protecting
anyone who "reports a concern about workplace harassment." A harassment provision buried in a
gift policy is exactly the organic messiness a synthetic corpus never produces — the right
topic in the wrong document, which is harder than a wrong answer because it looks correct.

### Standing correction

Every conclusion in v1 and v2 was drawn on the synthetic corpus and should be read as
*upper bounds*, not estimates. The v2 rerank result in particular has not been re-run against
`data/wmf` and should not be quoted until it has.

---

## v5 — M3, abstention (2026-07-24)

Measured on real standards against the real WMF corpus: 15 supported, 6 unsupported.

The tool answers when its top hit clears a score threshold and stays silent otherwise. The
two errors are not interchangeable and are never summed:

- **fabrication** — answered an unsupported standard. Silent, and surfaces at audit.
- **false abstention** — stayed silent on a supported one. Visible, and the fallback is the
  manual search the coordinator does today.

So the operating point is chosen as *maximize useful answers subject to zero fabrication*,
not by blending the two into one score.

### Zero fabrication is reachable, and it is not free

| Signal | Threshold | Answered right | Answered wrong | Falsely abstained | Useful rate |
|---|---|---|---|---|---|
| dense cosine | 0.4237 | 11/15 | 1/15 | 3/15 | **0.733** |
| rerank relevance | 0.2193 | 10/15 | 3/15 | 2/15 | 0.667 |

Both reach 0/6 fabrication. Both pay 13–20% of supported standards to get there.

### My hypothesis was wrong

I expected the cross-encoder to be the better abstention signal — it reads query and passage
together, so "is this relevant at all" should be exactly its strength, whereas cosine
similarity is well known to be good at ranking and poor as an absolute scale.

**Dense cosine won.** Higher useful rate (0.733 vs 0.667) and a third as many wrong answers
(1 vs 3) at the same zero-fabrication constraint.

The visible mechanism: rerank's scores on unsupported standards run as high as ~0.19 against
a full range of 0.076–0.819. The cross-encoder confidently assigns moderate relevance to
passages that are *topically adjacent but evidentially useless* — D10 (performance
evaluation) pulls HR-flavoured text that discusses people without documenting any evaluation
process. Reading the pair together makes it better at judging topical fit, which is not the
same thing as judging whether the passage constitutes evidence.

**Caveat that outweighs the result: n = 6 unsupported.** One item moving changes the
fabrication rate by 17 points. This comparison cannot bear the weight of "cosine beats
rerank for abstention" as a general claim — it is a result on six items and the honest
statement is that the difference is within the noise this corpus can resolve. Growing the
unsupported set is the highest-value next work on M3, and it is cheap: unsupported labels
need no evidence hunting, only the judgement that nothing in the corpus qualifies.

This is the same small-n trap as the v2 recall@1 threshold, arriving in a new place. Having
learned it once did not stop me from designing an experiment that runs into it again.

### The product judgement

Ship at the zero-fabrication threshold and accept the false abstentions.

The asymmetry justifies it. A false abstention costs a coordinator the manual search they
were already doing — the tool is no worse than the status quo on those standards. A
fabrication costs them a gap discovered during accreditation review. Trading three of the
former to remove all of the latter is not a close call, and 11 of 15 standards answered
correctly with nothing invented is a real reduction in work.

Note that "answered wrong" (1/15 for cosine) is *not* covered by this argument — a confident
wrong passage on a supported standard has the same failure shape as a fabrication. It is
smaller here, but it is the number to watch as the corpus grows.

### ⚠️ Superseded by v5a — read that section before quoting anything above

The unsupported set was grown from 6 to 28 and **every conclusion in this section changed,
including the one I was most confident about.** The numbers above are retained as a record of
what six items appeared to show.

### A27 abstains under both signals

Equity and inclusion falsely abstains regardless of signal, and it was also a total retrieval
miss in v4. Its target — the WMF non-discrimination policy — is one of the shortest documents
in the corpus at two chunks. Short documents produce few, low-similarity chunks and lose to
long documents that mention the topic in passing. Worth flagging as a candidate `LENGTH`
failure mode not currently in the taxonomy.

---

## v5a — the unsupported set grows from 6 to 28, and v5 falls over (2026-07-24)

22 additional standards labeled unsupported. Absence was **verified, not assumed**: each was
probed against all 25 documents with topic keyword sets, returned zero hits, then reviewed by
hand. Candidates whose probe returned any hit were dropped rather than argued about — a false
`unsupported` label scores the tool as fabricating when it was right, which corrupts the exact
metric being measured.

Golden set is now 43 items: 15 supported, 28 unsupported.

### Finding 1: zero fabrication is far more expensive than six items suggested

Dense cosine, at the zero-fabrication operating point:

| | n=6 unsupported | n=28 unsupported |
|---|---|---|
| threshold | 0.4237 | 0.5178 |
| answered right | 11/15 | **7/15** |
| falsely abstained | 3/15 | **8/15** |
| useful answer rate | 0.733 | **0.467** |

v5 reported that zero fabrication costs ~20% of answerable standards. **It costs 53%.**

The mechanism is obvious once stated: with six unsupported standards it was easy for none of
them to score highly, so a modest threshold sufficed. With twenty-eight, some unsupported
standards inevitably score high — a policy corpus always contains something topically near
"risk management" or "compensation practices" — and the threshold must rise past them,
dragging genuine evidence below the bar with it.

Note also that the *old* threshold (0.4237) fabricates on **6 of 28 = 21%** of unsupported
standards. The v5 operating point was not safe; it only looked safe against a test set too
small to contain a counterexample.

### Finding 2: I was wrong about being wrong

v5 concluded that dense cosine beats the cross-encoder as an abstention signal, and I wrote
a mechanism explaining why. At n=28:

| Signal | Threshold | Right | Wrong | Falsely abstained | Useful rate |
|---|---|---|---|---|---|
| dense cosine | 0.5178 | 7/15 | 0/15 | 8/15 | 0.467 |
| rerank relevance | 0.4922 | 8/15 | 1/15 | 6/15 | **0.533** |

**The ordering reversed.** Rerank now wins, which is what I originally predicted before the
n=6 run appeared to falsify it.

This is the worst kind of error and it is worth naming precisely. I did not merely report a
noisy number. I reported a noisy number, then **constructed a confident mechanistic
explanation for it** — that a cross-encoder judges topical fit rather than evidentiality —
which was plausible, which I believed, and which was explaining nothing but sampling noise.
The caveat I wrote in the same section ("this comparison cannot bear the weight of the claim,
n=6") was correct, and I let the narrative outrank it anyway.

A wrong number is a measurement problem. A wrong number wearing a theory is an epistemics
problem, and it is much harder to catch, because the theory makes the number feel earned.

### Finding 3: and the flip is still not significant

The honest conclusion is not "rerank wins after all."

The useful-rate gap at n=28 is 0.533 vs 0.467 — **one standard out of fifteen.** The
supported set never grew; only the unsupported side did. So the comparison that flipped is
still resting on a margin of a single item, and the correct statement remains what the v5
caveat said: *this corpus cannot distinguish these two signals.*

Both v5's conclusion and its reversal are overreach. Replacing one overclaim with its
opposite is not progress. **What actually improved is the fabrication measurement**, which
went from 6 items to 28 and moved a headline number by 27 points — that part is real.

To resolve the signal comparison, the *supported* set needs to grow, and that is expensive:
each supported label requires finding and quoting genuine evidence, unlike unsupported labels
which need only verified absence. That asymmetry is why the unsupported side grew first, and
it is a fair warning that the cheap half of a golden set is the half that answers the less
interesting question.

### Product judgement, revised

v5 said "ship at zero fabrication and accept the false abstentions." At a realistic
unsupported rate that costs 53% of answerable standards, which is likely too conservative to
be worth deploying.

The curve offers a middle: dense at threshold 0.4579 gives **1/28 fabrication (3.6%)** with
useful rate 0.600 — recovering a third of the lost value for a single fabricated answer
across twenty-eight genuine gaps.

Whether that trade is acceptable is not a modelling question, it is a framing question. If the
output is presented as *candidate evidence, verify before filing* — which is already the
declared scope, since this tool finds and does not rule — then a 3.6% fabrication rate on a
first-pass filter is defensible. If anyone treats the output as an answer, it is not. The
correct next work is therefore interface design, not retrieval tuning.
