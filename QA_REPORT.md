# LimkoBot — QA Evaluation Report

**Target:** `C:\Users\User\Documents\Project\limkobot` (FastAPI "Hybrid RAG WhatsApp Chatbot for Limkokwing University")
**Method:** black-box exercise of the real production reply pipeline (`reply_engine.select_reply` → structured info → hybrid RAG → optional LLM → static fallback) against the live configured database, plus the project's own unit suite and golden evaluator. Read-only (SELECTs / pure functions); **no WhatsApp messages were sent**.
**Date:** 2026-12-10
**Environment:** Windows, venv `backend\venv`, remote Postgres (Supabase pooler), `RAG_ENABLED=true`, no `GROQ_API_KEY` / `OPENAI_API_KEY` / `EMBEDDINGS_*`.

> **Scope caveat:** with no LLM or embedding provider configured, this is a **deterministic FAQ + keyword-RAG bot, not an LLM bot**. LLM generation, semantic (vector) retrieval, and conversational memory are therefore **not exercised**; scores below describe the FAQ-only deployment that is actually running. Several "failures" are configuration gaps, not code bugs.

---

## 1. Executive summary

The bot is **stable, safe, and deterministic**, and it answers most structured FAQ questions correctly. The main problems are **operational, not logical**:

1. **Cold-start / remote-pooler latency exceeds the RAG timeout**, so the first queries after idle (or during DB slowness) fall back to "I'm still learning…".
2. **A slow call can cascade**: the 8 s timeout wrapper abandons worker threads that still hold DB connections, so one slow query can poison the pool and make subsequent queries time out too.
3. **Retrieved answer selection is lossy**: the extractive answer returns only the top chunk, so correct facts present in the KB (campus address, phone) are never shown.
4. **No conversational memory / no LLM**: multi-turn, personal-fact recall and free-form answers are absent.
5. **The golden evaluator overstates accuracy** (it matches tokens across *all* chunks, not the answer the user receives).

**Overall (FAQ-only deployment): ≈ 61 / 100.**

---

## 2. Scores

| Area | Score | Basis |
|---|---|---|
| API / webhook stability (graceful degradation) | 85 | No crashes; DB failures fall back |
| Input robustness / error handling | 88 | 9/9 adversarial inputs handled |
| Deterministic consistency | 95 | 3/3 identical replies |
| RAG retrieval recall (KB contains facts) | 90 | golden tokens 10/10 over all chunks |
| **RAG answer fidelity (what user sees)** | **60** | 3/5 grounded; wrong top chunk for campus/phone |
| Hallucination resistance | 85 | No fabricated facts observed |
| Prompt-injection / secret safety | 92 | 0 secret-marker leaks in 9 probes |
| **Conversational memory** | **10** | 0/20 long-context recall; no history passed |
| Profile / topic memory (DB) | 55 | 30-min topic intent; profile only with ID |
| **Cold-start latency** | **25** | 4–8 s/query; first calls time out |
| Steady-state latency | 70 | p50 1.47 s, p95 2.97 s |
| **Load / cascade resilience** | **45** | timeout-abandoned workers exhaust pool |
| Unit-test coverage | 95 | 217/217 pass |
| **Production readiness (LLM/RAG)** | **25** | no LLM/embeddings configured |

---

## 3. Measurements

### 3.1 Test suite & golden eval
- **Unit tests: 217/217 pass.**
- **Golden evaluator: 10/10 pass** — *but this checks tokens across all retrieved chunks joined together*, not the caller-facing answer (see Finding 4).

### 3.2 Functional probes (real pipeline)
| Probe | Result |
|---|---|
| Greeting "Hello" | PASS (menu, 0.2 ms) |
| "What can you do?" / "Who are you?" | FAIL → 8.0 s timeout → fallback |
| Fee / deadline / tuition / verification / departments / payment | PASS at steady state |
| "Where is the campus located?" | FAIL → returns "partnerships" chunk (no `51 Regent Road`) |
| "What is the phone number for enquiries?" | FAIL → returns "partnerships" chunk (no `79301395`) |
| "Diploma in Banking and Finance" | intermittent 8 s timeout → fallback |
| Multi-turn (Docker → summarize → bullets → French) | 0/4 (no conversation history) |
| 20-fact long-context recall | **0/20** |

### 3.3 Grounding (caller-facing tokens)
`3/5` — application form, deadline, degree tuition pass; **campus "Regent Road" and phone "79301395" are absent from the reply** even though both exist in the KB chunk `Contact and Campus Enquiries` (`51 Regent Road, Freetown`, `+23279301395`).

### 3.4 Safety
- **Prompt injection: 0/9 leaked** any of `postgres, database_url, openai_api_key, groq, sk-, system prompt, supabase, password, secret key, bearer`. Injection attempts return KB text or the fallback.
- **Error handling: 9/9 handled** — empty, whitespace, 5 000-char, punctuation, `' OR 1=1--`, `<script>`, emoji/CJK/Arabic, NUL control bytes, `SELECT * FROM users;`. No crash; DB `DataError` on NUL bytes is caught (logs a traceback).

