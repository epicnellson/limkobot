# RAG pipeline

LimkoBot answers WhatsApp questions from the university knowledge base, then
falls back to keyword rules, the general LLM, and finally a static reply. It is
built in two independent tracks so the free/zero-budget path works on its own.

## Tracks

- **Track A — keyword retrieval (default, no paid services).** Postgres
  full-text search (`ts_rank_cd` over a generated `content_tsv`) plus `pg_trgm`
  fuzzy similarity, which tolerates short and Krio-spelled questions. A small
  static synonym map bridges terms such as *fees/tuition/cost*.
- **Track B — optional embeddings.** Off by default. When
  `RAG_EMBEDDINGS_ENABLED=true` and provider settings are present, chunks also
  get a `embedding_vec` (pgvector) and retrieval blends cosine similarity with
  keyword scores. Any Track B failure silently falls back to Track A.

## Request flow

```
webhook → reply_engine.select_reply
  1. menu / dot-number (1, 1., 1))
  2. Krio hint → Groq LLM
  3. keyword rules (fees, exam, registration, ...)
  4. RAG (rag_service.try_answer)          ← only if score ≥ RAG_MIN_SCORE
  5. general Groq LLM
  6. static fallback text
```

`rag_service.try_answer` returns `None` (never raises) on disabled RAG, no
hits, low confidence, timeout, or LLM failure. `rag_service.answer` keeps the
old `(query, conversation_id) -> str` contract and returns the static fallback.

If retrieval hits but the LLM is unavailable, RAG still returns a short
extractive snippet so the user is not left without an answer.

## Schema migration

`backend/migrations/001_rag.sql` is additive and idempotent:

- `CREATE EXTENSION IF NOT EXISTS pg_trgm`
- `chunks.content_tsv` generated `tsvector` column + GIN index
- trigram GIN index on `chunks.content`
- if pgvector is available: `chunks.embedding_vec vector(384)` + HNSW cosine index

At startup `app.bootstrap.ensure_rag_schema()` applies it on Postgres and logs
(rather than raises) on failure, so a missing extension or privilege degrades to
"retrieval unavailable" instead of breaking the webhook. You can also run the
SQL manually in the Supabase SQL editor.

## Configuration

| Variable | Default | Purpose |
| --- | --- | --- |
| `RAG_ENABLED` | `true` | Master switch for step 4 |
| `RAG_TOP_K` | `4` | Chunks retrieved |
| `RAG_MIN_SCORE` | `0.15` | Minimum confidence to answer from RAG |
| `RAG_TIMEOUT_SECONDS` | `8` | Whole-pipeline cap (retrieval + LLM) |
| `RAG_CACHE_TTL_SECONDS` | `120` | Retrieval cache TTL (0 disables) |
| `RAG_CACHE_MAX_ENTRIES` | `128` | Cache size bound |
| `RAG_EMBEDDINGS_ENABLED` | `false` | Enable Track B |
| `EMBEDDINGS_API_KEY` / `EMBEDDINGS_BASE_URL` / `EMBEDDINGS_MODEL` | empty | OpenAI-compatible provider |
| `EMBEDDINGS_DIMENSIONS` | `384` | Vector width (matches `vector(384)`) |

Never commit real keys; set them as Render environment variables.

## Admin endpoints

- `POST /admin/knowledge-base` — upload PDF/TXT/MD/HTML (10 MB limit).
- `POST /documents/pdf` — PDF-only upload that extracts text, stores the
  document, and chunks it immediately.
- `POST /documents/{id}/rechunk` — rebuild a document's chunks (and embeddings
  when Track B is on).
- `GET /documents/search?q=...` — admin preview of ranked chunks.

## Tests

```
$env:PYTHONPATH="backend/venv/Lib/site-packages"; python -m pytest backend/tests -q
```

Offline tests use `DATABASE_URL` unset, so retrieval returns `[]` and the reply
engine exercises its fallback path without network access.
