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
webhook → chat_store (personal) → reply_engine.select_reply
  personal: name / programme / exam schedule / timetable / class list
  1. menu / dot-number (1, 1., 1))
  2. Krio hint → Groq LLM
  3. keyword rules (fees, exam, registration, ...)
  4. RAG (rag_service.try_answer)          ← only if score ≥ RAG_MIN_SCORE
  5. optional JSON intent router (LLM_ROUTER_ENABLED, off by default)
  6. general Groq LLM
  7. static fallback text
```

`rag_service.try_answer` returns `None` (never raises) on disabled RAG, no
hits, low confidence, timeout, or LLM failure. `rag_service.answer` keeps the
old `(query, conversation_id) -> str` contract and returns the static fallback.

If retrieval hits but the LLM is unavailable, RAG still returns a short
extractive snippet so the user is not left without an answer.

## Retrieval quality safeguards

Applied in `retrieval.search` before the prompt is built:

- **Two chunks per document.** One long fee schedule can no longer crowd out
  every other source.
- **Adjacent chunks are rejoined** (up to 1600 chars) using
  `chunks.metadata->>'chunk_index'`, so exam/fee tables split mid-row arrive
  readable.
- **Exact programme codes win ties.** A typed `BICT`/`DIT` gets +0.12 when the
  chunk actually contains that code.
- **Near-identical chunks are dropped** (same normalised text or ≥0.93
  similarity), which removes re-ingested duplicate fee documents.

`rag_service` also refuses to answer from unrelated text when the question's
own words are missing: off-vocabulary words need one match, while
university-vocabulary-only questions ("deadline for registration") require
every specific word to appear in the retrieved chunks.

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
| `RAG_TIMEOUT_SECONDS` | `12` | Whole-pipeline cap (retrieval + LLM) |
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

## Exam timetables

Upload exam timetables as plain text/PDF under `Exams`. The extractor keeps the
text as-is; `app.services.exam_lookup` recognises schedule documents with
markers such as `EXAMINATION TIMETABLE`, `TITLE OF EXAMINATION`, or a title that
contains "exam" and "timetable/schedule/dates".

Structure the document as one block per programme and semester:

```
EXAMINATION TIMETABLE 2025/2026

PROGRAMME: Bachelor of Science (Hons) in Information & Communication Technology
SEMESTER 1
DATE: 12 May 2026  MODULE CODE: CRP1101  TITLE: Programming  TIME: 09:00  VENUE: Hall A
DATE: 14 May 2026  MODULE CODE: CRP1102  TITLE: Databases  TIME: 09:00  VENUE: Hall B

PROGRAMME: Diploma in Business Administration
SEMESTER 1
DATE: 13 May 2026  MODULE CODE: BUS1101  TITLE: Business Law  TIME: 11:00  VENUE: Hall C
```

- The bot answers "when is my exam?" with only the block matching the saved
  programme/semester (or the class-list programme and semester when a student ID
  is saved). If it cannot tell, it asks for the programme or student ID and
  lists the programmes covered by the uploaded file.
- `menu` option 2 and "exam schedule" both route to this lookup; the follow-up
  reply after that question is treated as the programme/ID hint.
- Schedules use a 4,000-character reply cap and are cut only at line
  boundaries; rows are never split and the whole table is never dumped
  truncated. Voice notes that ask for a schedule get text only, because TTS
  reads tables badly.
- Attendance lists (student names/ID numbers) are excluded from schedule
  matching so personal records are never exposed as an exam timetable.

## Tests

```
$env:PYTHONPATH="backend/venv/Lib/site-packages"; python -m pytest backend/tests -q
```

Offline tests use `DATABASE_URL` unset, so retrieval returns `[]` and the reply
engine exercises its fallback path without network access.
