"""
Retrieval evaluation harness.

Usage:
    python -m eval.run_eval --email you@example.com [--k 5]

Requires the account to have real ingested content matching eval/dataset.json.
Run inside the backend container, where app.db / app.embedder are importable:
    docker compose exec backend python -m eval.run_eval --email you@example.com
"""

import argparse
import asyncio
import json
from datetime import datetime, timezone
from pathlib import Path

from app.db import get_pool
from app.retrieval import hybrid_search

from eval.retrieval_modes import search_fulltext_only, search_vector_only

from eval.retrieval_modes import search_fulltext_only, search_fulltext_websearch, search_vector_only

from statistics import mean, stdev

DATASET_PATH = Path(__file__).parent / "dataset.json"
RESULTS_DIR = Path(__file__).parent / "results"


def _norm_path(p: str) -> str:
    p = (p or "").removeprefix("\\\\?\\").replace("\\", "/")
    return p.casefold()


def _norm_heading(h: str) -> str:
    return h.lstrip("#").strip()


def _first_line(content: str) -> str:
    return _norm_heading((content or "").split("\n", 1)[0])


def _label_hits(r: dict, item: dict) -> set[int]:
    """Indices of the item's labels that this result satisfies."""
    if "relevant" in item:
        hits = set()
        path = _norm_path(r.get("source_path", ""))
        heading = _first_line(r.get("content", ""))
        for i, lab in enumerate(item["relevant"]):
            want = _norm_path(lab["path"])
            if (path == want or path.endswith("/" + want)) and heading == _norm_heading(lab["heading"]):
                hits.add(i)
        return hits
    return {i for i, t in enumerate(item["relevant_titles"]) if r["title"] == t}


def _n_labels(item: dict) -> int:
    return len(item["relevant"]) if "relevant" in item else len(item["relevant_titles"])


def recall_at_k(results: list[dict], item: dict) -> float:
    return 1.0 if any(_label_hits(r, item) for r in results) else 0.0


def recall_at_1(results: list[dict], item: dict) -> float:
    return 1.0 if results and _label_hits(results[0], item) else 0.0


def all_found(results: list[dict], item: dict) -> float:
    covered = set().union(*(_label_hits(r, item) for r in results)) if results else set()
    return 1.0 if len(covered) == _n_labels(item) else 0.0


def reciprocal_rank(results: list[dict], item: dict) -> float:
    for i, r in enumerate(results):
        if _label_hits(r, item):
            return 1.0 / (i + 1)
    return 0.0

def note_recall(results, item):
    wants = [_norm_path(lab["path"]) for lab in item.get("relevant", [])]
    for r in results:
        p = _norm_path(r.get("source_path", ""))
        if any(p == w or p.endswith("/" + w) for w in wants):
            return 1.0
    return 0.0

async def run_mode(name, search_fn, user_id, dataset, k):
    per_question = []
    for item in dataset:
        results = await search_fn(user_id, item["question"], k)
        per_question.append({
            "question": item["question"],
            "stratum": item.get("stratum"),
            "query_type": item.get("query_type"),
            "retrieved_titles": [r["title"] for r in results],
            "retrieved_headings": [_first_line(r.get("content", "")) for r in results],
            "recall": recall_at_k(results, item),
            "recall_at_1": recall_at_1(results, item),
            "all_found": all_found(results, item),
            "reciprocal_rank": reciprocal_rank(results, item),
            "note_recall": note_recall(results, item),
        })

    mean_recall = sum(q["recall"] for q in per_question) / len(per_question)
    mean_mrr = sum(q["reciprocal_rank"] for q in per_question) / len(per_question)
    return {"mode": name, "recall_at_k": mean_recall, "mrr": mean_mrr, "questions": per_question}

