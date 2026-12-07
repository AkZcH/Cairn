# Cairn

![License: MIT](https://img.shields.io/badge/license-MIT-35D48A.svg)
![Rust](https://img.shields.io/badge/rust-edition%202024-orange.svg)
![Python](https://img.shields.io/badge/python-3.11%2B-blue.svg)

**A local-first, ever-evolving personal knowledge base. Ingest your notes, retrieve with hybrid search, get answers grounded in citations, not guesses.**

![Cairn](docs/landing.png)

## Table of Contents

- [What it is](#what-it-is)
- [Key Features](#key-features)
- [Retrieval Quality](#retrieval-quality)
- [Architecture](#architecture)
- [Tech Stack](#tech-stack)
- [Quickstart](#quickstart)
- [API Reference](#api-reference)
- [Project Structure](#project-structure)
- [Development](#development)
- [Known Limitations & Roadmap](#known-limitations--roadmap)
- [License](#license)

## What it is

Cairn ingests Markdown and plaintext notes, chunks them by structure rather than arbitrary character windows, embeds them locally with no GPU required, and answers questions using hybrid retrieval, full-text search fused with vector similarity, so it catches both exact terms and related concepts your notes never used the same words for.

Every answer is grounded in retrieved passages with inline citations. If the notes don't cover something, Cairn says so instead of guessing.

## Key Features

**Retrieval**

- Structure-aware chunking: splits on headings, not fixed windows, so retrieved context stays coherent
- Hybrid search: PostgreSQL full-text + pgvector cosine similarity, fused using Reciprocal Rank Fusion
- Local embeddings: `BAAI/bge-small-en-v1.5`, run via `candle` in Rust, CPU-only, no cloud ML calls

**Ingestion**

- Two paths: a Rust CLI for whole-folder, locally embedded ingestion, and a web upload path with server-side embedding via `fastembed`, using the same model and vector space
- Edits update, not duplicate: re-ingesting a changed file replaces its old chunks rather than forking your knowledge base
- Path-based document identity with content-hash change detection

**Product**

- Multi-tenant: real accounts, JWT auth for the web app, API keys for the CLI, with data isolation verified using two separate real accounts
- Citation-grounded, multi-turn chat: conversations persist in PostgreSQL indefinitely, with a bounded context window sent per LLM call
- Citations show only the passages the answer actually references, so a "not covered" answer carries none. Upstream LLM rate limits are retried, then returned as a clean `429`
- Next.js landing page and authenticated dashboard

## Retrieval Quality

Retrieval is measured, not assumed. A [labeled evaluation harness](backend/eval/) scores four strategies (full-text AND, full-text websearch, vector-only, hybrid) on recall@k and MRR, broken down by note size and query type.

Headline result, on a private 43-question set over a 108-note personal vault (3,071 chunks, CPU only, so not reproducible by others):

| Mode        | Recall@5 | MRR@5 | Recall@20 | MRR@20 |
| ----------- | -------- | ----- | --------- | ------ |
| Full-text   | 0.19     | 0.19  | 0.21      | 0.19   |
| Vector-only | 0.33     | 0.26  | 0.44      | 0.27   |
| **Hybrid**  | **0.40** | 0.33  | **0.53**  | 0.35   |

Labels are strict: a result counts only if both the note and the exact section heading match. Hybrid finds the right note about 93% of the time at k=20 but the exact section 53% of the time, so the main weakness is ranking inside a note. A cross-encoder reranker improved this modestly but cost seconds per query on CPU. Details, limits and the reranking experiment are in [`docs/evidence/retrieval-eval-private-vault.md`](docs/evidence/retrieval-eval-private-vault.md).

Full-text scores low because PostgreSQL's `plainto_tsquery` and `websearch_to_tsquery` AND every query term together, and natural-language questions rarely share every word with the passage that answers them. Hybrid beat both single signals on keyword questions.

Building the harness surfaced and fixed two genuine bugs: a Markdown parser silently collapsing bullet lists into diluted chunks, and a missing `ORDER BY` tiebreaker causing non-deterministic results near the retrieval limit.

The only reproducible check is the CI dataset (README and PRD only), where hybrid scores recall@5 1.00. Its ground truth is document-level, so treat it as a regression gate, not a quality claim.

Full methodology, dataset, and findings are documented in [`backend/eval/README.md`](backend/eval/README.md).

## Architecture

```text
┌─────────────┐     ┌──────────────┐     ┌─────────────────┐     ┌──────────────┐
│   ingest/   │────▶│   backend/   │◀───▶│       db/       │     │  frontend/   │
│ Rust binary │     │   FastAPI    │     │ PostgreSQL +    │     │   Next.js    │
│ parse+chunk │     │ auth, search,│     │    pgvector     │     │ landing page │
│ +embed,     │     │ chat (Groq)  │     │                 │     │ + dashboard  │
│ HTTP upload │     │              │     │                 │     │              │
└─────────────┘     └──────────────┘     └─────────────────┘     └──────────────┘
                           │
                           ▼
                    ┌──────────────┐
                    │    infra/    │
                    │ Prometheus + │
                    │   Grafana    │
                    └──────────────┘
```

- **`ingest/`**: Rust CLI. Parses Markdown/plaintext, chunks by section, embeds locally via `candle`, and uploads to the backend over an authenticated API, not a direct database connection.
- **`backend/`**: FastAPI service. Auth, hybrid retrieval, citation-grounded chat, conversation history, and document upload/intake.
- **`db/`**: SQL migrations for the full schema, plus a small dependency-free migration runner.
- **`frontend/`**: Next.js landing page and authenticated dashboard.
- **`backend/eval/`**: Reproducible retrieval evaluation harness.
- **`infra/`**: Docker Compose wiring PostgreSQL, the backend, Prometheus and Grafana.

## Tech Stack

| Layer                       | Choice                                                   |
| --------------------------- | -------------------------------------------------------- |
| Ingestion & embedding       | Rust, `candle`, `pulldown-cmark`, `reqwest`              |
| Storage                     | PostgreSQL 16 + pgvector (HNSW index, cosine similarity) |
| API & auth                  | Python, FastAPI, `asyncpg`, JWT + API keys               |
| LLM                         | Groq (`openai/gpt-oss-20b`)                              |
| Query/web-upload embeddings | `fastembed` (ONNX, same model as the Rust path)          |
| Frontend                    | Next.js, Tailwind, TypeScript                            |
| Observability               | Prometheus, Grafana                                      |

## Quickstart

```bash
cp infra/.env.example infra/.env
# Fill in GROQ_API_KEY (console.groq.com) and a real JWT_SECRET (openssl rand -hex 32)

cd infra
docker compose up --build -d
docker compose exec backend python db/run_migrations.py
```

Sign up for an account:

```bash
curl -X POST http://localhost:8000/auth/signup \
  -H "Content-Type: application/json" \
  -d '{"email": "you@example.com", "password": "a-real-password"}'
```

Save the returned `api_key` into `ingest/.env` as described in `ingest/.env.example`.

Download `BAAI/bge-small-en-v1.5` (`config.json`, `tokenizer.json`, `model.safetensors`) from Hugging Face into the per-user data directory the CLI checks:

```text
%APPDATA%\cairn\models\bge-small-en-v1.5
```

on Windows.

If the files are missing, the CLI prints the exact path it expects.

Then ingest a folder:

```bash
cd ingest
cargo run -- /path/to/your/notes
```

Run the frontend:

```bash
cd frontend
npm install
npm run dev
```

## API Reference

All routes except `/auth/*` and `/health` require:

```text
Authorization: Bearer <token>
```

JWTs are used for browser/dashboard access, while API keys are used by the CLI.

| Method | Path                           | Purpose                                                        |
| ------ | ------------------------------ | -------------------------------------------------------------- |
| `POST` | `/auth/signup`                 | Create an account, returns a JWT and a one-time API key        |
| `POST` | `/auth/login`                  | Returns a JWT                                                  |
| `GET`  | `/search?q=...`                | Hybrid retrieval, returns ranked chunks                        |
| `POST` | `/chat`                        | Citation-grounded answer, creates or continues a conversation  |
| `GET`  | `/conversations`               | List a user's conversations                                    |
| `GET`  | `/conversations/{id}/messages` | Full message history for one conversation                      |
| `POST` | `/upload/text`                 | Paste-and-ingest raw text with server-side embedding           |
| `POST` | `/upload/file`                 | Drag-and-drop `.md`/`.txt` upload with server-side embedding   |
| `POST` | `/documents/upload`            | CLI intake for pre-chunked, pre-embedded content, API key only |

Example:

```bash
curl -X POST http://localhost:8000/chat \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"question": "What does my PRD say about the vector store?"}'
```

## Project Structure

```text
Cairn/
├── ingest/           # Rust CLI: parse, chunk, embed, upload
├── backend/          # FastAPI: auth, retrieval, chat, upload
├── db/               # SQL migrations + migration runner
├── frontend/         # Next.js landing page + dashboard
└── infra/            # Docker Compose: PostgreSQL, backend, Prometheus, Grafana
```

The retrieval evaluation harness lives under `backend/eval/`.

## Development

Run the retrieval evaluation harness:

```bash
docker compose exec backend python -m eval.run_eval --email you@example.com --runs 5
```

Rust tests cover the markdown parser, chunker, file discovery, the pipeline and the HTTP client (about 80 tests, run in CI). Tests that need the embedding model files are marked `#[ignore]`; run them locally with `cargo test -- --ignored`.

CI runs the evaluation against the checked-in corpus containing the README and PRD:

```bash
python -m eval.seed_ci
python -m eval.run_eval --email ci-eval@cairn.local --dataset dataset_ci.json --runs 3 --min-recall 0.9
```

Add a schema change as a new numbered file in `db/migrations/`, then run:

```bash
python db/run_migrations.py
```

inside the backend container. Migrations are tracked and idempotent.

## Known Limitations & Roadmap

- CI runs the retrieval eval on every push, but only against the README and PRD (`dataset_ci.json`). The full dataset depends on personal notes and can't be reproduced from a clean checkout
- Model-dependent Rust tests don't run in CI because the embedding model files aren't available there
- Document identity is the canonical absolute path, so moving a notes folder re-ingests it as new documents and leaves the old ones behind
- Web-upload chunking (Python) is simpler than the Rust CLI's structure-aware chunker, paragraph-based and not yet feature-parity
- No password reset, email verification, or per-user rate limiting on LLM calls
- No hosted deployment, local Docker Compose only
- Single-region, single-instance PostgreSQL, no read replicas, no backup automation

## License

[MIT](LICENSE)
