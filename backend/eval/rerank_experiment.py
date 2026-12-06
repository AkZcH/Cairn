"""Experiment: rerank hybrid top-20 with a cross-encoder. Aggregates only, no text."""
import argparse
import asyncio
import json
import time
from pathlib import Path

from fastembed.rerank.cross_encoder import TextCrossEncoder

from eval.run_eval import (
    get_pool, hybrid_search, recall_at_k, recall_at_1, reciprocal_rank,
)


def summarize(name, per_q):
    n = len(per_q)
    print(f"{name:<22} n={n}  R@1 {sum(q[0] for q in per_q)/n:.2f}  "
          f"R@5 {sum(q[1] for q in per_q)/n:.2f}  "
          f"R@20 {sum(q[2] for q in per_q)/n:.2f}  "
          f"MRR {sum(q[3] for q in per_q)/n:.2f}")


def score(results, item):
    return (recall_at_1(results, item), recall_at_k(results[:5], item),
            recall_at_k(results, item), reciprocal_rank(results, item))


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--email", required=True)
    ap.add_argument("--dataset", default="dataset_vault.json")
    ap.add_argument("--model", default="Xenova/ms-marco-MiniLM-L-6-v2")
    ap.add_argument("--threads", type=int, default=1)
    args = ap.parse_args()

    pool = await get_pool()
    row = await pool.fetchrow("SELECT id FROM users WHERE email = $1", args.email)
    data = json.loads((Path(__file__).parent / args.dataset).read_text(encoding="utf-8"))

    reranker = TextCrossEncoder(model_name=args.model, threads=args.threads)
    list(reranker.rerank("warmup", ["warmup"]))

    base, rer, rerank_ms = [], [], []
    for item in data:
        results = await hybrid_search(row["id"], item["question"], 20)
        base.append(score(results, item))

        start = time.perf_counter()
        scores = list(reranker.rerank(item["question"], [r["content"] for r in results]))
        rerank_ms.append((time.perf_counter() - start) * 1000)

        order = sorted(range(len(results)), key=lambda i: scores[i], reverse=True)
        rer.append(score([results[i] for i in order], item))

    print(f"model: {args.model}")
    summarize("hybrid (baseline)", base)
    summarize("hybrid + rerank", rer)
    rerank_ms.sort()
    print(f"rerank latency per query (20 chunks, threads=1): "
          f"median {rerank_ms[len(rerank_ms)//2]:.0f} ms, max {rerank_ms[-1]:.0f} ms")


asyncio.run(main())