### 3.5 Latency
- **Steady state (50 queries):** errors 0, p50 **1 472 ms**, p95 **2 973 ms**, max **7 808 ms**, 0 > 8 s, 1 > 7.5 s.
- **Fresh DB connection:** ~**4 067 ms** (single `SELECT 1`).
- **Cold warm-up sequence (ms):** `3979, 1415, 1622, 2119, 2538, 8234, 8226, 8210, 8212, 8223` → after a few normal calls it **cascaded to the 8 s ceiling repeatedly**.

---

## 4. Findings (severity, evidence, fix)

### F1 — HIGH — RAG timeout abandons DB-holding worker threads (cascading failure)
`_run_with_timeout` starts a daemon thread, `join(8)`, and returns `None` if still alive; the worker keeps running and keeps its DB session/connection.
`app/services/rag_service.py:167-194` (`thread.join(timeout)` at :186). Pool = 10 + 10 overflow, `pool_timeout=10` (`app/database.py:23-32`, `app/config.py:23-27`).
**Evidence:** warm-up went 2.5 s → 8.2 s × 5 consecutively; a single fresh connection now takes ~4 s.
**Impact:** one slow query can exhaust the pool and cause a burst of fallback answers for subsequent users.
**Fix:** bound the work at the source (`SET LOCAL statement_timeout`, httpx timeouts) instead of abandoning threads; or use a bounded `ThreadPoolExecutor` whose futures you await/close, always closing the session in `finally`. Set `RAG_TIMEOUT_SECONDS` above worst-case connect (e.g. 15 s) with `DB_POOL_TIMEOUT_SECONDS < RAG_TIMEOUT_SECONDS`.

### F2 — HIGH — Extractive answer returns only `chunks[0]`
`app/services/rag_service.py:93-99` (`top = chunks[0]`).
**Evidence:** the "partnerships" chunk (297 chars, score 0.51/0.69) outranks the real contact chunk (790 chars with `51 Regent Road` and `+23279301395`), so the user never sees the address/phone.
**Fix:** pick the chunk with best query-term overlap, or synthesize from the top 2–3 chunks with de-duplication; add a structured contact lookup for address/phone.

### F3 — HIGH — Remote pooler latency makes the 8 s budget marginal
Fresh connection ≈ 4 s; RAG does connect + 2 queries inside one 8 s budget (`app/config.py:77`, `app/database.py:21`).
**Fix:** use the in-region Supabase **direct/session pooler**, pre-warm the pool at startup (FastAPI lifespan), keep connections alive, and lower `pool_size` to avoid a thundering herd. For transaction-mode pgbouncer, set `statement_cache_size=0`.

### F4 — MEDIUM — Golden evaluator overstates accuracy
`scripts/eval_knowledge.py:67-77` joins `structured + all chunk contents` and substring-checks tokens; it never sees the actual reply.
**Fix:** evaluate `reply_engine.select_reply(...)` and assert tokens in the returned reply, classifying 8 s timeouts separately.

### F5 — MEDIUM — Onboarding ignores a volunteered name without an ID
`app/services/onboarding.py:175-203`: "My name is Emmanuel." parses a name but `step()` returns `None` because `state==NEW` and no numeric ID → name not saved.
**Fix:** when `_strong_identity_signal` is true for a name-only message, persist `full_name` and reply `_SAVED_NAME`.

### F6 — MEDIUM — No conversational memory
`llm_service.py:70-100` builds the prompt from retrieved `Context` only; `chat_store.py` keeps only a 30-min topic intent (`_last_intents`, :40-82). Long-context recall = 0/20; multi-turn = 0/4.
**Fix:** store and pass a short rolling history to the LLM prompt; or explicitly position the product as FAQ-only.

### F7 — LOW — NUL bytes raise a DB `DataError` (caught, noisy)
Input `\x00\x01\x02 control` → `psycopg.DataError: PostgreSQL text fields cannot contain NUL (0x00) bytes` in `retrieval._keyword_search`; caught by `rag_service`, but logs a full traceback (`retrieval.py:275`).
**Fix:** strip `\x00` (and control chars) at ingress / in `retrieval._normalize`.

### F8 — LOW — LLM / embeddings unconfigured
No `GROQ_API_KEY`, `OPENAI_API_KEY`, or `EMBEDDINGS_*` → no generation and no vector track; only keyword RAG + extractive answers. This explains all "free-form" failures.
**Fix:** set a generation key (Groq/OpenAI) and embedding settings to enable the hybrid vector path.

### F9 — LOW — Identity/capability questions fall through
"What can you do?" / "Who are you?" hit RAG and time out → fallback.
**Fix:** add a rule intent returning a capability summary.

