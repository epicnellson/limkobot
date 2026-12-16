# LimkoBot — System Specifications

Hybrid RAG WhatsApp chatbot for Limkokwing University, plus the admin dashboard
and REST API that share the same backend.

This document describes the system as implemented. Endpoint-by-endpoint request
and response fields live in [`docs/API_CONTRACT.md`](./API_CONTRACT.md); the
retrieval pipeline is detailed in [`docs/RAG.md`](./RAG.md).

## 1. Overview

LimkoBot answers prospective and current students on WhatsApp about admissions,
programmes, fees, campus life and university policies. A hybrid retrieval
pipeline (Postgres full-text search plus optional embeddings) feeds a hosted LLM
through Groq. An admin dashboard manages the knowledge base, sentiment flags,
students and support tickets.

If `DATABASE_URL` is unset the API still boots: every service degrades to an
in-process fallback store (`app.services.memory_store`) used for local runs and
tests. That state is not durable and is never the production path.

## 2. Tech Stack

| Layer      | Technology                                                        |
|------------|-------------------------------------------------------------------|
| Backend    | FastAPI (Python 3.11)                                             |
| Database   | PostgreSQL (Supabase); optional `pgvector` for Track B embeddings  |
| WhatsApp   | Meta WhatsApp Cloud API (Graph), `X-Hub-Signature-256` verification |
| Retrieval  | PostgreSQL FTS (`tsvector`/`ts_rank_cd`) + `pg_trgm`; optional OpenAI-compatible embeddings |
| LLM        | Groq (OpenAI-compatible API), model fallbacks; `LLM_MODEL` still honours OpenAI-style config |
| Voice      | faster-whisper (local) or Groq/OpenAI STT; Edge TTS or OpenAI TTS  |
| Auth       | JWT (HS256) for staff and students; 6-digit WhatsApp OTP for students |
| Dashboard  | React 19 + Vite + Tailwind CSS (`dashboard/`)                      |
| CI/CD      | GitHub Actions (lint/test) + Render deploy (`dev` → `main`)        |

`APP_VERSION` (`backend/app/config.py`) is reported by `GET /health`. Production
boot refuses default `JWT_SECRET_KEY` / `WHATSAPP_APP_SECRET` values.

## 3. Database Schema

All primary keys are UUIDs. Timestamps are `TIMESTAMPTZ`. Tables are created by
`Base.metadata.create_all`, then additive SQL migrations in
`backend/migrations/` are applied once each under a `schema_migrations` ledger
(`app.bootstrap.ensure_schema_migrations`).

| Table | Purpose |
|---|---|
| `students` | WhatsApp students: `student_id`, `full_name`, `phone_number` (unique), `programme`, `otp_verified`, `created_at` |
| `student_otps` | OTP codes per student: hashed `code_hash`, `expires_at`, `attempts`, `used` |
| `users` | Staff accounts for the dashboard (`email`, `hashed_password`, `role`, `phone`, `is_verified`) |
| `admin_users` | Legacy reviewer table kept only for the `sentiment_flags.reviewed_by` FK |
| `documents` | Knowledge-base documents: `title`, `category`, `source_url`, `updated_at` |
| `chunks` | Document chunks: `content`, `content_tsv` (generated), optional `embedding_vec vector(384)`, `metadata` |
| `conversations` | Dashboard conversation threads per user |
| `messages` | Messages inside a dashboard conversation |
| `conversation_logs` | WhatsApp turn log: `message_text`, `intent_type`, `sentiment_score`, `timestamp` |
| `feedback` | 1–5 rating plus comment for an answer |
| `sentiment_flags` | Negative/escalation flag on a `conversation_log` (`severity`, `resolved`, `reviewed_by`) |
| `document_requests` | Student document requests (`doc_type`, `status`, `generated_at`) |
| `support_tickets` | Escalated WhatsApp support requests and staff replies |
| `timetable_slots` | Parsed timetable sessions used by the timetable lookup |
| `programme_aliases` | Programme-name/code aliases harvested from documents |
| `cached_answers` | Cached RAG answers keyed by normalised question |
| `seen_messages` | Durable webhook de-duplication for Meta retries |
| `outbound_replies` | Durable claim so a retried webhook cannot send twice |
| `rate_limit_hits` | Shared per-sender inbound rate-limit window across instances |

Key indexes: FTS GIN on `chunks.content_tsv`, `pg_trgm` on `chunks.content`,
HNSW on `chunks.embedding_vec` when pgvector exists, and
`(sender, created_at)` on `rate_limit_hits`.

> **RLS:** Row Level Security is not enabled; all access is server-side through
> the service-role connection. Add policies before exposing a client-side key.

## 4. API Surface

Base URL: `http://localhost:8000` in development, `$BACKEND_URL` in production.

| Group | Prefix | Auth |
|---|---|---|
| Webhook | `/webhook/whatsapp` | Meta signature (`X-Hub-Signature-256`) |
| Auth | `/auth/*` (`otp/request`, `otp/verify`, `staff/login`, `me`) | mixed |
| Chat | `/chat/ask` | student JWT |
| Conversations / messages | `/conversations`, `/messages` | staff JWT |
| Documents | `/documents/*` (CRUD, `request`, `status`, `pdf`, `search`, chunking) | student JWT for `request`/`status`, admin for CRUD |
| Admin | `/admin/*` (stats, users, conversations, analytics, knowledge base, flags, support, voice diagnostics) | staff JWT with `role=admin` |
| Support | `/support/*`, `/admin/support/*` | mixed |

See [`docs/API_CONTRACT.md`](./API_CONTRACT.md) for fields, status codes and
ownership checks.

## 5. Retrieval and Answering

1. **Ingest** — `POST /admin/knowledge-base` or `POST /documents/pdf` parses a
   PDF/text/markdown/HTML upload, extracts text, and re-chunks it.
2. **Chunk** — semantic/paragraph chunks (~500 chars with overlap) written to
   `chunks`; the `content_tsv` column is generated by Postgres.
3. **Embed (optional)** — when `RAG_EMBEDDINGS_ENABLED=true`, the configured
   OpenAI-compatible embeddings endpoint fills `chunks.embedding_vec`.
4. **Retrieve** — Track A keyword search (`ts_rank_cd` + trigram similarity,
   category boosts, per-document cap, adjacency merge) always runs; Track B
   nearest-neighbour search is merged when enabled. Chunks that look like
   student rosters are filtered out by title and by content.
5. **Answer** — deterministic lookup services handle menus, fees, timetables,
   exam schedules and student IDs before the LLM. Unmatched questions go to
   Groq with a short context budget and timeouts; failures fall back to the
   best rule-based reply.

## 6. Phases

- **Phase 1** — Design finalisation, repo setup
- **Phase 2** — Backend skeleton, auth/OTP, webhook plumbing, dashboard base
- **Phase 3** — RAG pipeline (ingestion, retrieval, answering), exam/timetable lookups
- **Phase 4** — Dashboard, analytics, support tickets, go-live hardening
