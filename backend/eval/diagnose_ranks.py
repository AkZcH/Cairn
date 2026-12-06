"""Per-question ranks for hybrid at k=20: counts and indexes only, no text."""
import argparse
import asyncio
import json
from pathlib import Path

from eval.run_eval import _label_hits, _norm_path, get_pool, hybrid_search


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--email", required=True)
    ap.add_argument("--dataset", default="dataset_vault.json")
    ap.add_argument("--k", type=int, default=20)
    args = ap.parse_args()

    pool = await get_pool()
    row = await pool.fetchrow("SELECT id FROM users WHERE email = $1", args.email)
    data = json.loads((Path(__file__).parent / args.dataset).read_text(encoding="utf-8"))

    print("idx stratum  type        sect_rank note_rank note_chunks_in_top_k")
    for i, item in enumerate(data):
        results = await hybrid_search(row["id"], item["question"], args.k)
        wants = [_norm_path(lab["path"]) for lab in item["relevant"]]
        sect, note, note_n = None, None, 0
        for rank, r in enumerate(results, 1):
            p = _norm_path(r.get("source_path", ""))
            if any(p == w or p.endswith("/" + w) for w in wants):
                note_n += 1
                note = note or rank
            if sect is None and _label_hits(r, item):
                sect = rank
        print(f"{i:<3} {item['stratum']:<8} {item['query_type']:<11} "
              f"{sect or '-':<9} {note or '-':<9} {note_n}")


asyncio.run(main())