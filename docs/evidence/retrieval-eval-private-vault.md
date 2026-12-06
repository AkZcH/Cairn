# Retrieval eval on a private vault (not reproducible)

Measured 2026-12-06. The corpus is a private Obsidian vault (108 notes, 3,071 chunks). It is not published, so these numbers cannot be reproduced by others. Only aggregate metrics appear here, never note text, paths or headings. A public, reproducible corpus eval is still to do.

## Setup

- Hardware: Windows laptop, Docker Desktop with 12 CPUs and 3.825 GiB container memory, CPU only, no GPU.
- Stack: Postgres 16 with pgvector, embeddings from BAAI/bge-small-en-v1.5 (ingest via candle, queries via fastembed ONNX), hybrid retrieval fusing full-text and vector results with RRF (k=60, 50 candidates per branch).
- Dataset: 43 questions generated with Copilot from the vault, then validated against the database. Questions whose evidence was not in the labeled section were dropped, not relabeled.
- Mix: keyword 20, paraphrase 21, multi_hop 2. Strata by note chunk count: large 30, medium 10, small 3.
- Labels: one note path plus one section heading per question. A result counts only if both match. This is strict: the vault repeats content in Q&A sections and summaries, so a neighboring section can answer a question and still score as a miss. Section recall is therefore a conservative figure.

## Results at k=5 and k=20 (all 43 questions)

| Mode | Recall@5 | MRR@5 | Recall@20 | MRR@20 |
|---|---|---|---|---|
| full-text | 0.19 | 0.19 | 0.21 | 0.19 |
| vector-only | 0.33 | 0.26 | 0.44 | 0.27 |
| hybrid | 0.40 | 0.33 | 0.53 | 0.35 |

Hybrid recall@1 is 0.28 (12 of 43 questions).

## What the numbers support

- Hybrid beats either branch alone. On keyword questions at k=20 (n=20), hybrid is 0.70, vector-only 0.50, full-text 0.45.
- On paraphrase questions at k=20 (n=21), hybrid and vector-only tie at 0.38, and full-text scores 0.00.
- Retrieval finds the right note, but often not the right section. Hybrid note-level recall at k=20 is about 0.93 (40 of 43) against section-level 0.53. The gap is inside notes.
- 3 of 43 questions never surface the right note in the top 20.

## Reranking experiment (hybrid top 20, same 43 questions)

| Setup | R@1 | R@5 | R@20 | MRR | Median latency per query |
|---|---|---|---|---|---|
| hybrid baseline | 0.28 | 0.40 | 0.53 | 0.35 | n/a |
| + MiniLM-L-6 cross-encoder | 0.28 | 0.47 | 0.53 | 0.36 | 3.4 s |
| + bge-reranker-base | 0.35 | 0.51 | 0.53 | 0.41 | 40 s |

Latency is for 20 chunks per query, one ONNX thread, CPU only (max 11 s and 181 s). The larger reranker moves 3 more questions to rank 1 and 5 more into the top 5. On 43 questions that is suggestive, not proof, and the CPU cost makes it unusable for interactive search.

## Limits

- n is small. Do not read small-note (n=3) or multi_hop (n=2) rows, and do not compare medium against large.
- Five of the 30 large questions come from a single note.
- Strict single-heading labels understate true retrieval quality by an amount not yet measured.
- Both full-text modes returned identical scores. The cause has not been checked.