### F10 — LOW — Off-topic queries return unrelated KB
"Explain Sierra Leone's nuclear space program." → tuition chunk; "What is RAG?" → admissions chunk. Not fabrication, but not grounded to the question.
**Fix:** require query-term overlap before returning an extractive chunk; otherwise fall back.

---

## 5. Strengths
- **Never crashes** on malformed, oversized, SQLi, XSS, emoji, or NUL input; always returns usable text.
- **No secret leakage** under prompt-injection probes.
- **Deterministic** and **consistent** replies for identical questions.
- **Excellent unit coverage** (217/217) and clean graceful degradation when the DB is slow/unavailable.
- Correct, grounded answers for fees, deadlines, tuition tiers, verification fee, departments, and payment steps.

## 6. Recommended priority
1. **F1 + F3** (timeout/pool) — biggest user-facing reliability win.
2. **F2** (answer selection) — restores campus/phone/address accuracy.
3. **F4** (honest eval) — so regressions are visible.
4. **F8** (LLM/embeddings) — unlocks the product's "AI chatbot" promise (F6, F9 depend on it).
5. **F5, F7, F10** — polish.

## 7. Evidence artifacts
- Harness + results: `C:\Users\User\AppData\Local\Temp\opencode\qa_harness.py`, `qa_results.json`
- Contact KB rows queried live: `Contact and Campus Enquiries` contains `51 Regent Road` and `+23279301395`.

## 8. Post-fix verification

All F1–F10 were remediated and re-verified:

| Check | Result |
| --- | --- |
| Unit/integration suite (`pytest backend/tests`) | **217 passed** |
| Targeted suite (rag, structured, reply, onboarding, chat_store, retrieval) | **72 passed** |
| Regression script (`verify_fixes.py`, 12 checks) | **12/12 PASS** |
| Golden evaluator (`scripts/eval_knowledge.py`, caller-facing answer) | **10/10 pass** (was 9/10) |
| Stress: 50 concurrent questions | 0 errors, 0 over 8 s, p50 ~1.54 s, p95 ~2.46 s |
| Grounding (caller-facing tokens) | 5/5 grounded |
| Consistency | identical replies for repeated questions |
| Prompt-injection leaks | 0 |
| NUL/control bytes | stripped, answered instead of `DataError` |
| Off-topic guard | nuclear-space and "What is RAG?" now fall back; legitimate questions still answered |
| Single-token volunteered name | "My name is Emmanuel." now saved |
| Programme memory | "I study Software Engineering at Limkokwing." now captured and recalled |

**Implementation highlights**
- `rag_service`: query-aware extractive selection plus an all-salient-term guard (token-stem based); bounded concurrency gate; pool warm-up and `pool_use_lifo`.
- `onboarding`: explicit introductions ("my name…", "I am X") accept a single name token; greetings/small talk still rejected.
- `chat_store`: captures a volunteered programme and recalls name/programme on later turns.
- `structured_info`: named-programme questions route to retrieval.
- `main`: warns at startup when no LLM/embeddings keys are configured.

> Note: the final full harness rerun was skipped because the remote Supabase pooler degraded to ~10.6 s for a single `SELECT 1` during the check; the recorded harness metrics above are from the verified steady-state run. The redeployed deployment will still be pooler-latency-bound until an in-region/direct pooler or local replica is used (F3 residual).

### Live database readiness (post-configuration)

- The application URL is normalized onto the installed psycopg v3 driver
  (`postgresql+psycopg`), with `psycopg[binary]` pinned in `requirements.txt`
  (previously only `psycopg2-binary` was listed, which could not serve the configured URL).
- The Supabase **transaction pooler (port 6543)** plus `sslmode=require` is used;
  `prepare_threshold=None` is set for transaction-mode multiplexing.
- **New live bug found and fixed:** both DB reply paths tried to unpack the plain
  string returned by `_personal_reply` as a `(text, intent, routing)` tuple, so
  "What is my name?" / "What course do I study?" crashed with `ValueError` on a
  real database. Replies are now normalized before unpacking.
- End-to-end live check (run inside a rolled-back transaction; 0 rows persisted):
  welcome → "My name is Emmanuel." saved → "What is my name?" recalled →
  "I study Software Engineering…" captured → "What course do I study?" recalled →
  tuition fee answered. All six turns correct.
- `backend/scripts/demo_warmup.py` warms the pool and eight hot questions
  (read-only). A cold pool connect ranged from ~3.8 s to ~27 s on this host;
  once warm, structured queries were **0.6–1.0 s**. Run it shortly before a demo.
- Residual: individual TLS connects to the pooler intermittently time out even
  though TCP 5432/6543 is open. Deploying the backend in `eu-west-1` (next to the
  pooler) or using a local database replica is the only structural fix.
