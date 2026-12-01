-- Additive RAG schema for LimkoBot (Postgres / Supabase).
--
-- Safe to run more than once and designed so one unavailable optional feature
-- (pg_trgm or pgvector) never rolls back the keyword-search columns. Every step
-- runs in its own subtransaction; failures are reported as notices, not errors.
--
--   * pg_trgm powers fuzzy keyword matching for short/Krio questions.
--   * chunks.content_tsv is a generated column derived from chunks.content.
--   * embedding_vec is only added when the optional pgvector extension exists.
--
-- Run manually in the Supabase SQL editor, or let app.bootstrap.ensure_rag_schema
-- apply it on startup (a failure is logged and does not stop the app).

DO $$
BEGIN
    BEGIN
        CREATE EXTENSION IF NOT EXISTS pg_trgm;
    EXCEPTION WHEN OTHERS THEN
        RAISE NOTICE 'pg_trgm unavailable (%): %', SQLSTATE, SQLERRM;
    END;

    BEGIN
        ALTER TABLE chunks
            ADD COLUMN IF NOT EXISTS content_tsv tsvector
            GENERATED ALWAYS AS (to_tsvector('simple', coalesce(content, ''))) STORED;
    EXCEPTION WHEN OTHERS THEN
        RAISE NOTICE 'content_tsv column unavailable (%): %', SQLSTATE, SQLERRM;
    END;

    BEGIN
        CREATE INDEX IF NOT EXISTS idx_chunks_content_tsv
            ON chunks USING GIN (content_tsv);
    EXCEPTION WHEN OTHERS THEN
        RAISE NOTICE 'content_tsv index unavailable (%): %', SQLSTATE, SQLERRM;
    END;

    IF EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'pg_trgm') THEN
        BEGIN
            CREATE INDEX IF NOT EXISTS idx_chunks_content_trgm
                ON chunks USING GIN (content gin_trgm_ops);
        EXCEPTION WHEN OTHERS THEN
            RAISE NOTICE 'trigram index unavailable (%): %', SQLSTATE, SQLERRM;
        END;
    END IF;

    BEGIN
        CREATE EXTENSION IF NOT EXISTS vector;
    EXCEPTION WHEN OTHERS THEN
        RAISE NOTICE 'pgvector unavailable (%): %', SQLSTATE, SQLERRM;
    END;

    IF EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'vector') THEN
        BEGIN
            EXECUTE 'ALTER TABLE chunks ADD COLUMN IF NOT EXISTS embedding_vec vector(384)';
        EXCEPTION WHEN OTHERS THEN
            RAISE NOTICE 'embedding_vec column unavailable (%): %', SQLSTATE, SQLERRM;
        END;

        BEGIN
            EXECUTE 'CREATE INDEX IF NOT EXISTS idx_chunks_embedding_vec '
                    'ON chunks USING hnsw (embedding_vec vector_cosine_ops)';
        EXCEPTION WHEN OTHERS THEN
            RAISE NOTICE 'embedding_vec index unavailable (%): %', SQLSTATE, SQLERRM;
        END;
    END IF;
END
$$;