def breakdown(questions, key):
    groups = {}
    for q in questions:
        groups.setdefault(q.get(key) or "unlabeled", []).append(q)
    out = {}
    for g, qs in sorted(groups.items()):
        n = len(qs)
        out[g] = {
            "n": n,
            "recall_at_1": sum(float(q["recall_at_1"]) for q in qs) / n,
            "recall_at_k": sum(float(q["recall"]) for q in qs) / n,
            "mrr": sum(q["reciprocal_rank"] for q in qs) / n,
            "all_found": sum(float(q["all_found"]) for q in qs) / n,
            "note_recall": sum(float(q["note_recall"]) for q in qs) / n,
        }
    return out


def print_breakdown(title, rows):
    print(f"  by {title}")
    for g, m in rows.items():
        print(f"    {g:<11} n={m['n']:<3} R@1 {m['recall_at_1']:.2f}  R@k {m['recall_at_k']:.2f}  "
            f"MRR {m['mrr']:.2f}  all_found {m['all_found']:.2f}  note {m['note_recall']:.2f}")

async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--email", required=True)
    parser.add_argument("--k", type=int, default=5)
    parser.add_argument("--runs", type=int, default=1, help="Repeat each mode N times, report mean ± std")
    parser.add_argument("--dataset", default="dataset.json")
    parser.add_argument("--min-recall", type=float, default=None, help="Exit non-zero if hybrid recall falls below this")
    args = parser.parse_args()

    pool = await get_pool()
    row = await pool.fetchrow("SELECT id FROM users WHERE email = $1", args.email)
    if row is None:
        raise SystemExit(f"No user found with email {args.email}")
    user_id = row["id"]

    dataset = json.loads((Path(__file__).parent / args.dataset).read_text(encoding="utf-8"))

    async def hybrid_wrapper(user_id, question, k):
        return await hybrid_search(user_id, question, k)

    modes = [
        ("full-text (AND)", search_fulltext_only),
        ("full-text (websearch)", search_fulltext_websearch),
        ("vector-only", search_vector_only),
        ("hybrid", hybrid_wrapper),
    ]

    print(f"\n{'Mode':<24} {'Recall@' + str(args.k):<16} {'MRR':<16}")
    print("-" * 56)

    all_results = []
    for name, fn in modes:
        recalls, mrrs = [], []
        last_result = None
        for _ in range(args.runs):
            last_result = await run_mode(name, fn, user_id, dataset, args.k)
            recalls.append(last_result["recall_at_k"])
            mrrs.append(last_result["mrr"])

        mean_recall, mean_mrr = mean(recalls), mean(mrrs)
        std_recall = stdev(recalls) if len(recalls) > 1 else 0.0
        std_mrr = stdev(mrrs) if len(mrrs) > 1 else 0.0

        recall_str = f"{mean_recall:.2f} ± {std_recall:.2f}" if args.runs > 1 else f"{mean_recall:.2f}"
        mrr_str = f"{mean_mrr:.2f} ± {std_mrr:.2f}" if args.runs > 1 else f"{mean_mrr:.2f}"
        print(f"{name:<24} {recall_str:<16} {mrr_str:<16}")
        by_stratum = breakdown(last_result["questions"], "stratum")
        by_type = breakdown(last_result["questions"], "query_type")
        if set(by_stratum) != {"unlabeled"}:
            print_breakdown("stratum", by_stratum)
            print_breakdown("query_type", by_type)
        all_results.append({
            "mode": name, "runs": args.runs,
            "recall_mean": mean_recall, "recall_std": std_recall,
            "mrr_mean": mean_mrr, "mrr_std": std_mrr,
            "last_run_detail": last_result,
            "by_stratum": by_stratum,
            "by_query_type": by_type,
        })

    RESULTS_DIR.mkdir(exist_ok=True)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    out_path = RESULTS_DIR / f"eval-{timestamp}.json"
    out_path.write_text(json.dumps(all_results, indent=2), encoding="utf-8")
    if args.min_recall is not None:
        hybrid = next(r for r in all_results if r["mode"] == "hybrid")
        if hybrid["recall_mean"] < args.min_recall:
            print(f"\nFAIL: hybrid recall {hybrid['recall_mean']:.2f} below threshold {args.min_recall}")
            raise SystemExit(1)
    print(f"\nFull results written to {out_path}")


if __name__ == "__main__":
    asyncio.run(main())