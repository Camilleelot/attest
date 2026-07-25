"""Command line entry points.

    attest eval    --retriever bm25      run the harness, write a report
    attest search  "query text"          one-off retrieval, for eyeballing
    attest corpus                        what got loaded and how it chunked
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .chunk import chunk_all
from .corpus import load_documents, load_standards
from .evaluate import evaluate, load_golden, write_report
from .retrieve import BM25Retriever

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_STANDARDS = ROOT / "data" / "standards" / "standards.jsonl"
DEFAULT_POLICIES = ROOT / "data" / "policies"
DEFAULT_GOLDEN = ROOT / "evaluation" / "golden.jsonl"
DEFAULT_REPORTS = ROOT / "evaluation" / "reports"
DEFAULT_CACHE = ROOT / ".cache" / "embeddings.npz"


def build_retriever(name: str, chunks, **kwargs):
    if name == "bm25":
        return BM25Retriever(chunks)
    if name == "dense":
        _load_env()
        from .dense import DenseRetriever

        return DenseRetriever(chunks, cache_path=DEFAULT_CACHE)
    # "rerank" reranks dense candidates; "rerank-bm25" reranks keyword candidates.
    # Keeping both is what makes the first-stage contribution measurable.
    if name in {"rerank", "rerank-bm25"}:
        _load_env()
        from .rerank import RerankRetriever

        first = build_retriever(
            "bm25" if name == "rerank-bm25" else "dense", chunks, **kwargs
        )
        return RerankRetriever(
            first, candidate_depth=kwargs.get("candidate_depth", 20)
        )
    raise SystemExit(f"unknown retriever {name!r}")


def _load_env() -> None:
    """Read .env if python-dotenv is installed; a real environment variable wins."""
    try:
        from dotenv import load_dotenv
    except ImportError:
        return
    load_dotenv(ROOT / ".env")


def _load_everything(args):
    standards = load_standards(Path(args.standards))
    documents = load_documents(Path(args.policies))
    chunks = chunk_all(
        documents,
        target_chars=args.target_chars,
        overlap_chars=args.overlap_chars,
    )
    return standards, documents, chunks


def cmd_eval(args) -> int:
    standards, documents, chunks = _load_everything(args)
    golden = load_golden(Path(args.golden))
    retriever = build_retriever(
        args.retriever, chunks, candidate_depth=args.candidate_depth
    )

    report = evaluate(
        retriever,
        {s.id: s.query_text(expand=args.expand_query) for s in standards},
        golden,
        params={
            "target_chars": args.target_chars,
            "overlap_chars": args.overlap_chars,
            "n_documents": len(documents),
            "n_chunks": len(chunks),
            "candidate_depth": args.candidate_depth,
            "expand_query": args.expand_query,
        },
    )

    print(report.summary())
    if not args.no_write:
        path = write_report(report, Path(args.reports))
        print(f"\nreport written to {path.relative_to(ROOT)}")
    return 0


def cmd_search(args) -> int:
    _, _, chunks = _load_everything(args)
    retriever = build_retriever(
        args.retriever, chunks, candidate_depth=args.candidate_depth
    )

    hits = retriever.search(args.query, k=args.k)
    if not hits:
        print("nothing retrieved — every term was a stopword or absent from the corpus")
        return 0

    for hit in hits:
        snippet = " ".join(hit.chunk.text.split())[:220]
        print(f"\n[{hit.rank}] {hit.score:6.3f}  {hit.chunk.citation()}")
        print(f"      {snippet}...")
    return 0


def cmd_abstain(args) -> int:
    """M3: sweep abstention thresholds and report the tradeoff, not one number."""
    from .abstain import best_operating_point, observe, sweep

    standards, _, chunks = _load_everything(args)
    golden = load_golden(Path(args.golden))
    retriever = build_retriever(
        args.retriever, chunks, candidate_depth=args.candidate_depth
    )

    observations = observe(
        retriever,
        {s.id: s.query_text(expand=args.expand_query) for s in standards},
        golden,
        k=args.k,
    )
    outcomes = sweep(observations)

    scores = sorted(o.top_score for o in observations)
    print(f"retriever   {retriever.name}")
    print(f"standards   {sum(1 for o in observations if not o.unsupported)} supported, "
          f"{sum(1 for o in observations if o.unsupported)} unsupported")
    print(f"top-1 score range  {scores[0]:.4f} – {scores[-1]:.4f}")
    print()
    print("  thresh    fabricate   false-abst   useful   abst-prec")
    seen: set[tuple] = set()
    for outcome in outcomes:
        key = (outcome.fabrications, outcome.false_abstentions, outcome.correct_answers)
        if key in seen:
            continue  # only print thresholds that change the outcome
        seen.add(key)
        print(
            f"  {outcome.threshold:7.4f}   "
            f"{outcome.fabrications}/{outcome.n_unsupported} ={outcome.fabrication_rate:5.2f}   "
            f"{outcome.false_abstentions}/{outcome.n_supported} ={outcome.false_abstention_rate:5.2f}   "
            f"{outcome.useful_answer_rate:6.3f}   {outcome.abstention_precision:6.3f}"
        )

    best = best_operating_point(outcomes, max_fabrication_rate=args.max_fabrication)
    print()
    if best is None:
        print(
            f"NO operating point achieves fabrication rate <= {args.max_fabrication:.2f}.\n"
            "Every threshold that answers anything also answers something unsupported —\n"
            "this score is not a usable abstention signal on this corpus."
        )
        return 0

    print(f"operating point at threshold {best.threshold:.4f}:")
    print(f"  fabricated        {best.fabrications}/{best.n_unsupported}")
    print(f"  answered right    {best.correct_answers}/{best.n_supported}")
    print(f"  answered wrong    {best.wrong_answers}/{best.n_supported}")
    print(f"  falsely abstained {best.false_abstentions}/{best.n_supported}"
          + (f"  {best.falsely_abstained_ids}" if best.falsely_abstained_ids else ""))
    return 0


def cmd_corpus(args) -> int:
    standards, documents, chunks = _load_everything(args)
    lengths = [len(c.text) for c in chunks]
    print(f"standards   {len(standards)}")
    print(f"documents   {len(documents)}")
    print(f"chunks      {len(chunks)}")
    print(
        f"chunk chars min {min(lengths)} / mean {sum(lengths) // len(lengths)} / max {max(lengths)}"
    )
    print()
    for document in documents:
        count = sum(1 for c in chunks if c.doc_id == document.id)
        print(f"  {document.id:<34} {count:>3} chunks  {document.title}")
    return 0


def main(argv: list[str] | None = None) -> int:
    # Shared options live on a parent parser rather than the top-level one, so
    # they can be written after the subcommand — `attest eval --retriever bm25`
    # rather than the surprising `attest --retriever bm25 eval`.
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--standards", default=str(DEFAULT_STANDARDS))
    common.add_argument("--policies", default=str(DEFAULT_POLICIES))
    common.add_argument("--target-chars", type=int, default=900)
    common.add_argument("--overlap-chars", type=int, default=150)
    common.add_argument("--retriever", default="bm25")
    common.add_argument("--candidate-depth", type=int, default=20,
                        help="first-stage candidates passed to the reranker")
    common.add_argument("--expand-query", action="store_true",
                        help="fold the standard's evidence spec into the query")

    parser = argparse.ArgumentParser(prog="attest", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    p_eval = sub.add_parser("eval", parents=[common], help="run the eval harness")
    p_eval.add_argument("--golden", default=str(DEFAULT_GOLDEN))
    p_eval.add_argument("--reports", default=str(DEFAULT_REPORTS))
    p_eval.add_argument("--no-write", action="store_true")
    p_eval.set_defaults(func=cmd_eval)

    p_search = sub.add_parser("search", parents=[common], help="one-off retrieval")
    p_search.add_argument("query")
    p_search.add_argument("-k", type=int, default=5)
    p_search.set_defaults(func=cmd_search)

    p_abstain = sub.add_parser(
        "abstain", parents=[common], help="M3: sweep abstention thresholds"
    )
    p_abstain.add_argument("--golden", default=str(DEFAULT_GOLDEN))
    p_abstain.add_argument("-k", type=int, default=5)
    p_abstain.add_argument(
        "--max-fabrication", type=float, default=0.0,
        help="ceiling on the share of unsupported standards that may be answered",
    )
    p_abstain.set_defaults(func=cmd_abstain)

    p_corpus = sub.add_parser("corpus", parents=[common], help="describe what loaded")
    p_corpus.set_defaults(func=cmd_corpus)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
